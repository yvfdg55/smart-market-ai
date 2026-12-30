"""Operational intelligence: demand forecast, inventory alerts, pricing suggestions, fraud signals.

Everything here is read-only: the module computes documented proposals with
their reasons and never writes to commerce tables (orders, products, prices,
stock). A human (seller or admin) decides what to do with each proposal.
"""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import ensure_utc, utcnow
from app.modules.catalog.models import Product
from app.modules.identity.models import User
from app.modules.orders.models import Order, OrderItem, ReturnRequest, Suborder

FORECAST_LOOKBACK_DAYS = 56
LEAD_TIME_DAYS = 7
LOW_COVER_DAYS = 7.0
HIGH_COVER_DAYS = 60.0
DEFAULT_THRESHOLD = 50


def _today() -> date:
    return ensure_utc(utcnow()).date()


async def _store_sales_history(
    session: AsyncSession, store_id: uuid.UUID, start: date
) -> dict[uuid.UUID, dict[date, int]]:
    """Daily paid units per product for a store (refunds are not subtracted: this is demand)."""
    rows = await session.execute(
        select(OrderItem.product_id, OrderItem.quantity, Suborder.created_at)
        .join(Suborder, Suborder.id == OrderItem.suborder_id)
        .where(Suborder.store_id == store_id, Suborder.status != "pending_payment")
    )
    history: dict[uuid.UUID, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for product_id, quantity, created_at in rows.all():
        if product_id is None:
            continue
        day = ensure_utc(created_at).date()
        if day < start:
            continue
        history[product_id][day] += int(quantity)
    return history


def forecast_series(history: dict[date, int], today: date, days: int) -> list[float]:
    """Weekday-blended forecast: half same-weekday average, half recent 7-day level."""
    recent_window = [history.get(today - timedelta(days=offset), 0) for offset in range(7)]
    recent_level = sum(recent_window) / 7
    weekday_values: dict[int, list[int]] = defaultdict(list)
    for offset in range(28):
        day = today - timedelta(days=offset)
        weekday_values[day.weekday()].append(history.get(day, 0))
    weekday_average = {
        weekday: (sum(values) / len(values) if values else 0.0)
        for weekday, values in weekday_values.items()
    }
    forecast: list[float] = []
    for offset in range(1, days + 1):
        target = today + timedelta(days=offset)
        seasonal = weekday_average.get(target.weekday(), 0.0)
        forecast.append(round(max(0.0, 0.5 * seasonal + 0.5 * recent_level), 2))
    return forecast


def _naive_series(history: dict[date, int], today: date, days: int) -> list[float]:
    recent_window = [history.get(today - timedelta(days=offset), 0) for offset in range(7)]
    level = sum(recent_window) / 7
    return [round(level, 2)] * days


async def seller_forecast(
    session: AsyncSession, store_id: uuid.UUID, *, days: int = 14, lookback: int = 90
) -> dict[str, Any]:
    today = _today()
    start = today - timedelta(days=max(lookback, FORECAST_LOOKBACK_DAYS))
    history = await _store_sales_history(session, store_id, start)
    products = list(
        (
            await session.execute(
                select(Product).where(Product.store_id == store_id, Product.status != "archived")
            )
        ).scalars()
    )

    items: list[dict[str, Any]] = []
    store_totals = [0.0] * days
    for product in products:
        series = history.get(product.id, {})
        if not series and product.stock_quantity == 0:
            continue
        daily = forecast_series(series, today, days)
        for index, value in enumerate(daily):
            store_totals[index] += value
        expected_lead = sum(daily[: min(days, LEAD_TIME_DAYS)])
        avg_daily = sum(series.get(today - timedelta(days=offset), 0) for offset in range(30)) / 30
        days_of_cover = round(product.stock_quantity / avg_daily, 1) if avg_daily > 0 else None
        if avg_daily > 0 and product.stock_quantity < expected_lead:
            risk = "high" if product.stock_quantity < expected_lead * 0.5 else "medium"
        else:
            risk = "none"
        items.append(
            {
                "product_id": product.id,
                "name_ar": product.name_ar,
                "name_en": product.name_en,
                "current_stock": product.stock_quantity,
                "avg_daily_units": round(avg_daily, 2),
                "days_of_cover": days_of_cover,
                "expected_units_lead_time": round(expected_lead, 2),
                "stockout_risk": risk,
                "daily_forecast": [
                    {"date": (today + timedelta(days=offset + 1)).isoformat(), "units": value}
                    for offset, value in enumerate(daily)
                ],
            }
        )
    items.sort(
        key=lambda item: (
            item["stockout_risk"] == "none",
            -item["expected_units_lead_time"],
        )
    )
    return {
        "method": "weekday_blend_v1",
        "baseline": "naive_last_7_day_average",
        "days": days,
        "lead_time_days": LEAD_TIME_DAYS,
        "generated_for": today.isoformat(),
        "store_daily_forecast": [
            {"date": (today + timedelta(days=offset + 1)).isoformat(), "units": round(total, 2)}
            for offset, total in enumerate(store_totals)
        ],
        "items": items[:50],
    }


async def inventory_alerts(session: AsyncSession, store_id: uuid.UUID) -> list[dict[str, Any]]:
    today = _today()
    start = today - timedelta(days=29)
    history = await _store_sales_history(session, store_id, start)
    products = list(
        (
            await session.execute(
                select(Product).where(Product.store_id == store_id, Product.status != "archived")
            )
        ).scalars()
    )
    alerts: list[dict[str, Any]] = []
    for product in products:
        units_30 = sum(history.get(product.id, {}).values())
        avg_daily = units_30 / 30
        days_of_cover = round(product.stock_quantity / avg_daily, 1) if avg_daily > 0 else None
        reason: str | None = None
        severity = "low"
        suggested_reorder = 0
        if product.stock_quantity == 0 and (units_30 > 0 or product.status == "published"):
            reason, severity = "out_of_stock", "high"
            suggested_reorder = max(1, int(round(avg_daily * LEAD_TIME_DAYS)))
        elif avg_daily > 0 and days_of_cover is not None and days_of_cover < LOW_COVER_DAYS:
            reason, severity = "stockout_risk", "high"
            suggested_reorder = max(
                1, int(round(avg_daily * LEAD_TIME_DAYS)) - product.stock_quantity
            )
        elif product.stock_quantity > 0 and units_30 == 0:
            reason, severity = "dead_stock", "medium"
        elif avg_daily > 0 and days_of_cover is not None and days_of_cover > HIGH_COVER_DAYS:
            reason, severity = "overstock", "medium"
        if reason is None:
            continue
        alerts.append(
            {
                "product_id": product.id,
                "name_ar": product.name_ar,
                "name_en": product.name_en,
                "stock_quantity": product.stock_quantity,
                "units_last_30_days": units_30,
                "avg_daily_units": round(avg_daily, 2),
                "days_of_cover": days_of_cover,
                "reason": reason,
                "severity": severity,
                "suggested_reorder_units": max(0, suggested_reorder),
            }
        )
    order = {"high": 0, "medium": 1, "low": 2}
    alerts.sort(key=lambda alert: (order[alert["severity"]], alert["product_id"].hex))
    return alerts


async def _market_medians(session: AsyncSession) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(Product.category_id, Product.price_cents).where(
            Product.status == "published", Product.category_id.is_not(None)
        )
    )
    prices: dict[uuid.UUID, list[int]] = defaultdict(list)
    for category_id, price_cents in rows.all():
        if category_id is not None:
            prices[category_id].append(int(price_cents))
    return {
        category_id: int(statistics.median(values))
        for category_id, values in prices.items()
        if len(values) >= 2
    }


