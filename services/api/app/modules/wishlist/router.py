"""Wishlist API: each customer's list is private to them."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.catalog.models import Product
from app.modules.catalog.router import _to_out
from app.modules.catalog.schemas import ProductOut
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.wishlist.models import WishlistItem

router = APIRouter(prefix="/wishlist", tags=["wishlist"])
DB = Annotated[AsyncSession, Depends(get_db)]


@router.get("", response_model=list[ProductOut])
async def list_wishlist(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.WISHLIST_MANAGE))],
    session: DB,
) -> list[ProductOut]:
    rows = await session.execute(
        select(Product)
        .join(WishlistItem, WishlistItem.product_id == Product.id)
        .where(WishlistItem.customer_id == auth.user.id, Product.status == "published")
        .order_by(WishlistItem.created_at.desc())
    )
    return [_to_out(product) for product in rows.scalars().unique().all()]


@router.post("/{product_id}", status_code=201)
async def add_to_wishlist(
    product_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.WISHLIST_MANAGE))],
    session: DB,
) -> dict[str, str]:
    product = await session.get(Product, product_id)
    if product is None or product.status != "published":
        raise ApiError(404, "not_found", "Product not found")
    existing = await session.execute(
        select(WishlistItem.id).where(
            WishlistItem.customer_id == auth.user.id, WishlistItem.product_id == product_id
        )
    )
    if existing.scalar_one_or_none() is None:
        session.add(WishlistItem(customer_id=auth.user.id, product_id=product_id))
        await session.flush()
    return {"status": "ok"}


@router.delete("/{product_id}")
async def remove_from_wishlist(
    product_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.WISHLIST_MANAGE))],
    session: DB,
) -> dict[str, str]:
    row = await session.execute(
        select(WishlistItem).where(
            WishlistItem.customer_id == auth.user.id, WishlistItem.product_id == product_id
        )
    )
    item = row.scalar_one_or_none()
    if item is not None:
        await session.delete(item)
        await session.flush()
    return {"status": "ok"}
