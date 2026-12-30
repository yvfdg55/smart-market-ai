"""Catalog API: public browsing plus seller product management."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.ai import service as ai_service
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.catalog.schemas import (
    CategoryOut,
    ProductCreate,
    ProductImageIn,
    ProductOut,
    ProductPage,
    ProductUpdate,
    VariantOut,
)
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.inventory.service import record_movement
from app.modules.media.models import MediaAsset

public_router = APIRouter(prefix="/catalog", tags=["catalog"])
seller_router = APIRouter(prefix="/seller/products", tags=["seller-catalog"])
DB = Annotated[AsyncSession, Depends(get_db)]


def _to_out(product: Product) -> ProductOut:
    images = sorted(product.images, key=lambda image: (image.position, str(image.id)))
    return ProductOut(
        id=product.id,
        store_id=product.store_id,
        category_id=product.category_id,
        slug=product.slug,
        name_ar=product.name_ar,
        name_en=product.name_en,
        description_ar=product.description_ar,
        description_en=product.description_en,
        price_cents=product.price_cents,
        currency=product.currency,
        stock_quantity=product.stock_quantity,
        status=product.status,
        variants=[VariantOut.model_validate(variant) for variant in product.variants],
        image_ids=[image.media_id for image in images],
    )


def _require_store_id(auth: AuthContext) -> uuid.UUID:
    if auth.store_id is None:
        raise ApiError(409, "store_required", "Create your store before managing products")
    return auth.store_id


async def _owned_product(session: AsyncSession, product_id: uuid.UUID, store_id: uuid.UUID) -> Product:
    result = await session.execute(select(Product).where(Product.id == product_id, Product.store_id == store_id))
    product = result.scalar_one_or_none()
    if product is None:
        # Another seller's product is indistinguishable from a missing one.
        raise ApiError(404, "not_found", "Product not found")
    return product


# --- Public browsing --------------------------------------------------------


@public_router.get("/categories", response_model=list[CategoryOut])
async def list_categories(session: DB) -> list[Category]:
    result = await session.execute(
        select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order, Category.slug)
    )
    return list(result.scalars().all())


@public_router.get("/products", response_model=ProductPage)
async def list_products(
    session: DB,
    category_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1, le=10_000),
    limit: int = Query(default=20, ge=1, le=100),
) -> ProductPage:
    conditions = [Product.status == "published"]
    if category_id is not None:
        conditions.append(Product.category_id == category_id)
    if store_id is not None:
        conditions.append(Product.store_id == store_id)
    if q:
        needle = f"%{q.strip()}%"
        conditions.append(or_(Product.name_ar.ilike(needle), Product.name_en.ilike(needle)))

    total = (await session.execute(select(func.count()).select_from(Product).where(*conditions))).scalar_one()
    rows = await session.execute(
        select(Product).where(*conditions).order_by(Product.created_at.desc()).offset((page - 1) * limit).limit(limit)
    )
    items = [_to_out(product) for product in rows.scalars().unique().all()]
    return ProductPage(items=items, page=page, limit=limit, total=int(total))


@public_router.get("/products/{product_id}", response_model=ProductOut)
async def get_product(product_id: uuid.UUID, session: DB) -> ProductOut:
    product = await session.get(Product, product_id)
    if product is None or product.status != "published":
        raise ApiError(404, "not_found", "Product not found")
    return _to_out(product)


# --- Seller product management ---------------------------------------------


@seller_router.get("", response_model=list[ProductOut])
async def list_my_products(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_PRODUCT_MANAGE))],
    session: DB,
) -> list[ProductOut]:
    store_id = _require_store_id(auth)
    rows = await session.execute(
        select(Product).where(Product.store_id == store_id).order_by(Product.created_at.desc())
    )
    return [_to_out(product) for product in rows.scalars().unique().all()]


@seller_router.post("", status_code=201, response_model=ProductOut)
async def create_product(
    payload: ProductCreate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_PRODUCT_MANAGE))],
    session: DB,
) -> ProductOut:
    store_id = _require_store_id(auth)
    duplicate = await session.execute(
        select(Product.id).where(Product.store_id == store_id, Product.slug == payload.slug)
    )
    if duplicate.scalar_one_or_none() is not None:
        raise ApiError(409, "slug_taken", "You already have a product with this address")
    if payload.category_id is not None and await session.get(Category, payload.category_id) is None:
        raise ApiError(422, "unknown_category", "Category does not exist")

    product = Product(
        store_id=store_id,
        category_id=payload.category_id,
        slug=payload.slug,
        name_ar=payload.name_ar,
        name_en=payload.name_en,
        description_ar=payload.description_ar,
        description_en=payload.description_en,
        price_cents=payload.price_cents,
        currency=payload.currency,
        stock_quantity=payload.stock_quantity,
        status=payload.status,
    )
    product.variants = [
        ProductVariant(
            name_ar=variant.name_ar,
            name_en=variant.name_en,
            sku=variant.sku,
            price_cents=variant.price_cents,
            stock_quantity=variant.stock_quantity,
            is_active=variant.is_active,
        )
        for variant in payload.variants
    ]
    session.add(product)
    await session.flush()
    if product.stock_quantity > 0:
        record_movement(
            session,
            store_id=store_id,
            product_id=product.id,
            movement_type="initial",
            quantity_delta=product.stock_quantity,
            reason="product created",
        )
    for variant in product.variants:
        if variant.stock_quantity > 0:
            record_movement(
                session,
                store_id=store_id,
                product_id=product.id,
                variant_id=variant.id,
                movement_type="initial",
                quantity_delta=variant.stock_quantity,
                reason="variant created",
            )

    for position, media_id in enumerate(payload.image_media_ids):
        await _attach_image(session, product, media_id, position, auth.user.id)

    await session.refresh(product)
    await ai_service.upsert_product_embedding(session, product)
    await record_audit(
        session,
        action="product.created",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="product",
        resource_id=product.id,
        store_id=store_id,
    )
    return _to_out(product)


@seller_router.get("/{product_id}", response_model=ProductOut)
async def get_my_product(
    product_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_PRODUCT_MANAGE))],
    session: DB,
) -> ProductOut:
    product = await _owned_product(session, product_id, _require_store_id(auth))
    return _to_out(product)


@seller_router.patch("/{product_id}", response_model=ProductOut)
async def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_PRODUCT_MANAGE))],
    session: DB,
) -> ProductOut:
    store_id = _require_store_id(auth)
    product = await _owned_product(session, product_id, store_id)

    data = payload.model_dump(exclude_unset=True)
    previous_stock = product.stock_quantity
    variants = data.pop("variants", None)
    if "slug" in data and data["slug"] != product.slug:
        duplicate = await session.execute(
            select(Product.id).where(Product.store_id == store_id, Product.slug == data["slug"])
        )
        if duplicate.scalar_one_or_none() is not None:
            raise ApiError(409, "slug_taken", "You already have a product with this address")
    if data.get("category_id") is not None and await session.get(Category, data["category_id"]) is None:
        raise ApiError(422, "unknown_category", "Category does not exist")

    for field, value in data.items():
        setattr(product, field, value)
    if variants is not None:
        product.variants = [
            ProductVariant(
                name_ar=variant["name_ar"],
                name_en=variant["name_en"],
                sku=variant.get("sku"),
                price_cents=variant.get("price_cents"),
                stock_quantity=variant.get("stock_quantity", 0),
                is_active=variant.get("is_active", True),
            )
            for variant in variants
        ]
    await session.flush()
    await session.refresh(product)
    stock_delta = product.stock_quantity - previous_stock
    if stock_delta != 0:
        record_movement(
            session,
            store_id=store_id,
            product_id=product.id,
            movement_type="adjustment",
            quantity_delta=stock_delta,
            reason="manual stock update",
        )
    await ai_service.upsert_product_embedding(session, product)
    await record_audit(
        session,
        action="product.updated",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="product",
        resource_id=product.id,
        store_id=store_id,
    )
    return _to_out(product)


@seller_router.delete("/{product_id}", response_model=ProductOut)
async def archive_product(
    product_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_PRODUCT_MANAGE))],
    session: DB,
) -> ProductOut:
    product = await _owned_product(session, product_id, _require_store_id(auth))
    product.status = "archived"
    await session.flush()
    await ai_service.upsert_product_embedding(session, product)
    await record_audit(
        session,
        action="product.archived",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="product",
        resource_id=product.id,
        store_id=product.store_id,
    )
    return _to_out(product)


async def _attach_image(
    session: AsyncSession,
    product: Product,
    media_id: uuid.UUID,
    position: int,
    user_id: uuid.UUID,
) -> None:
    media = await session.get(MediaAsset, media_id)
    if media is None or media.owner_id != user_id:
        raise ApiError(422, "unknown_media", "Media does not exist or does not belong to you")
    existing = await session.execute(
        select(ProductImage).where(ProductImage.product_id == product.id, ProductImage.media_id == media_id)
    )
    if existing.scalar_one_or_none() is not None:
        return
    session.add(ProductImage(product_id=product.id, media_id=media_id, position=position))


@seller_router.post("/{product_id}/images", status_code=201, response_model=ProductOut)
async def add_product_image(
    product_id: uuid.UUID,
    payload: ProductImageIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_PRODUCT_MANAGE))],
    session: DB,
) -> ProductOut:
    product = await _owned_product(session, product_id, _require_store_id(auth))
    await _attach_image(session, product, payload.media_id, payload.position, auth.user.id)
    await session.flush()
    await session.refresh(product)
    return _to_out(product)


@seller_router.delete("/{product_id}/images/{image_id}", response_model=ProductOut)
async def remove_product_image(
    product_id: uuid.UUID,
    image_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_PRODUCT_MANAGE))],
    session: DB,
) -> ProductOut:
    product = await _owned_product(session, product_id, _require_store_id(auth))
    image = next((img for img in product.images if img.id == image_id), None)
    if image is None:
        raise ApiError(404, "not_found", "Image not found")
    await session.delete(image)
    await session.flush()
    await session.refresh(product)
    return _to_out(product)
