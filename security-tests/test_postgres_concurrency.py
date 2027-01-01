"""Real-PostgreSQL concurrency: row locks, reservations and duplicate guards.

Opt-in like the RLS suite. Point both variables at a *migrated* PostgreSQL
database (see .github/workflows/ci.yml, job "Backend on PostgreSQL"):

    SMA_TEST_POSTGRES_URL=postgresql+asyncpg://smart_market_app:...@127.0.0.1:5432/smart_market_test
    SMA_TEST_POSTGRES_MIGRATOR_URL=postgresql+asyncpg://smart_market_migrator:...@127.0.0.1:5432/smart_market_test

Unlike the SQLite suite, PostgreSQL enforces ``SELECT ... FOR UPDATE``
row locks, so concurrent pay/return/reserve calls must serialize: exactly
one capture, exactly one return, and stock that never goes negative.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import timedelta

import pytest
from app.core.errors import ApiError
from app.core.timeutil import utcnow
from app.modules.catalog.models import Product
from app.modules.identity.models import User
from app.modules.inventory.service import reserve_stock_line
from app.modules.ledger.models import LedgerLine, LedgerTransaction
from app.modules.orders import service as orders_service
from app.modules.orders.models import (
    LedgerEntry,
    Order,
    OrderItem,
    Payment,
    ReturnRequest,
    StockReservation,
    Suborder,
)
from app.modules.orders.payments import PaymentResult, RefundResult
from app.modules.stores.models import Store
from sqlalchemy import func, select
from sqlalchemy import text as _sql_text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

APP_URL = os.environ.get("SMA_TEST_POSTGRES_URL")
MIGRATOR_URL = os.environ.get("SMA_TEST_POSTGRES_MIGRATOR_URL")

pytestmark = pytest.mark.skipif(
    not (APP_URL and MIGRATOR_URL),
    reason="set SMA_TEST_POSTGRES_URL and SMA_TEST_POSTGRES_MIGRATOR_URL to run PostgreSQL concurrency tests",
)


class _CountingProvider:
    """Gateway double honouring idempotency keys, counting real captures."""

    name = "pg_fake_gateway"

    def __init__(self) -> None:
        self.capture_keys: dict[str, PaymentResult] = {}
        self.refund_keys: dict[str, RefundResult] = {}
        self.captures = 0
        self.refunds = 0

    async def capture(self, *, order_id, amount_cents, currency, idempotency_key):
        if idempotency_key in self.capture_keys:
            return self.capture_keys[idempotency_key]
        self.captures += 1
        result = PaymentResult(status="captured", provider_ref=f"ch_{uuid.uuid4().hex[:16]}")
        self.capture_keys[idempotency_key] = result
        return result

    async def refund(self, *, payment_ref, amount_cents, currency, idempotency_key):
        if idempotency_key in self.refund_keys:
            return self.refund_keys[idempotency_key]
        self.refunds += 1
        result = RefundResult(status="refunded", provider_ref=f"re_{uuid.uuid4().hex[:16]}")
        self.refund_keys[idempotency_key] = result
        return result


@pytest.fixture()
def pg_provider(monkeypatch):
    from app.modules.orders import refunds as refunds_module
    from app.modules.orders import service as service_module

    provider = _CountingProvider()
    monkeypatch.setattr(service_module, "get_provider", lambda: provider)
    monkeypatch.setattr(refunds_module, "get_provider", lambda: provider)
    return provider


def _session_factory(url: str) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(create_async_engine(url), expire_on_commit=False)


async def _seed_world(migrator_factory) -> dict:
    """Minimal seller/store/product/customer/order graph, committed."""
    ids = {
        "seller": uuid.uuid4(),
        "customer": uuid.uuid4(),
        "store": uuid.uuid4(),
        "product": uuid.uuid4(),
        "order": uuid.uuid4(),
        "suborder": uuid.uuid4(),
        "item": uuid.uuid4(),
    }
    tag = uuid.uuid4().hex[:8]
    expires = utcnow() + timedelta(minutes=30)
    async with migrator_factory() as session:
        # Insert in FK order with explicit flushes: the unit of work must
        # never emit a child row (product/order/suborder) before its parent.
        session.add_all(
            [
                User(
                    id=ids["seller"],
                    email=f"pg-conc-s-{tag}@example.com",
                    password_hash="x",
                    full_name="PG Seller",
                    role="SELLER",
                ),
                User(
                    id=ids["customer"],
                    email=f"pg-conc-c-{tag}@example.com",
                    password_hash="x",
                    full_name="PG Customer",
                    role="CUSTOMER",
                ),
            ]
        )
        await session.flush()
        session.add(
            Store(id=ids["store"], owner_id=ids["seller"], name="PG Store", slug=f"pg-store-{tag}")
        )
        await session.flush()
        session.add(
            Product(
                id=ids["product"],
                store_id=ids["store"],
                slug=f"pg-product-{tag}",
                name_ar="منتج",
                name_en="Product",
                price_cents=5000,
                stock_quantity=10,
                status="published",
            )
        )
        session.add(
            Order(
                id=ids["order"],
                customer_id=ids["customer"],
                currency="EGP",
                subtotal_cents=10000,
                shipping_cents=0,
                total_cents=10000,
                status="pending_payment",
                payment_expires_at=expires,
            )
        )
        await session.flush()
        session.add(
            Suborder(
                id=ids["suborder"],
                order_id=ids["order"],
                store_id=ids["store"],
                subtotal_cents=10000,
                total_cents=10000,
                commission_rate_bps=500,
                commission_cents=500,
                seller_net_cents=9500,
                status="pending_payment",
            )
        )
        await session.flush()
        session.add(
            OrderItem(
                id=ids["item"],
                suborder_id=ids["suborder"],
                product_id=ids["product"],
                name_ar="منتج",
                name_en="Product",
                unit_price_cents=5000,
                quantity=2,
                line_total_cents=10000,
            )
        )
        await session.commit()
    return ids


async def _seed_order_items(migrator_factory, ids: dict, count: int) -> list[uuid.UUID]:
    """Create ``count`` real order items so each reservation has a valid FK."""
    item_ids = [uuid.uuid4() for _ in range(count)]
    async with migrator_factory() as session:
        session.add_all(
            [
                OrderItem(
                    id=item_id,
                    suborder_id=ids["suborder"],
                    product_id=ids["product"],
                    name_ar="منتج",
                    name_en="Product",
                    unit_price_cents=5000,
                    quantity=3,
                    line_total_cents=15000,
                )
                for item_id in item_ids
            ]
        )
        await session.commit()
    return item_ids


async def _cleanup(migrator_factory, ids: dict) -> None:
    async with migrator_factory() as session:
        # Posted ledger rows are immutable (DB trigger): deleting the order
        # would SET NULL their order_id and trip the trigger. Disable the
        # immutability triggers only for this cleanup transaction (the
        # migrator owns the tables in the test database), delete this
        # order's ledger rows, then re-enable them in the same transaction.
        for trigger in ("ledger_transactions_immutable", "ledger_lines_immutable"):
            await session.execute(_sql_text(f"ALTER TABLE ledger_{trigger.split('_')[1]} DISABLE TRIGGER {trigger}"))
        ledger_tx_ids = select(LedgerTransaction.id).where(
            LedgerTransaction.order_id == ids["order"]
        )
        await session.execute(
            LedgerLine.__table__.delete().where(
                LedgerLine.__table__.c.transaction_id.in_(ledger_tx_ids)
            )
        )
        await session.execute(
            LedgerTransaction.__table__.delete().where(
                LedgerTransaction.__table__.c.order_id == ids["order"]
            )
        )
        for trigger in ("ledger_transactions_immutable", "ledger_lines_immutable"):
            await session.execute(_sql_text(f"ALTER TABLE ledger_{trigger.split('_')[1]} ENABLE TRIGGER {trigger}"))
        await session.execute(
            StockReservation.__table__.delete().where(
                StockReservation.__table__.c.order_id == ids["order"]
            )
        )
        await session.execute(
            LedgerEntry.__table__.delete().where(
                LedgerEntry.__table__.c.order_id == ids["order"]
            )
        )
        for model, pk in (
            (ReturnRequest, ids["order"]),
            (Payment, ids["order"]),
            (Order, ids["order"]),
            (Product, ids["product"]),
            (Store, ids["store"]),
            (User, ids["seller"]),
            (User, ids["customer"]),
        ):
            await session.execute(model.__table__.delete().where(model.__table__.c.id == pk))
        await session.commit()


@pytest.mark.asyncio
async def test_concurrent_pay_captures_exactly_once_on_postgres(pg_provider) -> None:
    app_factory = _session_factory(APP_URL)
    migrator_factory = _session_factory(MIGRATOR_URL)
    ids = await _seed_world(migrator_factory)
    try:
        async def pay_once() -> str:
            async with app_factory() as session:
                order = await session.get(Order, ids["order"])
                paid = await orders_service.pay_order(session, order)
                await session.commit()
                return paid.status

        results = await asyncio.gather(*(pay_once() for _ in range(4)), return_exceptions=True)
        errors = [r for r in results if isinstance(r, Exception)]
        assert pg_provider.captures == 1, f"errors={errors!r}"
        assert all(r == "paid" for r in results if not isinstance(r, Exception)), f"results={results!r}"

        async with app_factory() as session:
            captured = (
                await session.execute(
                    select(func.count())
                    .select_from(Payment)
                    .where(Payment.order_id == ids["order"], Payment.status == "captured")
                )
            ).scalar_one()
            order = await session.get(Order, ids["order"])
        assert captured == 1
        assert order.status == "paid"
    finally:
        await _cleanup(migrator_factory, ids)


@pytest.mark.asyncio
async def test_concurrent_return_requests_create_only_one_on_postgres(pg_provider) -> None:
    app_factory = _session_factory(APP_URL)
    migrator_factory = _session_factory(MIGRATOR_URL)
    ids = await _seed_world(migrator_factory)
    try:
        async with app_factory() as session:
            order = await session.get(Order, ids["order"])
            await orders_service.pay_order(session, order)
            await session.commit()

        async def request_once() -> object:
            async with app_factory() as session:
                created = await orders_service.request_return(
                    session, ids["item"], ids["customer"], "concurrent return", quantity=2
                )
                await session.commit()
                return created

        results = await asyncio.gather(*(request_once() for _ in range(4)), return_exceptions=True)
        created = [r for r in results if not isinstance(r, Exception)]
        refused = [r for r in results if isinstance(r, ApiError)]
        assert len(created) == 1, f"results={results!r}"
        assert len(refused) == 3
        assert all(r.code == "return_exists" for r in refused)

        async with app_factory() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(ReturnRequest)
                    .where(ReturnRequest.order_item_id == ids["item"])
                )
            ).scalar_one()
        assert total == 1
    finally:
        await _cleanup(migrator_factory, ids)


@pytest.mark.asyncio
async def test_concurrent_reservations_never_oversell_on_postgres() -> None:
    app_factory = _session_factory(APP_URL)
    migrator_factory = _session_factory(MIGRATOR_URL)
    ids = await _seed_world(migrator_factory)
    try:
        # Stock is 10; six concurrent holds of 3 units must allow only 3.
        # Each hold references its own real order item (FK on order_item_id).
        item_ids = await _seed_order_items(migrator_factory, ids, 6)

        async def reserve_once(n: int) -> object:
            async with app_factory() as session:
                reservation = await reserve_stock_line(
                    session,
                    order_id=ids["order"],
                    order_item_id=item_ids[n],
                    store_id=ids["store"],
                    product_id=ids["product"],
                    variant_id=None,
                    quantity=3,
                    ttl_minutes=30,
                )
                await session.commit()
                return reservation

        results = await asyncio.gather(*(reserve_once(i) for i in range(6)), return_exceptions=True)
        held = [r for r in results if not isinstance(r, Exception)]
        refused = [r for r in results if isinstance(r, Exception)]
        assert len(held) == 3, f"results={results!r}"
        assert len(refused) == 3

        async with app_factory() as session:
            product = await session.get(Product, ids["product"])
        assert product.stock_quantity == 1  # 10 - 3*3, never negative
    finally:
        await _cleanup(migrator_factory, ids)


@pytest.mark.asyncio
async def test_payment_racing_reservation_expiry_has_one_consistent_outcome_on_postgres(pg_provider) -> None:
    from app.modules.inventory.service import expire_due_reservations

    app_factory = _session_factory(APP_URL)
    migrator_factory = _session_factory(MIGRATOR_URL)
    ids = await _seed_world(migrator_factory)
    try:
        async with migrator_factory() as session:
            await reserve_stock_line(
                session,
                order_id=ids["order"],
                order_item_id=ids["item"],
                store_id=ids["store"],
                product_id=ids["product"],
                variant_id=None,
                quantity=1,
                ttl_minutes=30,
            )
            await session.commit()

        async def pay() -> str:
            async with app_factory() as session:
                order = await session.get(Order, ids["order"])
                try:
                    result = await orders_service.pay_order(session, order)
                    await session.commit()
                    return result.status
                except ApiError as exc:
                    await session.rollback()
                    return f"rejected:{exc.code}"

        async def expire() -> int:
            async with app_factory() as session:
                released = await expire_due_reservations(session, now=utcnow() + timedelta(hours=2))
                await session.commit()
                return released

        pay_result, released_count = await asyncio.wait_for(
            asyncio.gather(pay(), expire()), timeout=10
        )
        async with app_factory() as session:
            order = await session.get(Order, ids["order"])
            payment = (
                await session.execute(select(Payment).where(Payment.order_id == ids["order"]))
            ).scalar_one_or_none()
            reservation = (
                await session.execute(
                    select(StockReservation).where(StockReservation.order_id == ids["order"])
                )
            ).scalar_one()
            product = await session.get(Product, ids["product"])

        if order.status == "paid":
            assert pay_result == "paid"
            assert released_count == 0
            assert payment is not None and payment.status == "captured"
            assert reservation.consumed_at is not None and reservation.released_at is None
            assert product.stock_quantity == 9
        else:
            assert order.status == "cancelled"
            assert pay_result == "rejected:invalid_state"
            assert released_count == 1
            assert payment is None
            assert reservation.released_at is not None and reservation.consumed_at is None
            assert product.stock_quantity == 10
    finally:
        await _cleanup(migrator_factory, ids)
