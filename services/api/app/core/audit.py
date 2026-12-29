"""Append-only audit trail helpers."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.modules.audit.models import AuditEvent


def _client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    forwarded = request.headers.get("x-real-ip")
    if forwarded:
        return forwarded[:64]
    return request.client.host if request.client else None


async def record_audit(
    session: AsyncSession,
    *,
    action: str,
    actor_id: uuid.UUID | str | None = None,
    actor_role: str | None = None,
    resource_type: str | None = None,
    resource_id: uuid.UUID | str | None = None,
    store_id: uuid.UUID | str | None = None,
    request: Request | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    """Add one audit event to the current unit of work (caller commits)."""
    event = AuditEvent(
        action=action[:80],
        actor_id=str(actor_id) if actor_id is not None else None,
        actor_role=actor_role[:32] if actor_role else None,
        resource_type=resource_type[:64] if resource_type else None,
        resource_id=str(resource_id) if resource_id is not None else None,
        store_id=str(store_id) if store_id is not None else None,
        ip_address=_client_ip(request),
        request_id=getattr(request.state, "request_id", None) if request is not None else None,
        details=details or {},
    )
    session.add(event)
    return event
