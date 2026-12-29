"""Request and response models for the catalog API."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
MAX_PRICE_CENTS = 10_000_000_00


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name_ar: str
    name_en: str
    parent_id: uuid.UUID | None
    is_active: bool
    sort_order: int


class VariantIn(BaseModel):
    name_ar: str = Field(min_length=1, max_length=120)
    name_en: str = Field(min_length=1, max_length=120)
    sku: str | None = Field(default=None, max_length=64)
    price_cents: int | None = Field(default=None, ge=0, le=MAX_PRICE_CENTS)
    stock_quantity: int = Field(default=0, ge=0)
    is_active: bool = True


class VariantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name_ar: str
    name_en: str
    sku: str | None
    price_cents: int | None
    stock_quantity: int
    is_active: bool


class ProductCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=160, pattern=SLUG_PATTERN)
    name_ar: str = Field(min_length=1, max_length=200)
    name_en: str = Field(min_length=1, max_length=200)
    description_ar: str = Field(default="", max_length=5000)
    description_en: str = Field(default="", max_length=5000)
    price_cents: int = Field(ge=0, le=MAX_PRICE_CENTS)
    currency: str = Field(default="EGP", pattern=r"^[A-Z]{3}$")
    stock_quantity: int = Field(default=0, ge=0)
    category_id: uuid.UUID | None = None
    status: Literal["draft", "published", "archived"] = "draft"
    variants: list[VariantIn] = Field(default_factory=list, max_length=50)
    image_media_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class ProductUpdate(BaseModel):
    slug: str | None = Field(default=None, min_length=2, max_length=160, pattern=SLUG_PATTERN)
    name_ar: str | None = Field(default=None, min_length=1, max_length=200)
    name_en: str | None = Field(default=None, min_length=1, max_length=200)
    description_ar: str | None = Field(default=None, max_length=5000)
    description_en: str | None = Field(default=None, max_length=5000)
    price_cents: int | None = Field(default=None, ge=0, le=MAX_PRICE_CENTS)
    stock_quantity: int | None = Field(default=None, ge=0)
    category_id: uuid.UUID | None = None
    status: Literal["draft", "published", "archived"] | None = None
    variants: list[VariantIn] | None = Field(default=None, max_length=50)


class ProductImageIn(BaseModel):
    media_id: uuid.UUID
    position: int = Field(default=0, ge=0, le=100)


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    category_id: uuid.UUID | None
    slug: str
    name_ar: str
    name_en: str
    description_ar: str
    description_en: str
    price_cents: int
    currency: str
    stock_quantity: int
    status: str
    variants: list[VariantOut]
    image_ids: list[uuid.UUID]


class ProductPage(BaseModel):
    items: list[ProductOut]
    page: int
    limit: int
    total: int
