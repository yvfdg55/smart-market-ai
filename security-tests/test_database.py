"""Database architecture tests: constraints, FKs, inventory movements, order history, ledger, seeds."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import uuid

import pytest

from testsupport import (
    API,
    create_product,
    csrf,
    make_customer,
    make_seller,
)

SHIPPING = {
    "name": "Customer Name",
    "phone": "+201000000000",
    "address": "12 Example Street",
    "city": "Cairo",
    "country": "EG",
}


def _db() -> sqlite3.Connection:
    path = os.environ["SMA_DATABASE_URL"].split("///", 1)[1]
    connection = sqlite3.connect(path, timeout=10)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _buy(customer, token: str, product_id: str, quantity: int = 1) -> dict:
    assert (
        customer.post(
            f"{API}/cart/items", json={"product_id": product_id, "quantity": quantity}, headers=csrf(token)
        ).status_code
        == 201
    )
    order = customer.post(
        f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(token)
    ).json()
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(token)).status_code == 200
    return order


def _return_item(app, seller, seller_token, customer, customer_token, order: dict) -> dict:
    item = order["suborders"][0]["items"][0]
    response = customer.post(
        f"{API}/orders/items/{item['id']}/returns",
        json={"reason": "Damaged on arrival"},
        headers=csrf(customer_token),
    )
    assert response.status_code == 201, response.text
    request_id = response.json()["id"]
    decided = seller.patch(
        f"{API}/seller/returns/{request_id}",
        json={"decision": "approve"},
        headers=csrf(seller_token),
    )
    assert decided.status_code == 200, decided.text
    return decided.json()


def test_check_constraints_unique_and_foreign_keys_are_enforced(app) -> None:
    seller, token, _ = make_seller(app, "db-const-s@example.com", "db-const")
    product = create_product(seller, token, "db-const-item", price_cents=5000, stock=5)
    customer, ctoken = make_customer(app, "db-const-c@example.com")
    order = _buy(customer, ctoken, product["id"], quantity=1)
    assert order["total_cents"] > 0

    connection = _db()
    try:
        product_hex = uuid.UUID(product["id"]).hex
        customer_hex = connection.execute(
            "SELECT id FROM users WHERE email = ?", ("db-const-c@example.com",)
        ).fetchone()[0]
        order_hex = uuid.UUID(order["id"]).hex

        # CHECK: product price cannot be negative.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE products SET price_cents = -1 WHERE id = ?", (product_hex,)
            )
        connection.rollback()

        # CHECK: rating must be within 1..5.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO product_reviews (id, product_id, customer_id, rating, comment, created_at) "
                "VALUES (?, ?, ?, 9, '', CURRENT_TIMESTAMP)",
                (uuid.uuid4().hex, product_hex, customer_hex),
            )
        connection.rollback()

        # FK: a review for a non-existent product is rejected.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO product_reviews (id, product_id, customer_id, rating, comment, created_at) "
                "VALUES (?, ?, ?, 4, '', CURRENT_TIMESTAMP)",
                (uuid.uuid4().hex, "0" * 32, customer_hex),
            )
        connection.rollback()

        # UNIQUE: one review per customer per product.
        connection.execute(
            "INSERT INTO product_reviews (id, product_id, customer_id, rating, comment, created_at) "
            "VALUES (?, ?, ?, 4, '', CURRENT_TIMESTAMP)",
            (uuid.uuid4().hex, product_hex, customer_hex),
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO product_reviews (id, product_id, customer_id, rating, comment, created_at) "
                "VALUES (?, ?, ?, 5, '', CURRENT_TIMESTAMP)",
                (uuid.uuid4().hex, product_hex, customer_hex),
            )
        connection.rollback()

        # CHECK: order total must equal subtotal + shipping.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE orders SET total_cents = total_cents + 1 WHERE id = ?", (order_hex,)
            )
        connection.rollback()

        # CHECK: cart quantity must be positive.
        assert (
            customer.post(
                f"{API}/cart/items",
                json={"product_id": product["id"], "quantity": 1},
                headers=csrf(ctoken),
            ).status_code
            == 201
        )
        cart_hex = connection.execute(
            "SELECT id FROM carts WHERE customer_id = ?", (customer_hex,)
        ).fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO cart_items (id, cart_id, product_id, variant_id, quantity, created_at, updated_at) "
                "VALUES (?, ?, ?, NULL, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (uuid.uuid4().hex, cart_hex, product_hex),
            )
        connection.rollback()

        # CHECK: commission rate stays within 0..10000 bps.
        connection.execute(
            "INSERT OR IGNORE INTO platform_settings (id, commission_rate_bps) VALUES (1, 500)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE platform_settings SET commission_rate_bps = 20000 WHERE id = 1")
        connection.rollback()
    finally:
        connection.close()


def test_inventory_movements_track_every_stock_change(app) -> None:
    seller, token, _ = make_seller(app, "db-inv-s@example.com", "db-inv")
    product = create_product(seller, token, "db-inv-item", price_cents=4000, stock=5)
    customer, ctoken = make_customer(app, "db-inv-c@example.com")
    order = _buy(customer, ctoken, product["id"], quantity=2)

    adjusted = seller.patch(
        f"{API}/seller/products/{product['id']}",
        json={"stock_quantity": 10},
        headers=csrf(token),
    )
    assert adjusted.status_code == 200, adjusted.text
    _return_item(app, seller, token, customer, ctoken, order)

    connection = _db()
    try:
        product_hex = uuid.UUID(product["id"]).hex
        rows = connection.execute(
            "SELECT movement_type, quantity_delta FROM inventory_movements "
            "WHERE product_id = ? ORDER BY created_at, movement_type",
            (product_hex,),
        ).fetchall()
        deltas = sorted(rows)
        assert deltas == [
            ("adjustment", 7),
            ("initial", 5),
            ("reserve", -2),
            ("return", 2),
            ("sale", -2),
        ]
        assert sum(delta for _, delta in rows) == 10
        stock = connection.execute(
            "SELECT stock_quantity FROM products WHERE id = ?", (product_hex,)
        ).fetchone()[0]
        assert stock == 12  # 5 - 2 reserved + 7 adjustment + 2 returned
        linked = connection.execute(
            "SELECT COUNT(*) FROM inventory_movements WHERE order_id = ? AND order_item_id IS NOT NULL",
            (uuid.UUID(order["id"]).hex,),
        ).fetchone()[0]
        assert linked == 3  # reserve + sale + return movements for the line
    finally:
        connection.close()


def test_order_status_history_records_the_full_lifecycle(app) -> None:
    seller, token, _ = make_seller(app, "db-hist-s@example.com", "db-hist")
    product = create_product(seller, token, "db-hist-item", price_cents=3000, stock=3)
    customer, ctoken = make_customer(app, "db-hist-c@example.com")
    order = _buy(customer, ctoken, product["id"], quantity=1)
    suborder_id = order["suborders"][0]["id"]

    shipped = seller.patch(
        f"{API}/seller/suborders/{suborder_id}/ship",
        json={"tracking_code": "TRK-1"},
        headers=csrf(token),
    )
    assert shipped.status_code == 200, shipped.text
    delivered = customer.post(
        f"{API}/orders/suborders/{suborder_id}/confirm-delivery", headers=csrf(ctoken)
    )
    assert delivered.status_code == 200, delivered.text

    connection = _db()
    try:
        order_hex = uuid.UUID(order["id"]).hex
        suborder_hex = uuid.UUID(suborder_id).hex
        order_rows = connection.execute(
            "SELECT from_status, to_status FROM order_status_history "
            "WHERE order_id = ? AND suborder_id IS NULL ORDER BY id",
            (order_hex,),
        ).fetchall()
        assert order_rows[0] == (None, "pending_payment")
        assert [row[1] for row in order_rows] == [
            "pending_payment",
            "paid",
            "shipped",
            "delivered",
        ]
        sub_rows = connection.execute(
            "SELECT from_status, to_status FROM order_status_history "
            "WHERE suborder_id = ? ORDER BY id",
            (suborder_hex,),
        ).fetchall()
        assert [row[1] for row in sub_rows] == ["pending_payment", "paid", "shipped", "delivered"]
    finally:
        connection.close()


def test_double_entry_ledger_balances_and_refund_reverses(app) -> None:
    seller, token, _ = make_seller(app, "db-led-s@example.com", "db-led")
    product = create_product(seller, token, "db-led-item", price_cents=6000, stock=4)
    customer, ctoken = make_customer(app, "db-led-c@example.com")
    order = _buy(customer, ctoken, product["id"], quantity=2)
    suborder = order["suborders"][0]

    connection = _db()
    try:
        order_hex = uuid.UUID(order["id"]).hex

        def balance() -> tuple[int, int]:
            row = connection.execute(
                "SELECT "
                "COALESCE(SUM(CASE WHEN l.side = 'debit' THEN l.amount_cents ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN l.side = 'credit' THEN l.amount_cents ELSE 0 END), 0) "
                "FROM ledger_lines l JOIN ledger_transactions t ON t.id = l.transaction_id "
                "WHERE t.order_id = ?",
                (order_hex,),
            ).fetchone()
            return int(row[0]), int(row[1])

        debit, credit = balance()
        assert debit == credit == order["total_cents"]

        sale_lines = connection.execute(
            "SELECT a.code, l.side, l.amount_cents FROM ledger_lines l "
            "JOIN ledger_accounts a ON a.id = l.account_id "
            "JOIN ledger_transactions t ON t.id = l.transaction_id "
            "WHERE t.order_id = ? AND t.kind = 'sale' ORDER BY a.code, l.side",
            (order_hex,),
        ).fetchall()
        by_key = {(code, side): amount for code, side, amount in sale_lines}
        assert by_key[("platform:cash", "debit")] == suborder["total_cents"]
        assert by_key[("platform:commission_revenue", "credit")] == suborder["commission_cents"]
        assert by_key[(f"seller_payable:{uuid.UUID(suborder['store_id'])}", "credit")] == suborder[
            "seller_net_cents"
        ]
    finally:
        connection.close()

    _return_item(app, seller, token, customer, ctoken, order)

    connection = _db()
    try:
        order_hex = uuid.UUID(order["id"]).hex
        kinds = [
            row[0]
            for row in connection.execute(
                "SELECT kind FROM ledger_transactions WHERE order_id = ? ORDER BY created_at, kind",
                (order_hex,),
            ).fetchall()
        ]
        assert sorted(kinds) == ["refund", "sale"]
        debit, credit = connection.execute(
            "SELECT "
            "COALESCE(SUM(CASE WHEN l.side = 'debit' THEN l.amount_cents ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN l.side = 'credit' THEN l.amount_cents ELSE 0 END), 0) "
            "FROM ledger_lines l JOIN ledger_transactions t ON t.id = l.transaction_id "
            "WHERE t.order_id = ?",
            (order_hex,),
        ).fetchone()
        assert debit == credit
        refund_lines = connection.execute(
            "SELECT a.code, l.side, l.amount_cents FROM ledger_lines l "
            "JOIN ledger_accounts a ON a.id = l.account_id "
            "JOIN ledger_transactions t ON t.id = l.transaction_id "
            "WHERE t.order_id = ? AND t.kind = 'refund'",
            (order_hex,),
        ).fetchall()
        refund_debits = sorted(
            (code, amount) for code, side, amount in refund_lines if side == "debit"
        )
        assert any(code == "platform:cash" and side == "credit" for code, side, _ in refund_lines)
        assert refund_debits
    finally:
        connection.close()


def test_unbalanced_ledger_transaction_is_rejected() -> None:
    from app.core.db import get_sessionmaker
    from app.core.errors import ApiError
    from app.modules.ledger.service import LineInput, post_transaction

    async def attempt() -> str | None:
        async with get_sessionmaker()() as session:
            try:
                await post_transaction(
                    session,
                    kind="sale",
                    currency="EGP",
                    lines=[
                        LineInput("platform:cash", "debit", 1000),
                        LineInput("platform:commission_revenue", "credit", 900),
                    ],
                )
                await session.rollback()
                return None
            except ApiError as exc:
                await session.rollback()
                return exc.code

    assert asyncio.run(attempt()) == "unbalanced_ledger"


def test_ledger_idempotency_key_prevents_duplicate_or_changed_posting() -> None:
    from app.core.db import get_sessionmaker
    from app.core.errors import ApiError
    from app.modules.ledger.models import LedgerTransaction
    from app.modules.ledger.service import LineInput, post_transaction
    from sqlalchemy import func, select

    key = f"ledger-regression-{uuid.uuid4()}"

    async def attempt() -> tuple[uuid.UUID, int, str | None]:
        async with get_sessionmaker()() as session:
            lines = [LineInput("platform:cash", "debit", 250),
                     LineInput("platform:commission_revenue", "credit", 250)]
            first = await post_transaction(
                session, kind="sale", currency="EGP", lines=lines, memo="Regression", idempotency_key=key
            )
            replay = await post_transaction(
                session, kind="sale", currency="EGP", lines=lines, memo="Regression", idempotency_key=key
            )
            assert replay.id == first.id
            await session.flush()
            count = await session.scalar(
                select(func.count(LedgerTransaction.id)).where(LedgerTransaction.idempotency_key == key)
            )
            conflict = None
            try:
                await post_transaction(
                    session,
                    kind="sale",
                    currency="EGP",
                    lines=[
                        LineInput("platform:cash", "debit", 300),
                        LineInput("platform:commission_revenue", "credit", 300),
                    ],
                    memo="Regression",
                    idempotency_key=key,
                )
            except ApiError as exc:
                conflict = exc.code
            await session.commit()
            return first.id, int(count or 0), conflict

    _, count, conflict = asyncio.run(attempt())
    assert count == 1
    assert conflict == "ledger_idempotency_conflict"


def test_reference_seed_script_is_idempotent(app) -> None:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(root, "scripts", "seed_reference.py")
    env = {**os.environ, "SMA_DATABASE_URL": os.environ["SMA_DATABASE_URL"]}
    first = subprocess.run([sys.executable, script], capture_output=True, text=True, env=env, check=True)
    first_result = json.loads(first.stdout.strip().splitlines()[-1])
    assert set(first_result["added_currencies"]) == {"EGP", "USD", "SAR", "AED"}
    assert len(first_result["added_categories"]) == 8
    second = subprocess.run([sys.executable, script], capture_output=True, text=True, env=env, check=True)
    second_result = json.loads(second.stdout.strip().splitlines()[-1])
    assert second_result == {"added_currencies": [], "added_categories": []}

    connection = _db()
    try:
        assert connection.execute("SELECT COUNT(*) FROM currencies").fetchone()[0] == 4
        assert connection.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 8
        assert connection.execute("SELECT commission_rate_bps FROM platform_settings WHERE id = 1").fetchone() is not None
    finally:
        connection.close()
