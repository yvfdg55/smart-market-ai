"""Helpers that write in-app notifications inside the caller's transaction."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import Notification


async def notify(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    type: str,  # noqa: A002 - matches the column name
    title_ar: str,
    title_en: str,
    body_ar: str = "",
    body_en: str = "",
) -> Notification:
    notification = Notification(
        user_id=user_id,
        type=type,
        title_ar=title_ar[:200],
        title_en=title_en[:200],
        body_ar=body_ar,
        body_en=body_en,
    )
    session.add(notification)
    return notification
