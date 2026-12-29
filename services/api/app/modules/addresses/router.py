"""Saved shipping addresses for customers."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.addresses.models import Address
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability

router = APIRouter(prefix="/addresses", tags=["addresses"])
DB = Annotated[AsyncSession, Depends(get_db)]


class AddressIn(BaseModel):
    label: str = Field(default="home", max_length=40)
    name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=5, max_length=32)
    line1: str = Field(min_length=5, max_length=300)
    city: str = Field(min_length=2, max_length=80)
    country: str = Field(default="EG", pattern=r"^[A-Z]{2}$")
    is_default: bool = False


class AddressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    name: str
    phone: str
    line1: str
    city: str
    country: str
    is_default: bool
    created_at: datetime


async def _own_address(session: AsyncSession, address_id: uuid.UUID, customer_id: uuid.UUID) -> Address:
    address = await session.get(Address, address_id)
    if address is None or address.customer_id != customer_id:
        raise ApiError(404, "not_found", "Address not found")
    return address


@router.get("", response_model=list[AddressOut])
async def list_addresses(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADDRESS_MANAGE))],
    session: DB,
) -> list[Address]:
    result = await session.execute(
        select(Address)
        .where(Address.customer_id == auth.user.id)
        .order_by(Address.is_default.desc(), Address.created_at.desc())
    )
    return list(result.scalars().all())


@router.post("", status_code=201, response_model=AddressOut)
async def create_address(
    payload: AddressIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADDRESS_MANAGE))],
    session: DB,
) -> Address:
    count = (
        await session.execute(
            select(func.count()).select_from(Address).where(Address.customer_id == auth.user.id)
        )
    ).scalar_one()
    is_default = payload.is_default or count == 0
    if is_default:
        await session.execute(
            update(Address).where(Address.customer_id == auth.user.id).values(is_default=False)
        )
    address = Address(
        customer_id=auth.user.id,
        label=payload.label,
        name=" ".join(payload.name.split()),
        phone=payload.phone,
        line1=payload.line1,
        city=payload.city,
        country=payload.country,
        is_default=is_default,
    )
    session.add(address)
    await session.flush()
    return address


@router.delete("/{address_id}")
async def delete_address(
    address_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ADDRESS_MANAGE))],
    session: DB,
) -> dict[str, str]:
    address = await _own_address(session, address_id, auth.user.id)
    await session.delete(address)
    await session.flush()
    return {"status": "ok"}
