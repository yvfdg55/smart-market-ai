"""Administration endpoints.

Every endpoint names the capability it needs; role assignment is reserved
to SUPER_ADMIN, and no administrator can change their own role.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.audit.models import AuditEvent
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.models import User
from app.modules.identity.rbac import Capability, Role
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


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_AUDIT_READ))],
    session: DB,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[AuditEvent]:
    result = await session.execute(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit))
    return list(result.scalars().all())
