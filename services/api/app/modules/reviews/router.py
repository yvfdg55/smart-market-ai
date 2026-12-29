"""Product reviews: public to read, written only by customers who bought the product."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.catalog.models import Product
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.orders.models import Order, OrderItem, Suborder
from app.modules.reviews.models import ProductReview

router = APIRouter(prefix="/catalog/products/{product_id}/reviews", tags=["reviews"])
mine_router = APIRouter(prefix="/reviews", tags=["reviews"])
DB = Annotated[AsyncSession, Depends(get_db)]

PURCHASED_STATUSES = ("paid", "shipped", "delivered", "partially_refunded")


class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1000)


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    author: str
    rating: int
    comment: str
    created_at: datetime


class ReviewList(BaseModel):
    items: list[ReviewOut]
    average: float
    count: int


def _first_name(full_name: str) -> str:
    parts = [part for part in full_name.strip().split() if part]
    return parts[0] if parts else "Customer"


@router.get("", response_model=ReviewList)
async def list_reviews(product_id: uuid.UUID, session: DB) -> ReviewList:
    from app.modules.identity.models import User

    rows = await session.execute(
        select(ProductReview, User.full_name)
        .join(User, User.id == ProductReview.customer_id)
        .where(ProductReview.product_id == product_id)
        .order_by(ProductReview.created_at.desc())
        .limit(100)
    )
    items = [
        ReviewOut(
            id=review.id,
            author=_first_name(full_name),
            rating=review.rating,
            comment=review.comment,
            created_at=review.created_at,
        )
        for review, full_name in rows.all()
    ]
    average = round(sum(item.rating for item in items) / len(items), 2) if items else 0.0
    return ReviewList(items=items, average=average, count=len(items))


@router.post("", status_code=201, response_model=ReviewOut)
async def create_review(
    product_id: uuid.UUID,
    payload: ReviewIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.REVIEW_WRITE))],
    session: DB,
) -> ReviewOut:
    product = await session.get(Product, product_id)
    if product is None:
        raise ApiError(404, "not_found", "Product not found")

    purchased = await session.execute(
        select(OrderItem.id)
        .join(Suborder, Suborder.id == OrderItem.suborder_id)
        .join(Order, Order.id == Suborder.order_id)
        .where(
            Order.customer_id == auth.user.id,
            OrderItem.product_id == product_id,
            Order.status.in_(PURCHASED_STATUSES),
        )
        .limit(1)
    )
    if purchased.scalar_one_or_none() is None:
        raise ApiError(403, "purchase_required", "Only customers who bought this product can review it")

    existing = await session.execute(
        select(ProductReview.id).where(
            ProductReview.product_id == product_id, ProductReview.customer_id == auth.user.id
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ApiError(409, "review_exists", "You already reviewed this product")

    review = ProductReview(
        product_id=product_id,
        customer_id=auth.user.id,
        rating=payload.rating,
        comment=payload.comment.strip(),
    )
    session.add(review)
    await session.flush()
    return ReviewOut(
        id=review.id,
        author=_first_name(auth.user.full_name),
        rating=review.rating,
        comment=review.comment,
        created_at=review.created_at,
    )


class MyReviewOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_name_ar: str
    product_name_en: str
    rating: int
    comment: str
    created_at: datetime


@mine_router.get("/mine", response_model=list[MyReviewOut])
async def list_my_reviews(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.REVIEW_WRITE))],
    session: DB,
) -> list[MyReviewOut]:
    rows = await session.execute(
        select(ProductReview, Product)
        .join(Product, Product.id == ProductReview.product_id)
        .where(ProductReview.customer_id == auth.user.id)
        .order_by(ProductReview.created_at.desc())
    )
    return [
        MyReviewOut(
            id=review.id,
            product_id=review.product_id,
            product_name_ar=product.name_ar,
            product_name_en=product.name_en,
            rating=review.rating,
            comment=review.comment,
            created_at=review.created_at,
        )
        for review, product in rows.all()
    ]


seller_router = APIRouter(prefix="/seller/reviews", tags=["seller-reviews"])


class SellerReviewOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_name_ar: str
    product_name_en: str
    author: str
    rating: int
    comment: str
    created_at: datetime


@seller_router.get("", response_model=list[SellerReviewOut])
async def list_store_reviews(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_STORE_READ))],
    session: DB,
    limit: int = 100,
) -> list[SellerReviewOut]:
    from app.modules.identity.models import User

    if auth.store_id is None:
        raise ApiError(409, "store_required", "Create your store before viewing reviews")
    rows = await session.execute(
        select(ProductReview, Product, User.full_name)
        .join(Product, Product.id == ProductReview.product_id)
        .join(User, User.id == ProductReview.customer_id)
        .where(Product.store_id == auth.store_id)
        .order_by(ProductReview.created_at.desc())
        .limit(min(max(limit, 1), 200))
    )
    return [
        SellerReviewOut(
            id=review.id,
            product_id=review.product_id,
            product_name_ar=product.name_ar,
            product_name_en=product.name_en,
            author=_first_name(full_name),
            rating=review.rating,
            comment=review.comment,
            created_at=review.created_at,
        )
        for review, product, full_name in rows.all()
    ]
