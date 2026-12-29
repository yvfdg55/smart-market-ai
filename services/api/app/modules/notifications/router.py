"""Notifications API: each user reads only their own notifications."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.identity.deps import AuthDep
from app.modules.notifications.models import Notification

router = APIRouter(prefix="/notifications", tags=["notifications"])
DB = Annotated[AsyncSession, Depends(get_db)]


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    title_ar: str
    title_en: str
    body_ar: str
    body_en: str
    is_read: bool
    created_at: datetime


@router.get("", response_model=list[NotificationOut])
async def list_notifications(auth: AuthDep, session: DB, limit: int = Query(default=50, ge=1, le=200)):
    result = await session.execute(
        select(Notification)
        .where(Notification.user_id == auth.user.id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(notification_id: uuid.UUID, auth: AuthDep, session: DB) -> Notification:
    notification = await session.get(Notification, notification_id)
    if notification is None or notification.user_id != auth.user.id:
        raise ApiError(404, "not_found", "Notification not found")
    notification.is_read = True
    await session.flush()
    return notification
