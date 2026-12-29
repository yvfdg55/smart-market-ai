"""Public search endpoints: semantic/keyword/hybrid product search and similar products."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.ai import service
from app.modules.catalog.models import Product

public_router = APIRouter(prefix="/search", tags=["search"])
similar_router = APIRouter(prefix="/catalog/products/{product_id}/similar", tags=["search"])
DB = Annotated[AsyncSession, Depends(get_db)]


class SearchItemOut(BaseModel):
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


class SearchOut(BaseModel):
    query: str
    mode: str
    sort: str
    items: list[SearchItemOut]


class SimilarOut(BaseModel):
    items: list[SearchItemOut]


def _item(product: Product, score: float) -> SearchItemOut:
    return SearchItemOut(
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
    )


@public_router.get("/products", response_model=SearchOut)
async def search_products_endpoint(
    session: DB,
    q: str = Query(min_length=1, max_length=200),
    mode: Literal["semantic", "keyword", "hybrid"] = "semantic",
    sort: Literal["relevance", "price_asc", "price_desc", "newest"] = "relevance",
    category_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    limit: int = Query(default=20, ge=1, le=50),
) -> SearchOut:
    results = await service.search_products(
        session,
        q,
        mode=mode,
        sort=sort,
        category_id=category_id,
        store_id=store_id,
        limit=limit,
    )
    return SearchOut(
        query=q,
        mode=mode,
        sort=sort,
        items=[_item(product, score) for product, score in results],
    )


@similar_router.get("", response_model=SimilarOut)
async def similar_products_endpoint(
    product_id: uuid.UUID,
    session: DB,
    limit: int = Query(default=8, ge=1, le=20),
) -> SimilarOut:
    product = await session.get(Product, product_id)
    if product is None or product.status != "published":
        raise ApiError(404, "not_found", "Product not found")
    results = await service.similar_products(session, product, limit=limit)
    return SimilarOut(items=[_item(item, score) for item, score in results])
