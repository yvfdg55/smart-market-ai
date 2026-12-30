"""Coupon management API: platform coupons for admins and store coupons for sellers."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.promotions import service
from app.modules.promotions.models import Coupon

admin_router = APIRouter(prefix="/admin/coupons", tags=["coupons"])
seller_router = APIRouter(prefix="/seller/coupons", tags=["coupons"])
DB = Annotated[AsyncSession, Depends(get_db)]

AdminCoupons = Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_COUPONS_MANAGE))]
SellerCoupons = Annotated[AuthContext, Depends(require_capability(Capability.SELLER_COUPON_MANAGE))]


class CouponCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=3, max_length=40)
    description_ar: str = Field(default="", max_length=200)
    description_en: str = Field(default="", max_length=200)
    discount_type: Literal["fixed", "percent"]
    discount_value: int = Field(gt=0, le=100_000_000)
    currency: str = Field(default="EGP", pattern=r"^[A-Z]{3}$")
    min_order_cents: int = Field(default=0, ge=0)
    max_discount_cents: int | None = Field(default=None, gt=0)
    scope: Literal["platform", "seller"] = "platform"
    store_id: uuid.UUID | None = None
    usage_limit_total: int | None = Field(default=None, gt=0)
    usage_limit_per_customer: int | None = Field(default=None, gt=0)
    starts_at: datetime | None = None
    expires_at: datetime | None = None
    product_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    category_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _validate(self) -> CouponCreate:
        if self.discount_type == "percent" and self.discount_value > 100:
            raise ValueError("Percent discount cannot exceed 100")
        if self.scope == "platform" and self.store_id is not None:
            raise ValueError("Platform coupons must not set store_id")
        return self


class CouponUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class CouponOut(BaseModel):
    id: str
    code: str
    description_ar: str
    description_en: str
    discount_type: str
    discount_value: int
    currency: str
    min_order_cents: int
    max_discount_cents: int | None
    scope: str
    store_id: str | None
    usage_limit_total: int | None
    usage_limit_per_customer: int | None
    used_count: int
    starts_at: str | None
    expires_at: str | None
    is_active: bool
    product_ids: list[str]
    category_ids: list[str]
    created_at: str | None


@admin_router.get("", response_model=dict[str, Any])
async def admin_list_coupons(_auth: AdminCoupons, session: DB, limit: int = 100) -> dict[str, Any]:
    coupons = await service.list_coupons(session, limit=max(1, min(limit, 200)))
    return {"coupons": [await service.coupon_view(session, coupon) for coupon in coupons]}


@admin_router.post("", status_code=201, response_model=dict[str, Any])
async def admin_create_coupon(
    payload: CouponCreate,
    request: Request,
    auth: AdminCoupons,
    session: DB,
) -> dict[str, Any]:
    data = payload.model_dump()
    coupon = await service.create_coupon(
        session,
        data=data,
        created_by=auth.user.id,
        store_id=data.get("store_id"),
    )
    await record_audit(
        session,
        action="coupon.created",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="coupon",
        resource_id=coupon.id,
        store_id=coupon.store_id,
        request=request,
        details={"code": coupon.code, "scope": coupon.scope},
    )
    return await service.coupon_view(session, coupon)


@admin_router.patch("/{coupon_id}", response_model=dict[str, Any])
async def admin_update_coupon(
    coupon_id: uuid.UUID,
    payload: CouponUpdate,
    request: Request,
    auth: AdminCoupons,
    session: DB,
) -> dict[str, Any]:
    coupon = await session.get(Coupon, coupon_id)
    if coupon is None:
        raise ApiError(404, "not_found", "Coupon not found")
    coupon.is_active = payload.is_active
    await session.flush()
    await record_audit(
        session,
        action="coupon.updated",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="coupon",
        resource_id=coupon.id,
        store_id=coupon.store_id,
        request=request,
        details={"code": coupon.code, "is_active": coupon.is_active},
    )
    return await service.coupon_view(session, coupon)


@seller_router.get("", response_model=dict[str, Any])
async def seller_list_coupons(auth: SellerCoupons, session: DB, limit: int = 100) -> dict[str, Any]:
    if auth.store_id is None:
        raise ApiError(409, "store_required", "Create your store first")
    coupons = await service.list_coupons(session, store_id=auth.store_id, limit=max(1, min(limit, 200)))
    return {"coupons": [await service.coupon_view(session, coupon) for coupon in coupons]}


@seller_router.post("", status_code=201, response_model=dict[str, Any])
async def seller_create_coupon(
    payload: CouponCreate,
    request: Request,
    auth: SellerCoupons,
    session: DB,
) -> dict[str, Any]:
    if auth.store_id is None:
        raise ApiError(409, "store_required", "Create your store first")
    data = payload.model_dump()
    data["scope"] = "seller"
    data["store_id"] = auth.store_id
    coupon = await service.create_coupon(session, data=data, created_by=auth.user.id, store_id=auth.store_id)
    await record_audit(
        session,
        action="coupon.created",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="coupon",
        resource_id=coupon.id,
        store_id=auth.store_id,
        request=request,
        details={"code": coupon.code, "scope": coupon.scope},
    )
    return await service.coupon_view(session, coupon)


@seller_router.patch("/{coupon_id}", response_model=dict[str, Any])
async def seller_update_coupon(
    coupon_id: uuid.UUID,
    payload: CouponUpdate,
    request: Request,
    auth: SellerCoupons,
    session: DB,
) -> dict[str, Any]:
    coupon = await session.get(Coupon, coupon_id)
    if coupon is None or auth.store_id is None or coupon.store_id != auth.store_id:
        raise ApiError(404, "not_found", "Coupon not found")
    if coupon.scope != "seller":
        raise ApiError(403, "forbidden", "You cannot modify this coupon")
    coupon.is_active = payload.is_active
    await session.flush()
    await record_audit(
        session,
        action="coupon.updated",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="coupon",
        resource_id=coupon.id,
        store_id=coupon.store_id,
        request=request,
        details={"code": coupon.code, "is_active": coupon.is_active},
    )
    return await service.coupon_view(session, coupon)