def _clamp_price(price_cents: int, target_cents: int) -> int:
    low = max(100, int(round(price_cents * 0.85)))
    high = int(round(price_cents * 1.15))
    return max(low, min(high, int(round(target_cents))))


async def pricing_suggestions(session: AsyncSession, store_id: uuid.UUID) -> list[dict[str, Any]]:
    today = _today()
    start = today - timedelta(days=29)
    history = await _store_sales_history(session, store_id, start)
    market_medians = await _market_medians(session)
    products = list(
        (
            await session.execute(
                select(Product).where(Product.store_id == store_id, Product.status == "published")
            )
        ).scalars()
    )
    suggestions: list[dict[str, Any]] = []
    for product in products:
        series = history.get(product.id, {})
        units_last_14 = sum(
            series.get(today - timedelta(days=offset), 0) for offset in range(14)
        )
        units_prev_14 = sum(
            series.get(today - timedelta(days=offset), 0) for offset in range(14, 28)
        )
        units_30 = units_last_14 + units_prev_14
        avg_daily = units_30 / 30
        days_of_cover = round(product.stock_quantity / avg_daily, 1) if avg_daily > 0 else None
        if units_prev_14 > 0:
            momentum = (units_last_14 - units_prev_14) / units_prev_14
        elif units_last_14 > 0:
            momentum = 1.0
        else:
            momentum = 0.0
        market_median = (
            market_medians.get(product.category_id) if product.category_id is not None else None
        )

        action = "keep"
        reason = "no_signal"
        target = product.price_cents
        if market_median and product.price_cents > market_median * 1.3 and momentum <= 0:
            action, reason = "lower", "above_market"
            target = min(int(round(product.price_cents * 0.9)), int(round(market_median * 1.1)))
        elif market_median and product.price_cents < market_median * 0.7 and momentum >= 0:
            action, reason = "raise", "below_market"
            target = max(int(round(product.price_cents * 1.05)), int(round(market_median * 0.95)))
        elif days_of_cover is not None and days_of_cover < 5 and momentum > 0.2:
            action, reason = "raise", "high_demand_low_stock"
            target = int(round(product.price_cents * 1.08))
        elif avg_daily > 0 and days_of_cover is not None and days_of_cover > 60 and momentum < 0:
            action, reason = "lower", "slow_moving_overstock"
            target = int(round(product.price_cents * 0.9))
        elif product.stock_quantity > 0 and units_30 == 0:
            action, reason = "lower", "dead_stock"
            target = int(round(product.price_cents * 0.9))

        suggested = _clamp_price(product.price_cents, target) if action != "keep" else product.price_cents
        if suggested == product.price_cents:
            action, reason = "keep", "bound_reached" if action != "keep" else reason
            suggested = product.price_cents
        suggestions.append(
            {
                "product_id": product.id,
                "name_ar": product.name_ar,
                "name_en": product.name_en,
                "current_price_cents": product.price_cents,
                "suggested_price_cents": suggested,
                "action": action,
                "reason": reason,
                "signals": {
                    "units_last_14_days": units_last_14,
                    "units_previous_14_days": units_prev_14,
                    "momentum": round(momentum, 2),
                    "days_of_cover": days_of_cover,
                    "market_median_cents": market_median,
                },
            }
        )
    suggestions.sort(key=lambda item: (item["action"] == "keep", item["product_id"].hex))
    return suggestions


