"""Seller analytics: totals and a daily series for the seller's own store.

Everything is computed from the store's ledger entries and suborders; the
store is always taken from the session, never from the request.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.core.timeutil import ensure_utc, utcnow
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.orders.models import LedgerEntry, OrderItem, Suborder

router = APIRouter(prefix="/seller/analytics", tags=["seller-analytics"])
DB = Annotated[AsyncSession, Depends(get_db)]


class SeriesPoint(BaseModel):
    date: date
    gross_cents: int
    orders: int


class TopProduct(BaseModel):
    product_id: uuid.UUID | None
    name_ar: str
    name_en: str
    quantity: int
    revenue_cents: int


class AnalyticsOut(BaseModel):
    days: int
    currency: str
    orders_count: int
    gross_sales_cents: int
    commission_cents: int
    refunds_cents: int
    commission_reversal_cents: int
    net_revenue_cents: int
    series: list[SeriesPoint]
    top_products: list[TopProduct]


@router.get("", response_model=AnalyticsOut)
async def seller_analytics(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_ANALYTICS_READ))],
    session: DB,
    days: int = Query(default=30, ge=1, le=180),
) -> AnalyticsOut:
    if auth.store_id is None:
        raise ApiError(409, "store_required", "Create your store before viewing analytics")
    store_id = auth.store_id

    now = utcnow()
    start = now - timedelta(days=days)
    end_date = ensure_utc(now).date()
    start_date = end_date - timedelta(days=days - 1)

    # Window filtering happens in Python so the same code is correct on
    # SQLite (tests) and PostgreSQL (production), where stored offsets differ.
    entries = [
        entry
        for entry in (
            await session.execute(
                select(LedgerEntry)
                .where(LedgerEntry.store_id == store_id)
                .order_by(LedgerEntry.created_at.asc())
            )
        )
        .scalars()
        .all()
        if ensure_utc(entry.created_at) >= start
    ]

    totals = {"sale": 0, "commission": 0, "refund": 0, "commission_reversal": 0}
    gross_by_day: dict[date, int] = {}
    currency = "EGP"
    for entry in entries:
        totals[entry.entry_type] = totals.get(entry.entry_type, 0) + entry.amount_cents
        if entry.entry_type == "sale":
            gross_by_day[ensure_utc(entry.created_at).date()] = (
                gross_by_day.get(ensure_utc(entry.created_at).date(), 0) + entry.amount_cents
            )
        currency = entry.currency or currency

    suborders = [
        suborder
        for suborder in (
            await session.execute(
                select(Suborder).where(
                    Suborder.store_id == store_id,
                    Suborder.status != "pending_payment",
                )
            )
        )
        .scalars()
        .all()
        if ensure_utc(suborder.created_at) >= start
    ]
    orders_by_day: dict[date, int] = {}
    for suborder in suborders:
        day = ensure_utc(suborder.created_at).date()
        orders_by_day[day] = orders_by_day.get(day, 0) + 1

    series: list[SeriesPoint] = []
    cursor = start_date
    while cursor <= end_date:
        series.append(
            SeriesPoint(
                date=cursor,
                gross_cents=gross_by_day.get(cursor, 0),
                orders=orders_by_day.get(cursor, 0),
            )
        )
        cursor += timedelta(days=1)

    quantity_sum = func.sum(OrderItem.quantity)
    revenue_sum = func.sum(OrderItem.line_total_cents)
    window_ids = [suborder.id for suborder in suborders]
    top_products: list[TopProduct] = []
    if window_ids:
        top_rows = await session.execute(
            select(
                OrderItem.product_id,
                OrderItem.name_ar,
                OrderItem.name_en,
                quantity_sum,
                revenue_sum,
            )
            .where(OrderItem.suborder_id.in_(window_ids))
            .group_by(OrderItem.product_id, OrderItem.name_ar, OrderItem.name_en)
            .order_by(quantity_sum.desc())
            .limit(5)
        )
        top_products = [
            TopProduct(
                product_id=product_id,
                name_ar=name_ar,
                name_en=name_en,
                quantity=int(quantity or 0),
                revenue_cents=int(revenue or 0),
            )
            for product_id, name_ar, name_en, quantity, revenue in top_rows.all()
        ]

    net = sum(totals.values())
    return AnalyticsOut(
        days=days,
        currency=currency,
        orders_count=len(suborders),
        gross_sales_cents=totals.get("sale", 0),
        commission_cents=-totals.get("commission", 0),
        refunds_cents=-totals.get("refund", 0),
        commission_reversal_cents=totals.get("commission_reversal", 0),
        net_revenue_cents=net,
        series=series,
        top_products=top_products,
    )
