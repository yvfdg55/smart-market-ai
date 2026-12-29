"""Cart API for customers."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.cart.models import Cart, CartItem
from app.modules.catalog.models import Product, ProductVariant
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability

router = APIRouter(prefix="/cart", tags=["cart"])
DB = Annotated[AsyncSession, Depends(get_db)]
MAX_QUANTITY = 99


class CartItemIn(BaseModel):
    product_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    quantity: int = Field(default=1, ge=1, le=MAX_QUANTITY)


class CartItemUpdate(BaseModel):
    quantity: int = Field(ge=1, le=MAX_QUANTITY)


class CartItemOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    variant_id: uuid.UUID | None
    store_id: uuid.UUID
    name_ar: str
    name_en: str
    unit_price_cents: int
    quantity: int
    line_total_cents: int
    available_stock: int


class CartOut(BaseModel):
    items: list[CartItemOut]
    subtotal_cents: int
    currency: str


async def _get_or_create_cart(session: AsyncSession, customer_id: uuid.UUID) -> Cart:
    result = await session.execute(select(Cart).where(Cart.customer_id == customer_id))
    cart = result.scalar_one_or_none()
    if cart is not None:
        return cart
    # Two requests for the same customer can race here (page render + prefetch):
    # insert inside a savepoint and fall back to the row the winner created.
    try:
        async with session.begin_nested():
            cart = Cart(customer_id=customer_id)
            session.add(cart)
            await session.flush()
        return cart
    except IntegrityError:
        result = await session.execute(select(Cart).where(Cart.customer_id == customer_id))
        return result.scalar_one()


async def _resolve_line(
    session: AsyncSession, product_id: uuid.UUID, variant_id: uuid.UUID | None, quantity: int
) -> tuple[Product, ProductVariant | None, int]:
    product = await session.get(Product, product_id)
    if product is None or product.status != "published":
        raise ApiError(404, "not_found", "Product not found")
    variant: ProductVariant | None = None
    available = product.stock_quantity
    price = product.price_cents
    if variant_id is not None:
        variant = next((v for v in product.variants if v.id == variant_id and v.is_active), None)
        if variant is None:
            raise ApiError(422, "unknown_variant", "Product variant does not exist")
        available = variant.stock_quantity
        price = variant.price_cents if variant.price_cents is not None else product.price_cents
    if quantity > available:
        raise ApiError(409, "insufficient_stock", "Requested quantity is not available")
    return product, variant, price


def _line_out(item: CartItem, product: Product, variant: ProductVariant | None) -> CartItemOut:
    price = product.price_cents
    available = product.stock_quantity
    name_ar, name_en = product.name_ar, product.name_en
    if variant is not None:
        price = variant.price_cents if variant.price_cents is not None else product.price_cents
        available = variant.stock_quantity
        name_ar = f"{product.name_ar} — {variant.name_ar}"
        name_en = f"{product.name_en} — {variant.name_en}"
    return CartItemOut(
        id=item.id,
        product_id=item.product_id,
        variant_id=item.variant_id,
        store_id=product.store_id,
        name_ar=name_ar,
        name_en=name_en,
        unit_price_cents=price,
        quantity=item.quantity,
        line_total_cents=price * item.quantity,
        available_stock=available,
    )


async def _cart_response(session: AsyncSession, cart: Cart) -> CartOut:
    rows = await session.execute(select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.created_at))
    items = list(rows.scalars().all())
    lines: list[CartItemOut] = []
    for item in items:
        product = await session.get(Product, item.product_id)
        if product is None:
            continue
        variant = next((v for v in product.variants if v.id == item.variant_id), None)
        lines.append(_line_out(item, product, variant))
    return CartOut(
        items=lines,
        subtotal_cents=sum(line.line_total_cents for line in lines),
        currency="EGP",
    )


@router.get("", response_model=CartOut)
async def read_cart(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.CART_MANAGE))],
    session: DB,
) -> CartOut:
    cart = await _get_or_create_cart(session, auth.user.id)
    return await _cart_response(session, cart)


@router.post("/items", status_code=201, response_model=CartOut)
async def add_item(
    payload: CartItemIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.CART_MANAGE))],
    session: DB,
) -> CartOut:
    cart = await _get_or_create_cart(session, auth.user.id)
    await _resolve_line(session, payload.product_id, payload.variant_id, payload.quantity)

    existing = await session.execute(
        select(CartItem).where(
            CartItem.cart_id == cart.id,
            CartItem.product_id == payload.product_id,
            CartItem.variant_id.is_(payload.variant_id),
        )
    )
    item = existing.scalar_one_or_none()
    if item is None:
        session.add(
            CartItem(
                cart_id=cart.id,
                product_id=payload.product_id,
                variant_id=payload.variant_id,
                quantity=payload.quantity,
            )
        )
    else:
        merged = item.quantity + payload.quantity
        await _resolve_line(session, payload.product_id, payload.variant_id, merged)
        item.quantity = merged
    await session.flush()
    return await _cart_response(session, cart)


@router.patch("/items/{item_id}", response_model=CartOut)
async def update_item(
    item_id: uuid.UUID,
    payload: CartItemUpdate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.CART_MANAGE))],
    session: DB,
) -> CartOut:
    cart = await _get_or_create_cart(session, auth.user.id)
    item = await session.get(CartItem, item_id)
    if item is None or item.cart_id != cart.id:
        raise ApiError(404, "not_found", "Cart item not found")
    await _resolve_line(session, item.product_id, item.variant_id, payload.quantity)
    item.quantity = payload.quantity
    await session.flush()
    return await _cart_response(session, cart)


@router.delete("/items/{item_id}", response_model=CartOut)
async def remove_item(
    item_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.CART_MANAGE))],
    session: DB,
) -> CartOut:
    cart = await _get_or_create_cart(session, auth.user.id)
    item = await session.get(CartItem, item_id)
    if item is None or item.cart_id != cart.id:
        raise ApiError(404, "not_found", "Cart item not found")
    await session.delete(item)
    await session.flush()
    return await _cart_response(session, cart)