def _median(values: list[int]) -> int:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return int((ordered[middle - 1] + ordered[middle]) / 2)


async def fraud_signals(
    session: AsyncSession, *, lookback_days: int = 30, threshold: int = DEFAULT_THRESHOLD, limit: int = 50
) -> dict[str, Any]:
    now = utcnow()
    since = now - timedelta(days=lookback_days)
    week_ago = now - timedelta(days=7)

    orders = [
        order
        for order in (
            await session.execute(select(Order).where(Order.status != "pending_payment"))
        ).scalars()
        if ensure_utc(order.created_at) >= since
    ]
    if not orders:
        return {"method": "rules_v1", "threshold": threshold, "scanned_orders": 0, "flagged": []}

    customer_ids = {order.customer_id for order in orders}
    users = {
        user.id: user
        for user in (await session.execute(select(User).where(User.id.in_(customer_ids)))).scalars()
    }
    all_orders: dict[uuid.UUID, list[Order]] = defaultdict(list)
    for order in (await session.execute(select(Order).where(Order.customer_id.in_(customer_ids)))).scalars():
        all_orders[order.customer_id].append(order)

    returns = [
        request
        for request in (
            await session.execute(
                select(ReturnRequest).where(ReturnRequest.customer_id.in_(customer_ids))
            )
        ).scalars()
        if ensure_utc(request.created_at) >= since
    ]
    returns_by_customer: dict[uuid.UUID, list[ReturnRequest]] = defaultdict(list)
    for request in returns:
        returns_by_customer[request.customer_id].append(request)

    flagged: list[dict[str, Any]] = []
    for order in orders:
        customer = users.get(order.customer_id)
        if customer is None:
            continue
        account_age_hours = (ensure_utc(order.created_at) - ensure_utc(customer.created_at)).total_seconds() / 3600
        customer_orders = all_orders.get(order.customer_id, [])
        customer_returns = returns_by_customer.get(order.customer_id, [])
        recent_returns = [r for r in customer_returns if ensure_utc(r.created_at) >= week_ago]
        refunded = [r for r in customer_returns if r.status == "refunded"]

        score = 0
        reasons: list[str] = []
        if account_age_hours < 24 and order.total_cents >= 50_000:
            score += 40
            reasons.append("new_account_high_value")
        if len(customer_orders) >= 3:
            median_total = _median([item.total_cents for item in customer_orders])
            if median_total > 0 and order.total_cents >= 3 * median_total:
                score += 25
                reasons.append("amount_outlier")
        if len(customer_orders) >= 2 and refunded and len(refunded) / len(customer_orders) >= 0.5:
            score += 25
            reasons.append("high_refund_rate")
        if len(recent_returns) >= 3:
            score += 25
            reasons.append("repeated_returns")
        if account_age_hours < 24 * 7 and len(
            [item for item in customer_orders if ensure_utc(item.created_at) >= now - timedelta(days=1)]
        ) >= 5:
            score += 20
            reasons.append("order_velocity")

        if score >= threshold:
            flagged.append(
                {
                    "order_id": order.id,
                    "customer_id": order.customer_id,
                    "order_total_cents": order.total_cents,
                    "order_created_at": order.created_at,
                    "score": min(score, 100),
                    "reasons": reasons,
                }
            )

    flagged.sort(key=lambda item: item["score"], reverse=True)
    return {
        "method": "rules_v1",
        "threshold": threshold,
        "lookback_days": lookback_days,
        "scanned_orders": len(orders),
        "flagged": flagged[:limit],
    }
