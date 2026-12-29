"""Shared pytest bootstrap.

Runs the suites from the repository root against an in-memory database with
caching disabled, so tests never depend on a running stack.
"""

from __future__ import annotations

import os

os.environ.setdefault("SMA_ENVIRONMENT", "test")
os.environ.setdefault("SMA_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SMA_REDIS_URL", "")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture(scope="session")
def app():
    get_settings.cache_clear()
    return create_app()


@pytest.fixture(scope="session")
def client(app):
    with TestClient(app) as test_client:
        yield test_client
