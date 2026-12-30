#!/usr/bin/env python3
"""Idempotent reference seed: currencies, root categories and platform settings.

Run after `alembic upgrade head`:
    python3 scripts/seed_reference.py
Reads SMA_DATABASE_URL (same as the API). Safe to run repeatedly.
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services" / "api"))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import dispose_engine, get_sessionmaker  # noqa: E402
from app.modules.admin.models import PlatformSetting  # noqa: E402
from app.modules.catalog.models import Category, Currency  # noqa: E402
import app.main  # noqa: E402,F401 - registers every model so foreign keys resolve

CURRENCIES = [
    {"code": "EGP", "name_ar": "جنيه مصري", "name_en": "Egyptian Pound", "symbol": "ج.م", "minor_units": 2},
    {"code": "USD", "name_ar": "دولار أمريكي", "name_en": "US Dollar", "symbol": "$", "minor_units": 2},
    {"code": "SAR", "name_ar": "ريال سعودي", "name_en": "Saudi Riyal", "symbol": "ر.س", "minor_units": 2},
    {"code": "AED", "name_ar": "درهم إماراتي", "name_en": "UAE Dirham", "symbol": "د.إ", "minor_units": 2},
]

CATEGORIES = [
    ("electronics", "إلكترونيات", "Electronics", 10),
    ("fashion", "أزياء", "Fashion", 20),
    ("home", "المنزل والمطبخ", "Home & Kitchen", 30),
    ("beauty", "العناية الشخصية", "Beauty", 40),
    ("books", "كتب وقرطاسية", "Books & Stationery", 50),
    ("sports", "رياضة", "Sports", 60),
    ("kids", "أطفال وألعاب", "Kids & Toys", 70),
    ("groceries", "بقالة", "Groceries", 80),
]


async def seed() -> dict[str, object]:
    added_currencies: list[str] = []
    added_categories: list[str] = []
    settings = get_settings()
    async with get_sessionmaker()() as session:
        for entry in CURRENCIES:
            if await session.get(Currency, entry["code"]) is None:
                session.add(Currency(**entry, is_active=True))
                added_currencies.append(entry["code"])
        for slug, name_ar, name_en, sort_order in CATEGORIES:
            exists = (
                await session.execute(select(Category.id).where(Category.slug == slug))
            ).scalar_one_or_none()
            if exists is None:
                session.add(
                    Category(
                        id=uuid.uuid4(),
                        slug=slug,
                        name_ar=name_ar,
                        name_en=name_en,
                        sort_order=sort_order,
                        is_active=True,
                    )
                )
                added_categories.append(slug)
        if await session.get(PlatformSetting, 1) is None:
            session.add(PlatformSetting(id=1, commission_rate_bps=settings.commission_rate_bps))
        await session.commit()
    await dispose_engine()
    return {"added_currencies": added_currencies, "added_categories": added_categories}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(seed()), ensure_ascii=False))
