"""Administration endpoints.

Every endpoint names the capability it needs; role assignment is reserved
to SUPER_ADMIN, and no administrator can change their own role.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.audit.models import AuditEvent
from app.modules.catalog.models import Category
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.models import User
from app.modules.identity.rbac import Capability, Role
from app.modules.orders.models import LedgerEntry, Order, ReturnRequest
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
    status: str
    created_at: datetime
    decided_at: datetime | None


@router.get("/refunds", response_model=list[RefundAdminOut])
async def list_refunds(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_ORDER_READ))],
    session: DB,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[ReturnRequest]:
    result = await session.execute(
        select(ReturnRequest).order_by(ReturnRequest.created_at.desc()).limit(limit)
    )
    return list(result.scalars().all())


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_AUDIT_READ))],
    session: DB,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[AuditEvent]:
    result = await session.execute(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit))
    return list(result.scalars().all())
