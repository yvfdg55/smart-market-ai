"""Read-only operational intelligence endpoints for sellers and admins."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.insights import service

seller_router = APIRouter(prefix="/seller", tags=["insights"])
admin_router = APIRouter(prefix="/admin", tags=["insights"])
DB = Annotated[AsyncSession, Depends(get_db)]


def _require_store(auth: AuthContext) -> uuid.UUID:
    if auth.store_id is None:
        raise ApiError(409, "store_required", "Create your store before viewing insights")
    return auth.store_id


class ForecastPoint(BaseModel):
    date: str
    units: float


class ForecastItem(BaseModel):
    product_id: uuid.UUID
    name_ar: str
    name_en: str
    current_stock: int
    avg_daily_units: float
    days_of_cover: float | None
    expected_units_lead_time: float
    stockout_risk: str
    daily_forecast: list[ForecastPoint]


class ForecastOut(BaseModel):
    method: str
    baseline: str
    days: int
    lead_time_days: int
    generated_for: str
    store_daily_forecast: list[ForecastPoint]
    items: list[ForecastItem]


class InventoryAlertOut(BaseModel):
    product_id: uuid.UUID
    name_ar: str
    name_en: str
    stock_quantity: int
    units_last_30_days: int
    avg_daily_units: float
    days_of_cover: float | None
    reason: str
    severity: str
    suggested_reorder_units: int


class PricingSuggestionOut(BaseModel):
    product_id: uuid.UUID
    name_ar: str
    name_en: str
    current_price_cents: int
    suggested_price_cents: int
    action: str
    reason: str
    signals: dict[str, float | int | None]


class FraudFlagOut(BaseModel):
    order_id: uuid.UUID
    customer_id: uuid.UUID
    order_total_cents: int
    order_created_at: datetime
    score: int
    reasons: list[str]


class FraudSignalsOut(BaseModel):
    method: str
    threshold: int
    lookback_days: int
    scanned_orders: int
    flagged: list[FraudFlagOut]


@seller_router.get("/forecast", response_model=ForecastOut)
async def seller_forecast_endpoint(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_ANALYTICS_READ))],
    session: DB,
    days: int = Query(default=14, ge=7, le=30),
    lookback: int = Query(default=90, ge=30, le=180),
) -> ForecastOut:
    store_id = _require_store(auth)
    result = await service.seller_forecast(session, store_id, days=days, lookback=lookback)
    return ForecastOut.model_validate(result)


@seller_router.get("/inventory-alerts", response_model=list[InventoryAlertOut])
async def inventory_alerts_endpoint(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_ANALYTICS_READ))],
    session: DB,
) -> list[InventoryAlertOut]:
    store_id = _require_store(auth)
    alerts = await service.inventory_alerts(session, store_id)
    return [InventoryAlertOut.model_validate(alert) for alert in alerts]


@seller_router.get("/pricing-suggestions", response_model=list[PricingSuggestionOut])
async def pricing_suggestions_endpoint(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_ANALYTICS_READ))],
    session: DB,
) -> list[PricingSuggestionOut]:
    store_id = _require_store(auth)
    suggestions = await service.pricing_suggestions(session, store_id)
    return [PricingSuggestionOut.model_validate(item) for item in suggestions]


@admin_router.get("/fraud-signals", response_model=FraudSignalsOut)
async def fraud_signals_endpoint(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_FRAUD_READ))],
    session: DB,
    lookback_days: int = Query(default=30, ge=1, le=90),
    threshold: int = Query(default=50, ge=10, le=100),
    limit: int = Query(default=50, ge=1, le=200),
) -> FraudSignalsOut:
    result = await service.fraud_signals(
        session, lookback_days=lookback_days, threshold=threshold, limit=limit
    )
    return FraudSignalsOut.model_validate(result)
