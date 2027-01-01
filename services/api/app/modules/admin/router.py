"""Administration endpoints.

Every endpoint names the capability it needs; role assignment is reserved
to SUPER_ADMIN, and no administrator can change their own role.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.timeutil import ensure_utc, utcnow
from app.modules.admin.models import PlatformSetting
from app.modules.ai import service as ai_service
from app.modules.audit.models import AuditEvent
from app.modules.catalog.models import Category, Product
from app.modules.identity import service as identity_service
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.models import User, UserSession
from app.modules.identity.rbac import Capability, Role
from app.modules.orders import service as orders_service
from app.modules.orders.models import LedgerEntry, Order, Refund, ReturnRequest
from app.modules.stores.models import Store

router = APIRouter(prefix="/admin", tags=["admin"])
DB = Annotated[AsyncSession, Depends(get_db)]


class UserAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    mfa_enabled: bool
    created_at: datetime


class RoleUpdateRequest(BaseModel):
    role: Role


class StoreAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    slug: str
    status: str
    created_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor_id: str | None
    actor_role: str | None
    action: str
    resource_type: str | None
    resource_id: str | None
    store_id: str | None
    request_id: str | None


@router.get("/users", response_model=list[UserAdminOut])
async def list_users(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_USER_READ))],
    session: DB,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[User]:
    result = await session.execute(select(User).order_by(User.created_at.desc()).limit(limit))
    return list(result.scalars().all())


@router.patch("/users/{user_id}/role", response_model=UserAdminOut)
async def set_user_role(
    user_id: uuid.UUID,
    payload: RoleUpdateRequest,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_ROLE_ASSIGN))],
    session: DB,
) -> User:
    target = await session.get(User, user_id)
    if target is None:
        raise ApiError(404, "not_found", "User not found")
    if target.id == auth.user.id:
        raise ApiError(409, "self_role_change", "An administrator cannot change their own role")
    previous = target.role
    target.role = payload.role.value
    await session.flush()
    await record_audit(
        session,
        action="admin.user_role_changed",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="user",
        resource_id=target.id,
        details={"from": previous, "to": payload.role.value},
    )
    return target


class UserStatusUpdate(BaseModel):
    is_active: bool


@router.patch("/users/{user_id}/status", response_model=UserAdminOut)
async def set_user_status(
    user_id: uuid.UUID,
    payload: UserStatusUpdate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_USER_MANAGE))],
    session: DB,
) -> User:
    target = await session.get(User, user_id)
    if target is None:
        raise ApiError(404, "not_found", "User not found")
    if target.id == auth.user.id:
        raise ApiError(409, "self_status_change", "An administrator cannot suspend their own account")
    if Role(auth.user.role) is not Role.SUPER_ADMIN and Role(target.role) not in (Role.CUSTOMER, Role.SELLER):
        raise ApiError(403, "forbidden", "Only a super admin can change a privileged account's status")
    previous = target.is_active
    target.is_active = payload.is_active
    if not payload.is_active:
        await identity_service.revoke_all_sessions(session, target.id)
    await session.flush()
    await record_audit(
        session,
        action="admin.user_status_changed",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="user",
        resource_id=target.id,
        details={"from": previous, "to": payload.is_active},
    )
    return target


@router.get("/stores", response_model=list[StoreAdminOut])
async def list_stores(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_STORE_READ))],
    session: DB,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Store]:
    result = await session.execute(select(Store).order_by(Store.created_at.desc()).limit(limit))
    return list(result.scalars().all())


class CategoryCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name_ar: str = Field(min_length=1, max_length=120)
    name_en: str = Field(min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None
    sort_order: int = Field(default=0, ge=0, le=10_000)


class CategoryAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name_ar: str
    name_en: str
    parent_id: uuid.UUID | None
    is_active: bool
    sort_order: int


class OrderAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    customer_id: uuid.UUID
    currency: str
    subtotal_cents: int
    shipping_cents: int
    total_cents: int
    status: str
    placed_at: datetime


class CommissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID | None
    order_id: uuid.UUID | None
    suborder_id: uuid.UUID | None
    entry_type: str
    amount_cents: int
    currency: str
    description: str
    created_at: datetime


@router.post("/categories", status_code=201, response_model=CategoryAdminOut)
async def create_category(
    payload: CategoryCreate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_CATEGORY_MANAGE))],
    session: DB,
) -> Category:
    exists = await session.execute(select(Category.id).where(Category.slug == payload.slug))
    if exists.scalar_one_or_none() is not None:
        raise ApiError(409, "slug_taken", "A category with this address already exists")
    if payload.parent_id is not None and await session.get(Category, payload.parent_id) is None:
        raise ApiError(422, "unknown_parent", "Parent category does not exist")
    category = Category(
        slug=payload.slug,
        name_ar=payload.name_ar,
        name_en=payload.name_en,
        parent_id=payload.parent_id,
        sort_order=payload.sort_order,
    )
    session.add(category)
    await session.flush()
    await record_audit(
        session,
        action="category.created",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="category",
        resource_id=category.id,
    )
    return category


@router.get("/categories", response_model=list[CategoryAdminOut])
async def list_all_categories(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_CATEGORY_MANAGE))],
    session: DB,
) -> list[Category]:
    result = await session.execute(select(Category).order_by(Category.sort_order, Category.slug))
    return list(result.scalars().all())


@router.get("/orders", response_model=list[OrderAdminOut])
async def list_all_orders(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_ORDER_READ))],
    session: DB,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Order]:
    result = await session.execute(select(Order).order_by(Order.created_at.desc()).limit(limit))
    return list(result.scalars().all())


@router.get("/commissions", response_model=list[CommissionOut])
async def list_commissions(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_COMMISSION_READ))],
    session: DB,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[LedgerEntry]:
    result = await session.execute(
        select(LedgerEntry)
        .where(LedgerEntry.entry_type.in_(["commission", "commission_reversal"]))
        .order_by(LedgerEntry.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


class RefundAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    order_id: uuid.UUID
    store_id: uuid.UUID
    customer_id: uuid.UUID
    reason: str
    quantity: int = 1
    refund_amount_cents: int = 0
    currency: str = "EGP"
    status: str
    created_at: datetime
    decided_at: datetime | None


class RefundExecuteIn(BaseModel):
    amount_cents: int = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=128)
    reason: str = Field(default="", max_length=500)


class RefundExecuteOut(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    payment_id: uuid.UUID
    amount_cents: int
    currency: str
    status: str
    provider: str
    provider_ref: str | None
    created_at: datetime


@router.get("/refunds", response_model=list[RefundAdminOut])
async def list_refunds(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_ORDER_READ))],
    session: DB,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[RefundAdminOut]:
    result = await session.execute(
        select(ReturnRequest, Order.currency)
        .join(Order, Order.id == ReturnRequest.order_id)
        .order_by(ReturnRequest.created_at.desc())
        .limit(limit)
    )
    return [
        RefundAdminOut(
            id=row.id,
            order_id=row.order_id,
            store_id=row.store_id,
            customer_id=row.customer_id,
            reason=row.reason,
            quantity=row.quantity,
            refund_amount_cents=row.refund_amount_cents,
            currency=currency,
            status=row.status,
            created_at=row.created_at,
            decided_at=row.decided_at,
        )
        for row, currency in result.all()
    ]


@router.post("/orders/{order_id}/refund", response_model=RefundExecuteOut)
async def execute_order_refund(
    order_id: uuid.UUID,
    payload: RefundExecuteIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_REFUND_EXECUTE))],
    session: DB,
) -> Refund:
    """Finance-only manual refund (full or partial) through the provider."""
    refund = await orders_service.refund_order_amount(
        session,
        order_id=order_id,
        amount_cents=payload.amount_cents,
        idempotency_key=payload.idempotency_key,
        actor_id=auth.user.id,
    )
    await record_audit(
        session,
        action="refund.executed",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="refund",
        resource_id=refund.id,
        details={
            "order_id": str(order_id),
            "amount_cents": refund.amount_cents,
            "idempotency_key": payload.idempotency_key,
            "reason": payload.reason,
        },
    )
    return refund


class ReportSeriesPoint(BaseModel):
    date: date
    gross_cents: int
    commission_cents: int
    orders: int


class AdminReportOut(BaseModel):
    days: int
    currency: str
    orders_count: int
    gross_sales_cents: int
    commission_cents: int
    refunds_cents: int
    platform_revenue_cents: int
    users_count: int
    stores_count: int
    products_count: int
    series: list[ReportSeriesPoint]


@router.get("/reports", response_model=AdminReportOut)
async def platform_report(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_ANALYTICS_READ))],
    session: DB,
    days: int = Query(default=30, ge=1, le=180),
) -> AdminReportOut:
    now = utcnow()
    start = now - timedelta(days=days)
    end_date = ensure_utc(now).date()
    start_date = end_date - timedelta(days=days - 1)

    entries = [
        entry
        for entry in (await session.execute(select(LedgerEntry))).scalars().all()
        if ensure_utc(entry.created_at) >= start
    ]
    orders = [
        order
        for order in (await session.execute(select(Order))).scalars().all()
        if order.status != "pending_payment" and ensure_utc(order.created_at) >= start
    ]

    gross_by_day: dict[date, int] = {}
    commission_by_day: dict[date, int] = {}
    totals = {"sale": 0, "commission": 0, "refund": 0, "commission_reversal": 0}
    currency = "EGP"
    for entry in entries:
        totals[entry.entry_type] = totals.get(entry.entry_type, 0) + entry.amount_cents
        currency = entry.currency or currency
        day = ensure_utc(entry.created_at).date()
        if entry.entry_type == "sale":
            gross_by_day[day] = gross_by_day.get(day, 0) + entry.amount_cents
        elif entry.entry_type == "commission":
            commission_by_day[day] = commission_by_day.get(day, 0) - entry.amount_cents

    orders_by_day: dict[date, int] = {}
    for order in orders:
        day = ensure_utc(order.created_at).date()
        orders_by_day[day] = orders_by_day.get(day, 0) + 1

    series: list[ReportSeriesPoint] = []
    cursor = start_date
    while cursor <= end_date:
        series.append(
            ReportSeriesPoint(
                date=cursor,
                gross_cents=gross_by_day.get(cursor, 0),
                commission_cents=commission_by_day.get(cursor, 0),
                orders=orders_by_day.get(cursor, 0),
            )
        )
        cursor += timedelta(days=1)

    users_count = (await session.execute(select(func.count(User.id)))).scalar_one()
    stores_count = (await session.execute(select(func.count(Store.id)))).scalar_one()
    products_count = (
        await session.execute(select(func.count(Product.id)).where(Product.status == "published"))
    ).scalar_one()

    commission_cents = -totals.get("commission", 0)
    platform_revenue = commission_cents - totals.get("commission_reversal", 0)
    return AdminReportOut(
        days=days,
        currency=currency,
        orders_count=len(orders),
        gross_sales_cents=totals.get("sale", 0),
        commission_cents=commission_cents,
        refunds_cents=-totals.get("refund", 0),
        platform_revenue_cents=platform_revenue,
        users_count=int(users_count),
        stores_count=int(stores_count),
        products_count=int(products_count),
        series=series,
    )


class SecuritySummaryOut(BaseModel):
    active_sessions: int
    failed_logins_24h: int
    privileged_accounts: int
    privileged_mfa_enabled: int
    recent_events: list[AuditOut]


SECURITY_ACTIONS = (
    "auth.login_failed",
    "auth.login_blocked",
    "auth.password_changed",
    "auth.mfa_enabled",
    "auth.session_revoked",
    "admin.user_role_changed",
)


@router.get("/security", response_model=SecuritySummaryOut)
async def security_summary(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_AUDIT_READ))],
    session: DB,
) -> SecuritySummaryOut:
    now = utcnow()
    sessions = (await session.execute(select(UserSession))).scalars().all()
    active_sessions = sum(1 for row in sessions if row.revoked_at is None and ensure_utc(row.expires_at) > now)

    events = (await session.execute(select(AuditEvent).order_by(AuditEvent.occurred_at.desc()))).scalars().all()
    since = now - timedelta(hours=24)
    failed_logins = sum(
        1 for event in events if event.action == "auth.login_failed" and ensure_utc(event.occurred_at) >= since
    )

    privileged_roles = (Role.ADMIN.value, Role.SUPER_ADMIN.value, Role.SUPPORT.value)
    all_users = (await session.execute(select(User))).scalars().all()
    privileged = [user for user in all_users if user.role in privileged_roles]
    recent = [event for event in events if event.action in SECURITY_ACTIONS][:25]

    return SecuritySummaryOut(
        active_sessions=active_sessions,
        failed_logins_24h=failed_logins,
        privileged_accounts=len(privileged),
        privileged_mfa_enabled=sum(1 for user in privileged if user.mfa_enabled),
        recent_events=[AuditOut.model_validate(event) for event in recent],
    )


class ProductAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    slug: str
    name_ar: str
    name_en: str
    price_cents: int
    currency: str
    stock_quantity: int
    status: str
    created_at: datetime


class ProductStatusUpdate(BaseModel):
    status: str = Field(pattern="^(draft|published|archived)$")


@router.get("/products", response_model=list[ProductAdminOut])
async def list_all_products(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_PRODUCT_MODERATE))],
    session: DB,
    status: str | None = Query(default=None, pattern="^(draft|published|archived)$"),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[Product]:
    statement = select(Product).order_by(Product.created_at.desc()).limit(limit)
    if status is not None:
        statement = statement.where(Product.status == status)
    result = await session.execute(statement)
    return list(result.scalars().all())


@router.patch("/products/{product_id}/status", response_model=ProductAdminOut)
async def moderate_product(
    product_id: uuid.UUID,
    payload: ProductStatusUpdate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_PRODUCT_MODERATE))],
    session: DB,
) -> Product:
    product = await session.get(Product, product_id)
    if product is None:
        raise ApiError(404, "not_found", "Product not found")
    previous = product.status
    product.status = payload.status
    await session.flush()
    await ai_service.upsert_product_embedding(session, product)
    await record_audit(
        session,
        action="admin.product_status_changed",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="product",
        resource_id=product.id,
        store_id=product.store_id,
        details={"from": previous, "to": payload.status},
    )
    return product


class SettingsOut(BaseModel):
    commission_rate_bps: int
    updated_at: datetime | None = None


class SettingsUpdate(BaseModel):
    commission_rate_bps: int = Field(ge=0, le=5000)


@router.get("/settings", response_model=SettingsOut)
async def read_settings(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_COMMISSION_READ))],
    session: DB,
) -> SettingsOut:
    row = await session.get(PlatformSetting, 1)
    if row is not None:
        return SettingsOut(commission_rate_bps=row.commission_rate_bps, updated_at=row.updated_at)
    return SettingsOut(commission_rate_bps=get_settings().commission_rate_bps)


@router.patch("/settings", response_model=SettingsOut)
async def update_settings(
    payload: SettingsUpdate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_SETTINGS_MANAGE))],
    session: DB,
) -> SettingsOut:
    row = await session.get(PlatformSetting, 1)
    previous = row.commission_rate_bps if row is not None else get_settings().commission_rate_bps
    if row is None:
        row = PlatformSetting(id=1, commission_rate_bps=payload.commission_rate_bps)
        session.add(row)
    else:
        row.commission_rate_bps = payload.commission_rate_bps
    row.updated_by = auth.user.id
    await session.flush()
    await record_audit(
        session,
        action="admin.settings_updated",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="platform_settings",
        resource_id="1",
        details={"commission_rate_bps": {"from": previous, "to": payload.commission_rate_bps}},
    )
    return SettingsOut(commission_rate_bps=row.commission_rate_bps, updated_at=row.updated_at)


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_AUDIT_READ))],
    session: DB,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[AuditEvent]:
    result = await session.execute(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit))
    return list(result.scalars().all())
