"""Scoped agent memory: keyed by agent + scope (store or user), never shared across tenants."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import ensure_utc, utcnow
from app.modules.agents.models import AgentMemory


def scope_for(store_id: uuid.UUID | None, user_id: uuid.UUID | None) -> tuple[str, str] | None:
    """Memory scope: a seller's memory belongs to the store, a customer's to the user."""
    if store_id is not None:
        return "store", str(store_id)
    if user_id is not None:
        return "user", str(user_id)
    return None


async def recall(
    session: AsyncSession, *, agent: str, scope_kind: str, scope_id: str, key: str
) -> dict[str, Any] | None:
    row = (
        await session.execute(
            select(AgentMemory).where(
                AgentMemory.agent == agent,
                AgentMemory.scope_kind == scope_kind,
                AgentMemory.scope_id == scope_id,
                AgentMemory.key == key,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    if row.expires_at is not None and ensure_utc(row.expires_at) <= utcnow():
        return None
    return dict(row.value)


async def remember(
    session: AsyncSession,
    *,
    agent: str,
    scope_kind: str,
    scope_id: str,
    key: str,
    value: dict[str, Any],
    ttl_days: int = 30,
) -> None:
    row = (
        await session.execute(
            select(AgentMemory).where(
                AgentMemory.agent == agent,
                AgentMemory.scope_kind == scope_kind,
                AgentMemory.scope_id == scope_id,
                AgentMemory.key == key,
            )
        )
    ).scalar_one_or_none()
    expires = utcnow() + timedelta(days=ttl_days)
    if row is None:
        session.add(
            AgentMemory(
                agent=agent,
                scope_kind=scope_kind,
                scope_id=scope_id,
                key=key[:80],
                value=value,
                expires_at=expires,
            )
        )
    else:
        row.value = value
        row.expires_at = expires
    await session.flush()
