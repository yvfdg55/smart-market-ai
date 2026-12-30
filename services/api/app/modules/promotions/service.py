"""Coupon validation, discount quoting and redemption accounting.

Discounts are always computed on the server from authoritative prices and
eligible lines; the client only supplies a code. Total and per-customer
limits are counted from ``coupon_redemptions`` while the coupon row is
locked in the checkout transaction, so concurrent checkouts cannot
over-redeem on PostgreSQL.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.core.timeutil import ensure_utc, utcnow
from app.modules.catalog.models import Category, Product
from app.modules.promotions.models import (
    Coupon,
    CouponRedemption,
    Promotion,
    PromotionCategory,
    PromotionProduct,
)
from app.modules.stores.models import Store

CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,39}$")


def normalize_code(value: str) -> str:
    code = (value or "").strip().upper()
    if not CODE_PATTERN.match(code):
        raise ApiError(422, "invalid_coupon_code", "Coupon code must be 3-40 letters, digits, - or _")
    return code


@dataclass(frozen=True)
class CouponQuote:
    coupon_id: uuid.UUID
    code: str
    discount_cents: int
    eligible_subtotal_cents: int
    per_store_discount: dict[uuid.UUID, int]
    description_ar: str = ""
    description_en: str = ""


async def create_coupon(
    session: AsyncSession,
    *,
    data: dict[str, Any],
    created_by: uuid.UUID,
    store_id: uuid.UUID | None = None,
) -> Coupon:
    code = normalize_code(str(data.get("code", "")))
    existing = (await session.execute(select(Coupon.id).where(Coupon.code == code))).scalar_one_or_none()
    if existing is not None:
        raise ApiError(409, "coupon_code_taken", "A coupon with this code already exists")

    scope = str(data.get("scope", "platform"))
    if scope not in {"platform", "seller"}:
        raise ApiError(422, "invalid_coupon_scope", "scope must be platform or seller")
    if scope == "seller":
        if store_id is None:
            raise ApiError(422, "store_required", "A seller coupon needs a store")
        if await session.get(Store, store_id) is None:
            raise ApiError(422, "unknown_store", "Store does not exist")
    elif store_id is not None:
        raise ApiError(422, "invalid_coupon_scope", "A platform coupon must not be tied to a store")

    discount_type = str(data.get("discount_type", "fixed"))
    if discount_type not in {"fixed", "percent"}:
        raise ApiError(422, "invalid_discount_type", "discount_type must be fixed or percent")
    discount_value = int(data.get("discount_value", 0))
    if discount_value <= 0:
        raise ApiError(422, "invalid_discount_value", "Discount must be positive")
    if discount_type == "percent" and discount_value > 100:
        raise ApiError(422, "invalid_discount_value", "Percent discount cannot exceed 100")

    starts_at: datetime | None = data.get("starts_at")
    expires_at: datetime | None = data.get("expires_at")
    if starts_at is not None and expires_at is not None and ensure_utc(expires_at) <= ensure_utc(starts_at):
        raise ApiError(422, "invalid_coupon_window", "expires_at must be after starts_at")

    product_ids = list(dict.fromkeys(data.get("product_ids") or []))
    category_ids = list(dict.fromkeys(data.get("category_ids") or []))
    if product_ids:
        found_products = set(
            (await session.execute(select(Product.id, Product.store_id).where(Product.id.in_(product_ids)))).all()
        )  # type: ignore[arg-type]
        if len({row[0] for row in found_products}) != len(product_ids):
            raise ApiError(422, "unknown_product", "One or more coupon products do not exist")
        if scope == "seller" and any(row[1] != store_id for row in found_products):
            raise ApiError(422, "invalid_coupon_scope", "Coupon products must belong to your store")
    if category_ids:
        found_categories = set(
            (await session.execute(select(Category.id).where(Category.id.in_(category_ids)))).scalars()
        )
        if len(found_categories) != len(category_ids):
            raise ApiError(422, "unknown_category", "One or more coupon categories do not exist")

    coupon = Coupon(
        code=code,
        description_ar=str(data.get("description_ar", ""))[:200],
        description_en=str(data.get("description_en", ""))[:200],
        discount_type=discount_type,
        discount_value=discount_value,
        currency=str(data.get("currency", "EGP")).upper(),
        min_order_cents=int(data.get("min_order_cents", 0)),
        max_discount_cents=data.get("max_discount_cents"),
        scope=scope,
        store_id=store_id,
        usage_limit_total=data.get("usage_limit_total"),
        usage_limit_per_customer=data.get("usage_limit_per_customer"),
        starts_at=starts_at,
        expires_at=expires_at,
        is_active=bool(data.get("is_active", True)),
        created_by=created_by,
    )
    session.add(coupon)
    await session.flush()

    promotion = Promotion(
        coupon_id=coupon.id,
        store_id=store_id,
        name=f"Promotion {code}",
        is_active=True,
    )
    session.add(promotion)
    await session.flush()
    for product_id in product_ids:
        session.add(PromotionProduct(promotion_id=promotion.id, product_id=product_id))
    for category_id in category_ids:
        session.add(PromotionCategory(promotion_id=promotion.id, category_id=category_id))
    await session.flush()
    return coupon


async def list_coupons(session: AsyncSession, *, store_id: uuid.UUID | None = None, limit: int = 100) -> list[Coupon]:
    query = select(Coupon)
    if store_id is not None:
        query = query.where(Coupon.scope == "seller", Coupon.store_id == store_id)
    query = query.order_by(Coupon.created_at.desc()).limit(limit)
    return list((await session.execute(query)).scalars())


async def coupon_restrictions(session: AsyncSession, coupon_id: uuid.UUID) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    promotion = (await session.execute(select(Promotion).where(Promotion.coupon_id == coupon_id))).scalar_one_or_none()
    if promotion is None:
        return [], []
    product_ids = list(
        (
            await session.execute(
                select(PromotionProduct.product_id).where(PromotionProduct.promotion_id == promotion.id)
            )
        ).scalars()
    )
    category_ids = list(
        (
            await session.execute(
                select(PromotionCategory.category_id).where(PromotionCategory.promotion_id == promotion.id)
            )
        ).scalars()
    )
    return product_ids, category_ids


async def coupon_view(session: AsyncSession, coupon: Coupon) -> dict[str, Any]:
    product_ids, category_ids = await coupon_restrictions(session, coupon.id)
    total_redemptions = (
        await session.execute(select(func.count(CouponRedemption.id)).where(CouponRedemption.coupon_id == coupon.id))
    ).scalar_one()
    return {
        "id": str(coupon.id),
        "code": coupon.code,
        "description_ar": coupon.description_ar,
        "description_en": coupon.description_en,
        "discount_type": coupon.discount_type,
        "discount_value": coupon.discount_value,
        "currency": coupon.currency,
        "min_order_cents": coupon.min_order_cents,
        "max_discount_cents": coupon.max_discount_cents,
        "scope": coupon.scope,
        "store_id": str(coupon.store_id) if coupon.store_id else None,
        "usage_limit_total": coupon.usage_limit_total,
        "usage_limit_per_customer": coupon.usage_limit_per_customer,
        "used_count": int(total_redemptions),
        "starts_at": ensure_utc(coupon.starts_at).isoformat() if coupon.starts_at else None,
        "expires_at": ensure_utc(coupon.expires_at).isoformat() if coupon.expires_at else None,
        "is_active": coupon.is_active,
        "product_ids": [str(value) for value in product_ids],
        "category_ids": [str(value) for value in category_ids],
        "created_at": ensure_utc(coupon.created_at).isoformat() if coupon.created_at else None,
    }


async def quote_coupon(
    session: AsyncSession,
    *,
    code: str,
    customer_id: uuid.UUID,
    lines: Sequence[tuple[Product, Any, int, int]],
    currency: str,
) -> CouponQuote:
    """Validate a code against the checkout lines and compute the discount."""
    normalized = normalize_code(code)
    coupon = (
        await session.execute(select(Coupon).where(Coupon.code == normalized).with_for_update())
    ).scalar_one_or_none()
    if coupon is None or not coupon.is_active:
        raise ApiError(409, "coupon_invalid", "This coupon is not valid")

    now = utcnow()
    if coupon.starts_at is not None and ensure_utc(coupon.starts_at) > now:
        raise ApiError(409, "coupon_invalid", "This coupon is not active yet")
    if coupon.expires_at is not None and ensure_utc(coupon.expires_at) <= now:
        raise ApiError(409, "coupon_invalid", "This coupon has expired")
    if coupon.currency != currency:
        raise ApiError(409, "coupon_wrong_currency", "This coupon is for another currency")

    eligible = [line for line in lines if coupon.scope == "platform" or line[0].store_id == coupon.store_id]
    promotion = (
        await session.execute(select(Promotion).where(Promotion.coupon_id == coupon.id, Promotion.is_active.is_(True)))
    ).scalar_one_or_none()
    if promotion is not None:
        product_ids = set(
            (
                await session.execute(
                    select(PromotionProduct.product_id).where(PromotionProduct.promotion_id == promotion.id)
                )
            ).scalars()
        )
        category_ids = set(
            (
                await session.execute(
                    select(PromotionCategory.category_id).where(PromotionCategory.promotion_id == promotion.id)
                )
            ).scalars()
        )
        if product_ids or category_ids:
            eligible = [
                line
                for line in eligible
                if line[0].id in product_ids
                or (line[0].category_id is not None and line[0].category_id in category_ids)
            ]

    eligible_subtotal = sum(unit * quantity for _product, _variant, quantity, unit in eligible)
    if eligible_subtotal <= 0:
        raise ApiError(409, "coupon_not_applicable", "This coupon does not apply to your cart")
    if eligible_subtotal < coupon.min_order_cents:
        raise ApiError(409, "coupon_not_applicable", "Order does not meet the coupon minimum")

    if coupon.usage_limit_total is not None:
        used_total = (
            await session.execute(
                select(func.count(CouponRedemption.id)).where(CouponRedemption.coupon_id == coupon.id)
            )
        ).scalar_one()
        if used_total >= coupon.usage_limit_total:
            raise ApiError(409, "coupon_exhausted", "This coupon reached its usage limit")
    if coupon.usage_limit_per_customer is not None:
        used_by_customer = (
            await session.execute(
                select(func.count(CouponRedemption.id)).where(
                    CouponRedemption.coupon_id == coupon.id,
                    CouponRedemption.customer_id == customer_id,
                )
            )
        ).scalar_one()
        if used_by_customer >= coupon.usage_limit_per_customer:
            raise ApiError(409, "coupon_limit_reached", "You already used this coupon")

    if coupon.discount_type == "fixed":
        discount = min(coupon.discount_value, eligible_subtotal)
    else:
        discount = eligible_subtotal * coupon.discount_value // 100
    if coupon.max_discount_cents is not None:
        discount = min(discount, coupon.max_discount_cents)
    discount = min(discount, eligible_subtotal)
    if discount <= 0:
        raise ApiError(409, "coupon_not_applicable", "This coupon yields no discount")

    by_store: dict[uuid.UUID, int] = defaultdict(int)
    for product, _variant, quantity, unit in eligible:
        by_store[product.store_id] += unit * quantity
    per_store: dict[uuid.UUID, int] = {
        store: discount * amount // eligible_subtotal for store, amount in by_store.items()
    }
    remainder = discount - sum(per_store.values())
    if remainder > 0:
        largest = max(by_store, key=lambda store: by_store[store])
        per_store[largest] += remainder

    return CouponQuote(
        coupon_id=coupon.id,
        code=coupon.code,
        discount_cents=discount,
        eligible_subtotal_cents=eligible_subtotal,
        per_store_discount=per_store,
        description_ar=coupon.description_ar,
        description_en=coupon.description_en,
    )


async def redeem_coupon(
    session: AsyncSession,
    *,
    quote: CouponQuote,
    customer_id: uuid.UUID,
    order_id: uuid.UUID,
    currency: str,
) -> CouponRedemption:
    redemption = CouponRedemption(
        coupon_id=quote.coupon_id,
        customer_id=customer_id,
        order_id=order_id,
        discount_cents=quote.discount_cents,
        currency=currency,
    )
    session.add(redemption)
    await session.flush()
    return redemption
