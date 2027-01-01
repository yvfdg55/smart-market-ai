"""Checkout locking guarantees for concurrent requests."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.dialects import postgresql

from app.modules.orders.service import checkout


class _CapturedCartQuery(Exception):
    pass


class _CaptureSession:
    statement = None

    async def execute(self, statement):
        self.statement = statement
        raise _CapturedCartQuery


@pytest.mark.asyncio
async def test_checkout_locks_cart_row_before_reading_cart_items() -> None:
    session = _CaptureSession()

    with pytest.raises(_CapturedCartQuery):
        await checkout(
            session,  # type: ignore[arg-type]
            customer_id=uuid.uuid4(),
            ship_name="Test Customer",
            ship_phone="+201000000000",
            ship_address="1 Test Street",
            ship_city="Cairo",
        )

    assert session.statement is not None
    sql = str(session.statement.compile(dialect=postgresql.dialect()))
    assert "FROM carts" in sql
    assert "FOR UPDATE" in sql
