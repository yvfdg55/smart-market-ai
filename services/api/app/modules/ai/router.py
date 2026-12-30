"""Customer-facing AI endpoints backed by the local embedding index."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.modules.ai import service
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.workers.dispatch import enqueue

router = APIRouter(prefix="/ai", tags=["ai"])
DB = Annotated[AsyncSession, Depends(get_db)]


class RecommendationItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name_ar: str
    name_en: str
    price_cents: int
    currency: str
    stock_quantity: int
    store_id: uuid.UUID
    category_id: uuid.UUID | None
    score: float
    reason: str


class RecommendationsOut(BaseModel):
    strategy: str
    items: list[RecommendationItemOut]


class ReindexOut(BaseModel):
    indexed: int | None = None
    queued: bool = False
    task_id: str | None = None


@router.get("/recommendations", response_model=RecommendationsOut)
async def recommendations(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.AI_RECOMMEND_READ))],
    session: DB,
    limit: int = Query(default=8, ge=1, le=20),
    strategy: Literal["content", "collaborative", "hybrid"] = "hybrid",
) -> RecommendationsOut:
    rows = await service.recommend_for_customer(session, auth.user.id, limit=limit, strategy=strategy)
    return RecommendationsOut(
        strategy=strategy,
        items=[
            RecommendationItemOut(
                id=product.id,
                slug=product.slug,
                name_ar=product.name_ar,
                name_en=product.name_en,
                price_cents=product.price_cents,
                currency=product.currency,
                stock_quantity=product.stock_quantity,
                store_id=product.store_id,
                category_id=product.category_id,
                score=round(score, 6),
                reason=reason,
            )
            for product, score, reason in rows
        ],
    )


@router.post("/index/rebuild", response_model=ReindexOut)
async def rebuild_index(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_AI_MANAGE))],
    session: DB,
    background: bool = Query(default=False),
) -> ReindexOut:
    if background:
        from app.workers.tasks import reindex_products

        task_id = enqueue(reindex_products)
        await record_audit(
            session,
            action="ai.index_rebuild_queued",
            actor_id=auth.user.id,
            actor_role=auth.user.role,
            resource_type="product_embeddings",
            details={"task_id": task_id},
        )
        return ReindexOut(queued=True, task_id=task_id)
    indexed = await service.reindex_all_products(session)
    await record_audit(
        session,
        action="ai.index_rebuilt",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="product_embeddings",
        details={"indexed": indexed},
    )
    return ReindexOut(indexed=indexed)
