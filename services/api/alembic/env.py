"""Alembic environment.

Migrations run with the dedicated migration role when
``SMA_MIGRATION_DATABASE_URL`` is set, otherwise with the regular
``SMA_DATABASE_URL``. The URL is never written in alembic.ini.
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.core.config import get_settings
from app.core.db import Base
from app.modules.addresses import models as _addresses_models  # noqa: F401
from app.modules.admin import models as _admin_models  # noqa: F401
from app.modules.agents import models as _agents_models  # noqa: F401
from app.modules.ai import models as _ai_models  # noqa: F401
from app.modules.audit import models as _audit_models  # noqa: F401 - import registers tables
from app.modules.cart import models as _cart_models  # noqa: F401
from app.modules.catalog import models as _catalog_models  # noqa: F401
from app.modules.identity import models as _identity_models  # noqa: F401
from app.modules.inventory import models as _inventory_models  # noqa: F401
from app.modules.ledger import models as _ledger_models  # noqa: F401
from app.modules.media import models as _media_models  # noqa: F401
from app.modules.notifications import models as _notifications_models  # noqa: F401
from app.modules.orders import models as _orders_models  # noqa: F401
from app.modules.promotions import models as _promotions_models  # noqa: F401
from app.modules.questions import models as _questions_models  # noqa: F401
from app.modules.reviews import models as _reviews_models  # noqa: F401
from app.modules.stores import models as _stores_models  # noqa: F401
from app.modules.tickets import models as _tickets_models  # noqa: F401
from app.modules.wishlist import models as _wishlist_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    settings = get_settings()
    return settings.migration_database_url or settings.database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = _database_url()
    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
