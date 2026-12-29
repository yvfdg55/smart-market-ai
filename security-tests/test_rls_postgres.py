"""PostgreSQL Row-Level Security: the database itself refuses cross-tenant rows.

Opt-in: runs only when the two environment variables point at a migrated
PostgreSQL database (see docs/SECURITY.md §4 and README):

    SMA_TEST_POSTGRES_URL=postgresql+asyncpg://smart_market_app:...@127.0.0.1:5432/smart_market_test
    SMA_TEST_POSTGRES_MIGRATOR_URL=postgresql+asyncpg://smart_market_migrator:...@127.0.0.1:5432/smart_market_test
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

APP_URL = os.environ.get("SMA_TEST_POSTGRES_URL")
MIGRATOR_URL = os.environ.get("SMA_TEST_POSTGRES_MIGRATOR_URL")

pytestmark = pytest.mark.skipif(
    not (APP_URL and MIGRATOR_URL),
    reason="set SMA_TEST_POSTGRES_URL and SMA_TEST_POSTGRES_MIGRATOR_URL to run RLS tests",
)


async def _seed(migrator, ids) -> None:
    async with migrator.begin() as conn:
        for user_id, email, role in ids["users"]:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name, role) "
                    "VALUES (CAST(:id AS uuid), :email, 'x', 'RLS Seed', :role)"
                ),
                {"id": str(user_id), "email": email, "role": role},
            )
        for store_id, owner_id, name in ids["stores"]:
            await conn.execute(
                text(
                    "INSERT INTO stores (id, owner_id, name, slug) "
                    "VALUES (CAST(:id AS uuid), CAST(:owner AS uuid), :name, :slug)"
                ),
                {"id": str(store_id), "owner": str(owner_id), "name": name, "slug": name.lower()},
            )


async def _cleanup(migrator, ids) -> None:
    async with migrator.begin() as conn:
        for store_id, _, _ in ids["stores"]:
            await conn.execute(text("DELETE FROM stores WHERE id = CAST(:id AS uuid)"), {"id": str(store_id)})
        for user_id, _, _ in ids["users"]:
            await conn.execute(text("DELETE FROM users WHERE id = CAST(:id AS uuid)"), {"id": str(user_id)})


@pytest.mark.asyncio
async def test_rls_isolates_stores_between_sellers() -> None:
    seller_a, seller_b, admin = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    store_a, store_b = uuid.uuid4(), uuid.uuid4()
    ids = {
        "users": [
            (seller_a, f"rls-a-{seller_a}@example.com", "SELLER"),
            (seller_b, f"rls-b-{seller_b}@example.com", "SELLER"),
            (admin, f"rls-admin-{admin}@example.com", "ADMIN"),
        ],
        "stores": [
            (store_a, seller_a, "RLS A Store"),
            (store_b, seller_b, "RLS B Store"),
        ],
    }

    migrator = create_async_engine(MIGRATOR_URL)
    app = create_async_engine(APP_URL)
    await _seed(migrator, ids)
    try:
        # 1. No tenant context: the database returns nothing.
        async with app.begin() as conn:
            rows = (await conn.execute(text("SELECT name FROM stores WHERE name LIKE 'RLS %'"))).all()
            assert rows == []

        # 2. Seller B sees only B's store.
        async with app.begin() as conn:
            await conn.execute(
                text(
                    "SELECT set_config('app.current_user_id', :uid, true), "
                    "set_config('app.current_role', 'SELLER', true)"
                ),
                {"uid": str(seller_b)},
            )
            rows = (await conn.execute(text("SELECT name FROM stores WHERE name LIKE 'RLS %'"))).all()
            assert [row[0] for row in rows] == ["RLS B Store"]

        # 3. Seller B cannot insert a store owned by A (WITH CHECK).
        with pytest.raises(DBAPIError):
            async with app.begin() as conn:
                await conn.execute(
                    text(
                        "SELECT set_config('app.current_user_id', :uid, true), "
                        "set_config('app.current_role', 'SELLER', true)"
                    ),
                    {"uid": str(seller_b)},
                )
                await conn.execute(
                    text(
                        "INSERT INTO stores (id, owner_id, name, slug) "
                        "VALUES (CAST(:id AS uuid), CAST(:owner AS uuid), :name, :slug)"
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "owner": str(seller_a),
                        "name": "RLS Forged",
                        "slug": "rls-forged",
                    },
                )

        # 4. Administrators see every store.
        async with app.begin() as conn:
            await conn.execute(
                text(
                    "SELECT set_config('app.current_user_id', :uid, true), "
                    "set_config('app.current_role', 'ADMIN', true)"
                ),
                {"uid": str(admin)},
            )
            rows = (await conn.execute(text("SELECT name FROM stores WHERE name LIKE 'RLS %' ORDER BY name"))).all()
            assert [row[0] for row in rows] == ["RLS A Store", "RLS B Store"]
    finally:
        await _cleanup(migrator, ids)
        await migrator.dispose()
        await app.dispose()


@pytest.mark.asyncio
async def test_rls_enabled_on_stores_table() -> None:
    migrator = create_async_engine(MIGRATOR_URL)
    try:
        async with migrator.connect() as conn:
            enabled = (
                await conn.execute(
                    text(
                        "SELECT relrowsecurity FROM pg_class WHERE relname = 'stores'"
                    )
                )
            ).scalar_one()
            policies = (
                await conn.execute(
                    text("SELECT count(*) FROM pg_policies WHERE tablename = 'stores'")
                )
            ).scalar_one()
        assert enabled is True
        assert policies >= 1
    finally:
        await migrator.dispose()
