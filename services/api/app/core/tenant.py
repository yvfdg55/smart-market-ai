"""Tenant context.

The store (tenant) is derived from the authenticated session in the server,
never from a client-supplied id. On PostgreSQL the same values are pushed
into session-local settings so Row-Level Security policies can enforce the
same boundary inside the database.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.stores.models import Store


def is_postgres(session: AsyncSession) -> bool:
    bind = session.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


async def apply_tenant_context(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    role: str,
    store_id: uuid.UUID | None = None,
) -> None:
    """Expose the authenticated identity to PostgreSQL RLS for this transaction."""
    if not is_postgres(session):
        return
    await session.execute(
        text(
            "SELECT set_config('app.current_user_id', :user_id, true), "
            "set_config('app.current_role', :role, true), "
            "set_config('app.current_store_id', :store_id, true)"
        ),
        {
            "user_id": str(user_id),
            "role": role,
            "store_id": str(store_id) if store_id else "",
        },
    )


async def store_for_owner(session: AsyncSession, owner_id: uuid.UUID) -> Store | None:
    """The store owned by this seller, or None.

    On PostgreSQL, RLS on ``stores`` limits the visible rows to what the
    current identity may see, so this query cannot return another seller's
    store even if the filter were removed here.
    """
    result = await session.execute(select(Store).where(Store.owner_id == owner_id))
    return result.scalar_one_or_none()
