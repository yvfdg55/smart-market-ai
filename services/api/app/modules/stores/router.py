"""Seller store endpoints — the seller's tenant, scoped to its owner.

The store is always resolved from the authenticated session; the client
never sends an owner id. Ownership is enforced twice: by the query filter
and, on PostgreSQL, by Row-Level Security on ``stores``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.tenant import store_for_owner
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.stores.models import Store

router = APIRouter(prefix="/seller/store", tags=["seller-store"])
DB = Annotated[AsyncSession, Depends(get_db)]

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class StoreCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=140, pattern=SLUG_PATTERN)
    description: str = Field(default="", max_length=2000)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        return " ".join(value.split())


class StoreUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    slug: str
    description: str
    status: str
    created_at: datetime


@router.post("", status_code=201, response_model=StoreOut)
async def create_store(
    payload: StoreCreate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_STORE_WRITE))],
    session: DB,
) -> Store:
    existing = await store_for_owner(session, auth.user.id)
    if existing is not None:
        raise ApiError(409, "store_exists", "This seller already has a store")
    slug_taken = await session.execute(select(Store.id).where(Store.slug == payload.slug))
    if slug_taken.scalar_one_or_none() is not None:
        raise ApiError(409, "slug_taken", "This store address is already in use")

    store = Store(
        owner_id=auth.user.id,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
    )
    session.add(store)
    await session.flush()
    await record_audit(
        session,
        action="store.created",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="store",
        resource_id=store.id,
        store_id=store.id,
    )
    return store


@router.get("", response_model=StoreOut)
async def read_store(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_STORE_READ))],
    session: DB,
) -> Store:
    store = await store_for_owner(session, auth.user.id)
    if store is None:
        raise ApiError(404, "not_found", "Store not found")
    return store


@router.patch("", response_model=StoreOut)
async def update_store(
    payload: StoreUpdate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_STORE_WRITE))],
    session: DB,
) -> Store:
    store = await store_for_owner(session, auth.user.id)
    if store is None:
        raise ApiError(404, "not_found", "Store not found")
    if payload.name is not None:
        store.name = " ".join(payload.name.split())
    if payload.description is not None:
        store.description = payload.description
    await session.flush()
    await record_audit(
        session,
        action="store.updated",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="store",
        resource_id=store.id,
        store_id=store.id,
    )
    return store
