"""Authentication and authorization dependencies.

Every protected endpoint resolves the caller here: cookie -> server session
row -> active user -> role, then pushes tenant context to PostgreSQL and
checks the requested capability. Nothing is trusted from the client except
the opaque session cookie and the CSRF header that must match it.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.tenant import apply_tenant_context, store_for_owner
from app.core.timeutil import ensure_utc, utcnow
from app.core.tokens import token_hash
from app.modules.identity.models import User, UserSession
from app.modules.identity.rbac import MFA_REQUIRED_ROLES, Capability, Role, has_capability

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(slots=True)
class AuthContext:
    """The authenticated caller of the current request."""

    user: User
    session: UserSession
    store_id: uuid.UUID | None


async def _load_session(session: AsyncSession, raw_token: str) -> tuple[UserSession, User] | None:
    result = await session.execute(select(UserSession).where(UserSession.token_hash == token_hash(raw_token)))
    user_session = result.scalar_one_or_none()
    if user_session is None or user_session.revoked_at is not None:
        return None

    now = utcnow()
    if ensure_utc(user_session.expires_at) <= now:
        return None
    idle_deadline = now - timedelta(minutes=get_settings().session_idle_timeout_minutes)
    if ensure_utc(user_session.last_seen_at) <= idle_deadline:
        return None

    user = await session.get(User, user_session.user_id)
    if user is None or not user.is_active:
        return None

    # Slide the idle window at most once a minute to avoid a write per request.
    if (now - ensure_utc(user_session.last_seen_at)).total_seconds() > 60:
        user_session.last_seen_at = now
    return user_session, user


async def get_auth(request: Request, session: Annotated[AsyncSession, Depends(get_db)]) -> AuthContext:
    """Resolve the caller from the session cookie; refuse anything else."""
    settings = get_settings()
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise ApiError(401, "unauthenticated", "Authentication required")

    loaded = await _load_session(session, raw_token)
    if loaded is None:
        raise ApiError(401, "unauthenticated", "Authentication required")
    user_session, user = loaded

    if request.method in UNSAFE_METHODS:
        header = request.headers.get(settings.csrf_header_name, "")
        if not header or not secrets.compare_digest(header, user_session.csrf_token):
            raise ApiError(403, "csrf_invalid", "CSRF token missing or invalid")

    await apply_tenant_context(session, user_id=user.id, role=user.role)
    store_id: uuid.UUID | None = None
    if Role(user.role) is Role.SELLER:
        store = await store_for_owner(session, user.id)
        store_id = store.id if store is not None else None
        await apply_tenant_context(session, user_id=user.id, role=user.role, store_id=store_id)

    return AuthContext(user=user, session=user_session, store_id=store_id)


AuthDep = Annotated[AuthContext, Depends(get_auth)]


async def get_auth_optional(request: Request, session: Annotated[AsyncSession, Depends(get_db)]) -> AuthContext | None:
    """Resolve the caller when a session cookie is present, otherwise None."""
    if not request.cookies.get(get_settings().session_cookie_name):
        return None
    try:
        return await get_auth(request, session)
    except ApiError:
        return None


def require_capability(capability: Capability) -> Callable[..., Awaitable[AuthContext]]:
    """Dependency factory: caller must hold ``capability`` (deny by default)."""

    async def dependency(auth: AuthDep) -> AuthContext:
        role = Role(auth.user.role)
        if not has_capability(role, capability):
            raise ApiError(403, "forbidden", "You do not have permission for this action")
        if role in MFA_REQUIRED_ROLES and not auth.user.mfa_enabled:
            raise ApiError(403, "mfa_required", "Enable two-factor authentication to use this capability")
        return auth

    return dependency
