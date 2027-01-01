"""Request and response models for the order API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ShippingIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=5, max_length=32)
    address: str = Field(min_length=5, max_length=300)
    city: str = Field(min_length=2, max_length=80)
    country: str = Field(default="EG", pattern=r"^[A-Z]{2}$")
    notes: str = Field(default="", max_length=500)


class CheckoutIn(BaseModel):
    shipping: ShippingIn
    coupon_code: str | None = Field(default=None, max_length=40)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID | None
    variant_id: uuid.UUID | None
    name_ar: str
    name_en: str
    unit_price_cents: int
    quantity: int
    line_total_cents: int


class SuborderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    subtotal_cents: int
    shipping_cents: int
    discount_cents: int = 0
    commission_rate_bps: int
    commission_cents: int
    seller_net_cents: int
    total_cents: int
    status: str
    tracking_code: str | None
    shipped_at: datetime | None
    delivered_at: datetime | None
    items: list[OrderItemOut] = Field(default_factory=list)


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    customer_id: uuid.UUID
    currency: str
    subtotal_cents: int
    shipping_cents: int
    discount_cents: int = 0
    total_cents: int
    coupon_code: str | None = None
    status: str
    payment_expires_at: datetime | None = None
    ship_name: str
    ship_phone: str
    ship_address: str
    ship_city: str
    ship_country: str
    placed_at: datetime
    paid_at: datetime | None
    suborders: list[SuborderOut] = Field(default_factory=list)


class ReturnIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)
    quantity: int | None = Field(default=None, ge=1)


class ReturnDecisionIn(BaseModel):
    decision: Literal["approve", "reject"]


class ReturnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    order_item_id: uuid.UUID
    order_id: uuid.UUID
    store_id: uuid.UUID
    reason: str
    quantity: int = 1
    refund_amount_cents: int = 0
    status: str
    created_at: datetime
    decided_at: datetime | None = None


class ShipIn(BaseModel):
    tracking_code: str = Field(default="", max_length=80)


class LedgerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID | None
    order_id: uuid.UUID | None
    suborder_id: uuid.UUID | None
    entry_type: str
    amount_cents: int
    currency: str
    description: str
    created_at: datetime
