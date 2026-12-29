"""Request and response models for the support ticket API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TicketCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=5, max_length=5000)
    order_id: uuid.UUID | None = None


class TicketMessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    is_internal: bool = False


class TicketUpdate(BaseModel):
    status: Literal["open", "pending", "escalated", "closed"] | None = None
    priority: Literal["low", "normal", "high"] | None = None
    assign_to_me: bool = False


class TicketMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    author_id: uuid.UUID
    author_role: str
    body: str
    is_internal: bool
    created_at: datetime


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    customer_id: uuid.UUID
    order_id: uuid.UUID | None
    subject: str
    status: str
    priority: str
    assigned_to: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class TicketDetailOut(TicketOut):
    messages: list[TicketMessageOut] = Field(default_factory=list)
