"""Product reviews: purchase-gated writing, images, votes, reports and moderation."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.timeutil import utcnow
from app.modules.catalog.models import Product
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.media.models import MediaAsset
from app.modules.orders.models import Order, OrderItem, Suborder
from app.modules.reviews.models import (
    ProductReview,
    ReviewImage,
    ReviewModeration,
    ReviewReport,
    ReviewVote,
)

router = APIRouter(prefix="/catalog/products/{product_id}/reviews", tags=["reviews"])
mine_router = APIRouter(prefix="/reviews", tags=["reviews"])
admin_router = APIRouter(prefix="/admin/reviews", tags=["admin-reviews"])
seller_router = APIRouter(prefix="/seller/reviews", tags=["seller-reviews"])
DB = Annotated[AsyncSession, Depends(get_db)]

PURCHASED_STATUSES = ("paid", "shipped", "delivered", "partially_refunded")
ReviewStatus = Literal["published", "hidden", "rejected"]


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1000)
    image_media_ids: list[uuid.UUID] = Field(default_factory=list, max_length=6)


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    author: str
    rating: int
    comment: str
    created_at: datetime
    is_verified_purchase: bool = False
    helpful_count: int = 0
    image_ids: list[uuid.UUID] = Field(default_factory=list)


class ReviewList(BaseModel):
    items: list[ReviewOut]
    average: float
    count: int


class VoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_helpful: bool = True


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=5, max_length=500)


class ModerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ReviewStatus
    note: str = Field(default="", max_length=300)


class ResolveReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["resolved", "dismissed"]


def _first_name(full_name: str) -> str:
    parts = [part for part in full_name.strip().split() if part]
    return parts[0] if parts else "Customer"


async def _review_stats(
    session: AsyncSession, review_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, int], dict[uuid.UUID, list[uuid.UUID]]]:
    helpful: dict[uuid.UUID, int] = {}
    images: dict[uuid.UUID, list[uuid.UUID]] = {}
    if not review_ids:
        return helpful, images
    vote_rows = await session.execute(
        select(ReviewVote.review_id, func.count(ReviewVote.review_id))
        .where(ReviewVote.review_id.in_(review_ids), ReviewVote.is_helpful.is_(True))
        .group_by(ReviewVote.review_id)
    )
    helpful = {review_id: int(count) for review_id, count in vote_rows.all()}
    image_rows = await session.execute(
        select(ReviewImage.review_id, ReviewImage.media_id)
        .where(ReviewImage.review_id.in_(review_ids))
        .order_by(ReviewImage.position, ReviewImage.created_at)
    )
    for review_id, media_id in image_rows.all():
        images.setdefault(review_id, []).append(media_id)
    return helpful, images


@router.get("", response_model=ReviewList)
async def list_reviews(product_id: uuid.UUID, session: DB) -> ReviewList:
    from app.modules.identity.models import User

    rows = await session.execute(
        select(ProductReview, User.full_name)
        .join(User, User.id == ProductReview.customer_id)
        .where(ProductReview.product_id == product_id, ProductReview.status == "published")
        .order_by(ProductReview.created_at.desc())
        .limit(100)
    )
    reviews = rows.all()
    helpful, images = await _review_stats(session, [review.id for review, _ in reviews])
    items = [
        ReviewOut(
            id=review.id,
            author=_first_name(full_name),
            rating=review.rating,
            comment=review.comment,
            created_at=review.created_at,
            is_verified_purchase=review.is_verified_purchase,
            helpful_count=helpful.get(review.id, 0),
            image_ids=images.get(review.id, []),
        )
        for review, full_name in reviews
    ]
    average = round(sum(item.rating for item in items) / len(items), 2) if items else 0.0
    return ReviewList(items=items, average=average, count=len(items))


@router.post("", status_code=201, response_model=ReviewOut)
async def create_review(
    product_id: uuid.UUID,
    payload: ReviewIn,
    request: Request,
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

    media_ids = list(dict.fromkeys(payload.image_media_ids))
    if media_ids:
        owned = set(
            (
                await session.execute(
                    select(MediaAsset.id).where(MediaAsset.id.in_(media_ids), MediaAsset.owner_id == auth.user.id)
                )
            ).scalars()
        )
        if len(owned) != len(media_ids):
            raise ApiError(422, "invalid_media", "Review images must be media you uploaded")

    review = ProductReview(
        product_id=product_id,
        customer_id=auth.user.id,
        rating=payload.rating,
        comment=payload.comment.strip(),
        is_verified_purchase=True,
        status="published",
    )
    session.add(review)
    await session.flush()
    for position, media_id in enumerate(media_ids):
        session.add(ReviewImage(review_id=review.id, media_id=media_id, position=position))
    await record_audit(
        session,
        action="review.created",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="product_review",
        resource_id=review.id,
        store_id=product.store_id,
        request=request,
        details={"product_id": str(product_id), "rating": review.rating, "images": len(media_ids)},
    )
    await session.flush()
    return ReviewOut(
        id=review.id,
        author=_first_name(auth.user.full_name),
        rating=review.rating,
        comment=review.comment,
        created_at=review.created_at,
        is_verified_purchase=review.is_verified_purchase,
        helpful_count=0,
        image_ids=media_ids,
    )


@mine_router.post("/{review_id}/vote")
async def vote_review(
    review_id: uuid.UUID,
    payload: VoteIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.REVIEW_WRITE))],
    session: DB,
) -> dict[str, Any]:
    review = await session.get(ProductReview, review_id)
    if review is None or review.status != "published":
        raise ApiError(404, "not_found", "Review not found")
    existing = await session.get(ReviewVote, {"review_id": review_id, "user_id": auth.user.id})
    if existing is None:
        session.add(ReviewVote(review_id=review_id, user_id=auth.user.id, is_helpful=payload.is_helpful))
    else:
        existing.is_helpful = payload.is_helpful
    await session.flush()
    helpful_count = (
        await session.execute(
            select(func.count(ReviewVote.review_id)).where(
                ReviewVote.review_id == review_id, ReviewVote.is_helpful.is_(True)
            )
        )
    ).scalar_one()
    total_votes = (
        await session.execute(select(func.count(ReviewVote.review_id)).where(ReviewVote.review_id == review_id))
    ).scalar_one()
    return {
        "review_id": str(review_id),
        "is_helpful": payload.is_helpful,
        "helpful_count": int(helpful_count),
        "total_votes": int(total_votes),
    }


@mine_router.post("/{review_id}/report", status_code=201)
async def report_review(
    review_id: uuid.UUID,
    payload: ReportIn,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.REVIEW_WRITE))],
    session: DB,
) -> dict[str, Any]:
    review = await session.get(ProductReview, review_id)
    if review is None or review.status == "rejected":
        raise ApiError(404, "not_found", "Review not found")
    existing = await session.execute(
        select(ReviewReport.id).where(ReviewReport.review_id == review_id, ReviewReport.reporter_id == auth.user.id)
    )
    if existing.scalar_one_or_none() is not None:
        raise ApiError(409, "report_exists", "You already reported this review")
    report = ReviewReport(
        review_id=review_id,
        reporter_id=auth.user.id,
        reason=payload.reason.strip(),
        status="open",
    )
    session.add(report)
    await session.flush()
    await record_audit(
        session,
        action="review.reported",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="review_report",
        resource_id=report.id,
        request=request,
        details={"review_id": str(review_id)},
    )
    return {"id": str(report.id), "review_id": str(review_id), "status": report.status}


@mine_router.get("/mine", response_model=list[dict[str, Any]])
async def list_my_reviews(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.REVIEW_WRITE))],
    session: DB,
) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(ProductReview, Product)
        .join(Product, Product.id == ProductReview.product_id)
        .where(ProductReview.customer_id == auth.user.id)
        .order_by(ProductReview.created_at.desc())
    )
    return [
        {
            "id": str(review.id),
            "product_id": str(review.product_id),
            "product_name_ar": product.name_ar,
            "product_name_en": product.name_en,
            "rating": review.rating,
            "comment": review.comment,
            "status": review.status,
            "created_at": review.created_at.isoformat() if review.created_at else None,
        }
        for review, product in rows.all()
    ]


class SellerReviewOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_name_ar: str
    product_name_en: str
    author: str
    rating: int
    comment: str
    status: str
    is_verified_purchase: bool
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
            status=review.status,
            is_verified_purchase=review.is_verified_purchase,
            created_at=review.created_at,
        )
        for review, product, full_name in rows.all()
    ]


AdminReviews = Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_REVIEW_MODERATE))]


@admin_router.get("/reports")
async def list_review_reports(
    _auth: AdminReviews,
    session: DB,
    status: Literal["open", "resolved", "dismissed"] | None = "open",
    limit: int = 100,
) -> dict[str, Any]:
    query = select(ReviewReport, ProductReview)
    query = query.join(ProductReview, ProductReview.id == ReviewReport.review_id)
    if status is not None:
        query = query.where(ReviewReport.status == status)
    query = query.order_by(ReviewReport.created_at.desc()).limit(min(max(limit, 1), 200))
    rows = (await session.execute(query)).all()
    return {
        "reports": [
            {
                "id": str(report.id),
                "review_id": str(review.id),
                "product_id": str(review.product_id),
                "rating": review.rating,
                "comment": review.comment,
                "review_status": review.status,
                "reporter_id": str(report.reporter_id),
                "reason": report.reason,
                "status": report.status,
                "created_at": report.created_at.isoformat() if report.created_at else None,
                "resolved_at": report.resolved_at.isoformat() if report.resolved_at else None,
            }
            for report, review in rows
        ]
    }


@admin_router.post("/{review_id}/moderate")
async def moderate_review(
    review_id: uuid.UUID,
    payload: ModerateIn,
    request: Request,
    auth: AdminReviews,
    session: DB,
) -> dict[str, Any]:
    review = await session.get(ProductReview, review_id)
    if review is None:
        raise ApiError(404, "not_found", "Review not found")
    previous = review.status
    if previous != payload.status:
        review.status = payload.status
        session.add(
            ReviewModeration(
                review_id=review.id,
                from_status=previous,
                to_status=payload.status,
                moderator_id=auth.user.id,
                note=payload.note.strip(),
            )
        )
    await record_audit(
        session,
        action="review.moderated",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="product_review",
        resource_id=review.id,
        request=request,
        details={"from": previous, "to": payload.status},
    )
    await session.flush()
    return {"id": str(review.id), "from_status": previous, "status": review.status}


@admin_router.post("/reports/{report_id}/resolve")
async def resolve_review_report(
    report_id: uuid.UUID,
    payload: ResolveReportIn,
    request: Request,
    auth: AdminReviews,
    session: DB,
) -> dict[str, Any]:
    report = await session.get(ReviewReport, report_id)
    if report is None:
        raise ApiError(404, "not_found", "Report not found")
    if report.status != "open":
        raise ApiError(409, "already_resolved", "Report has already been closed")
    report.status = payload.status
    report.resolved_by = auth.user.id
    report.resolved_at = utcnow()
    await session.flush()
    await record_audit(
        session,
        action="review_report.resolved",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="review_report",
        resource_id=report.id,
        request=request,
        details={"status": payload.status, "review_id": str(report.review_id)},
    )
    return {"id": str(report.id), "status": report.status}
