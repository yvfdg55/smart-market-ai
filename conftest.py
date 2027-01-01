"""Shared pytest bootstrap.

Runs the suites against a temporary SQLite file (schema created from the
models) with Redis caching disabled, so tests never depend on a running
stack. PostgreSQL-specific behaviour (Row-Level Security) is covered by the
opt-in tests in ``security-tests/test_rls_postgres.py``.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="sma-tests-"))

os.environ["SMA_ENVIRONMENT"] = "test"
os.environ["SMA_DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP_DIR / 'test.db'}"
os.environ["SMA_REDIS_URL"] = ""
os.environ["SMA_MEDIA_ROOT"] = str(_TMP_DIR / "media")
os.environ["SMA_MAIL_DIR"] = str(_TMP_DIR / "mail")
os.environ.setdefault("SMA_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("SMA_FIELD_ENCRYPTION_KEY", "4f" * 32)

import pytest
from app.core import rate_limit
from app.core.config import get_settings
from app.core.db import Base
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


def _run_in_new_engine(callback) -> None:
    engine = create_async_engine(os.environ["SMA_DATABASE_URL"])

    async def runner() -> None:
        async with engine.begin() as connection:
            await callback(connection)
        await engine.dispose()

    asyncio.run(runner())


@pytest.fixture(scope="session", autouse=True)
def _schema() -> None:
    async def callback(connection) -> None:
        await connection.run_sync(Base.metadata.create_all)

    # Importing the app already registered every model on Base.metadata.
    create_app()
    _run_in_new_engine(callback)
    yield
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def _clean_state():
    rate_limit.reset_fallback()
    yield

    async def truncate(connection) -> None:
        for table in reversed(Base.metadata.sorted_tables):
            await connection.execute(text(f'DELETE FROM "{table.name}"'))

    _run_in_new_engine(truncate)
    rate_limit.reset_fallback()


@pytest.fixture(scope="session")
def app():
    get_settings.cache_clear()
    return create_app()


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client
