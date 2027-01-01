"""Enterprise money safety: payment idempotency, refunds, reservations,
concurrency and security hardening.

These tests exercise the real HTTP surface (plus direct service calls for
the expiry job) against the SQLite test database configured in conftest.
Provider behaviour is faked at the provider boundary with an in-memory
double that honours idempotency keys exactly like a real gateway would.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import threading
import uuid
from datetime import timedelta

import pytest
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.timeutil import utcnow
from app.modules.orders import service as orders_service
from app.modules.orders.payments import PaymentResult, RefundResult
from fastapi.testclient import TestClient

from testsupport import API, create_product, csrf, make_customer, make_seller, set_role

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


def _stock(product_id: str) -> int:
    connection = _db()
    try:
        return int(
            connection.execute(
                "SELECT stock_quantity FROM products WHERE id = ?", (uuid.UUID(product_id).hex,)
            ).fetchone()[0]
        )
    finally:
        connection.close()


def _order(status: str = "pending_payment") -> tuple[dict, object, str, object, str, dict]:
    """Seller + published product + customer checkout. Returns the order."""
    seller, stoken, _ = make_seller(app_fixture[0], "money-s@example.com", "money-s")
    product = create_product(seller, stoken, "money-item", price_cents=5000, stock=5)
    customer, ctoken = make_customer(app_fixture[0], "money-c@example.com")
    assert (
        customer.post(
            f"{API}/cart/items", json={"product_id": product["id"], "quantity": 2}, headers=csrf(ctoken)
        ).status_code
        == 201
    )
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).json()
    return order, seller, stoken, customer, ctoken, product


# The `app` fixture value is injected per-test via the helper below instead
# of a module global: each test builds its world with `world(app)`.
app_fixture: list = [None]


def world(app):
    app_fixture[0] = app
    seller, stoken, _ = make_seller(app, "money-s@example.com", "money-s")
    product = create_product(seller, stoken, "money-item", price_cents=5000, stock=5)
    customer, ctoken = make_customer(app, "money-c@example.com")
    assert (
        customer.post(
            f"{API}/cart/items", json={"product_id": product["id"], "quantity": 2}, headers=csrf(ctoken)
        ).status_code
        == 201
    )
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).json()
    return order, seller, stoken, customer, ctoken, product


def _pay(customer, ctoken, order_id, key=None):
    headers = dict(csrf(ctoken))
    if key:
        headers["Idempotency-Key"] = key
    return customer.post(f"{API}/orders/{order_id}/pay", headers=headers)


def _return_and_approve(app, customer, ctoken, seller, stoken, order, quantity=None):
    item = order["suborders"][0]["items"][0]
    body: dict = {"reason": "Changed my mind"}
    if quantity is not None:
        body["quantity"] = quantity
    created = customer.post(f"{API}/orders/items/{item['id']}/returns", json=body, headers=csrf(ctoken))
    assert created.status_code == 201, created.text
    decided = seller.patch(
        f"{API}/seller/returns/{created.json()['id']}", json={"decision": "approve"}, headers=csrf(stoken)
    )
    return created.json(), decided


class _FakeProvider:
    """In-memory gateway double honouring idempotency keys."""

    name = "fake_gateway"

    def __init__(self) -> None:
        self.capture_keys: dict[str, PaymentResult] = {}
        self.refund_keys: dict[str, RefundResult] = {}
        self.capture_calls = 0
        self.capture_attempt_keys: list[str] = []
        self.refund_calls = 0
        self.fail_captures = 0
        self.fail_refunds = 0
        self.timeout_after_capture = False

    async def capture(self, *, order_id, amount_cents, currency, idempotency_key):
        self.capture_calls += 1
        self.capture_attempt_keys.append(idempotency_key)
        if idempotency_key in self.capture_keys:
            return self.capture_keys[idempotency_key]
        if self.fail_captures > 0:
            self.fail_captures -= 1
            return PaymentResult(status="failed", provider_ref="", decline_code="insufficient_funds")
        result = PaymentResult(status="captured", provider_ref=f"ch_{uuid.uuid4().hex[:16]}")
        self.capture_keys[idempotency_key] = result
        if self.timeout_after_capture:
            self.timeout_after_capture = False
            raise ApiError(503, "payment_unavailable", "Simulated lost response after capture")
        return result

    async def refund(self, *, payment_ref, amount_cents, currency, idempotency_key):
        self.refund_calls += 1
        if idempotency_key in self.refund_keys:
            return self.refund_keys[idempotency_key]
        if self.fail_refunds > 0:
            self.fail_refunds -= 1
            return RefundResult(status="failed", provider_ref="", decline_code="gateway_declined")
        result = RefundResult(status="refunded", provider_ref=f"re_{uuid.uuid4().hex[:16]}")
        self.refund_keys[idempotency_key] = result
        return result


@pytest.fixture()
def fake_provider(monkeypatch):
    from app.modules.orders import refunds as refunds_module
    from app.modules.orders import service as service_module

    provider = _FakeProvider()
    monkeypatch.setattr(service_module, "get_provider", lambda: provider)
    monkeypatch.setattr(refunds_module, "get_provider", lambda: provider)
    return provider


# --- Payment ----------------------------------------------------------------


def test_double_pay_with_same_idempotency_key_captures_once(app, fake_provider) -> None:
    order, _seller, _st, customer, ctoken, _product = world(app)
    key = "pay-key-double-0001"
    first = _pay(customer, ctoken, order["id"], key)
    assert first.status_code == 200, first.text
    second = _pay(customer, ctoken, order["id"], key)
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "paid"
    assert fake_provider.capture_calls == 1

    connection = _db()
    try:
        payments = connection.execute(
            "SELECT COUNT(*) FROM payments WHERE order_id = ? AND status = 'captured'",
            (uuid.UUID(order["id"]).hex,),
        ).fetchone()[0]
        assert payments == 1
    finally:
        connection.close()


def test_payment_key_cannot_be_reused_for_another_order(app, fake_provider) -> None:
    order_a, _seller, _st, customer, ctoken, product = world(app)
    key = "pay-key-cross-order-0001"
    assert _pay(customer, ctoken, order_a["id"], key).status_code == 200

    assert customer.post(
        f"{API}/cart/items", json={"product_id": product["id"], "quantity": 1}, headers=csrf(ctoken)
    ).status_code == 201
    order_b = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).json()

    conflict = _pay(customer, ctoken, order_b["id"], key)
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "idempotency_key_conflict"
    assert fake_provider.capture_calls == 1

    connection = _db()
    try:
        assert connection.execute(
            "SELECT status FROM orders WHERE id = ?", (uuid.UUID(order_b["id"]).hex,)
        ).fetchone()[0] == "pending_payment"
        assert connection.execute(
            "SELECT COUNT(*) FROM payments WHERE order_id = ?", (uuid.UUID(order_b["id"]).hex,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM ledger_entries WHERE order_id = ? AND entry_type = 'sale'",
            (uuid.UUID(order_b["id"]).hex,),
        ).fetchone()[0] == 0
    finally:
        connection.close()

    assert _pay(customer, ctoken, order_b["id"], "pay-key-order-b-0001").status_code == 200
    paid_reuse = _pay(customer, ctoken, order_b["id"], key)
    assert paid_reuse.status_code == 409, paid_reuse.text
    assert paid_reuse.json()["error"]["code"] == "idempotency_key_conflict"
    assert fake_provider.capture_calls == 2


def test_ambiguous_capture_retry_uses_same_provider_key(app, fake_provider) -> None:
    order, _seller, _st, customer, ctoken, _product = world(app)
    fake_provider.timeout_after_capture = True

    first = _pay(customer, ctoken, order["id"], "client-key-before-timeout")
    assert first.status_code == 503, first.text
    retry = _pay(customer, ctoken, order["id"], "different-client-key-after-timeout")
    assert retry.status_code == 200, retry.text
    assert fake_provider.capture_calls == 2
    assert len(fake_provider.capture_keys) == 1
    assert fake_provider.capture_attempt_keys[0] == fake_provider.capture_attempt_keys[1]


def test_concurrent_pay_attempts_capture_once(app, fake_provider) -> None:
    order, _seller, _st, customer, ctoken, _product = world(app)
    results: list[int] = []

    def attempt() -> None:
        client = TestClient(app)
        # Reuse the customer session cookie from the original client.
        client.cookies.set("sma_session", customer.cookies.get("sma_session", ""))
        response = client.post(
            f"{API}/orders/{order['id']}/pay",
            headers={**csrf(ctoken), "Idempotency-Key": "pay-key-race-00001"},
        )
        results.append(response.status_code)

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    # On PostgreSQL the row lock serializes all four to 200. On SQLite
    # (no row locks) losers may reach the provider with the same
    # idempotency key before the winner commits; the fake gateway dedupes
    # by key exactly like a real provider, so precisely one charge exists.
    assert results.count(200) >= 1, results
    assert all(status in (200, 409) for status in results), results
    assert len(fake_provider.capture_keys) == 1
    connection = _db()
    try:
        captured = connection.execute(
            "SELECT COUNT(*) FROM payments WHERE order_id = ? AND status = 'captured'",
            (uuid.UUID(order["id"]).hex,),
        ).fetchone()[0]
        assert captured == 1
    finally:
        connection.close()


def test_failed_capture_keeps_order_payable_and_stock_reserved(app, fake_provider) -> None:
    order, _seller, _st, customer, ctoken, product = world(app)
    assert _stock(product["id"]) == 3  # 5 - 2 reserved at checkout
    fake_provider.fail_captures = 1
    failed = _pay(customer, ctoken, order["id"])
    assert failed.status_code == 402, failed.text
    assert _stock(product["id"]) == 3
    retried = _pay(customer, ctoken, order["id"])
    assert retried.status_code == 200, retried.text
    assert _stock(product["id"]) == 3


def test_cancel_unpaid_order_releases_stock_exactly_once(app, fake_provider) -> None:
    order, _seller, _st, customer, ctoken, product = world(app)
    assert _stock(product["id"]) == 3
    cancelled = customer.post(f"{API}/orders/{order['id']}/cancel", headers=csrf(ctoken))
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert _stock(product["id"]) == 5
    again = customer.post(f"{API}/orders/{order['id']}/cancel", headers=csrf(ctoken))
    assert again.status_code == 409
    assert _stock(product["id"]) == 5


def test_checkout_cannot_oversell_last_units(app, fake_provider) -> None:
    seller, stoken, _ = make_seller(app, "over-s@example.com", "over-s")
    product = create_product(seller, stoken, "over-item", price_cents=1000, stock=1)
    customer, ctoken = make_customer(app, "over-c@example.com")
    assert (
        customer.post(
            f"{API}/cart/items", json={"product_id": product["id"], "quantity": 1}, headers=csrf(ctoken)
        ).status_code
        == 201
    )
    assert customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).status_code == 201
    assert _stock(product["id"]) == 0

    second = TestClient(app)
    from testsupport import register_and_login

    _, token2 = register_and_login(second, "over-c2@example.com")
    carted = second.post(
        f"{API}/cart/items", json={"product_id": product["id"], "quantity": 1}, headers=csrf(token2)
    )
    if carted.status_code == 201:
        rejected = second.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(token2))
        assert rejected.status_code == 409, rejected.text
        assert rejected.json()["error"]["code"] == "insufficient_stock"
    else:
        assert carted.status_code == 409, carted.text
    assert _stock(product["id"]) == 0


# --- Refunds and returns ------------------------------------------------------


def test_approved_return_refunds_through_provider_once(app, fake_provider) -> None:
    order, seller, stoken, customer, ctoken, product = world(app)
    assert _pay(customer, ctoken, order["id"]).status_code == 200
    created, decided = _return_and_approve(app, customer, ctoken, seller, stoken, order)
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "refunded"
    assert fake_provider.refund_calls == 1
    assert _stock(product["id"]) == 5  # restocked

    connection = _db()
    try:
        order_hex = uuid.UUID(order["id"]).hex
        refunds = connection.execute(
            "SELECT status, amount_cents FROM refunds WHERE order_id = ?", (order_hex,)
        ).fetchall()
        assert refunds == [("refunded", 10000)]  # line total; shipping is not refunded on returns
        payment = connection.execute(
            "SELECT status, refunded_cents FROM payments WHERE order_id = ?", (order_hex,)
        ).fetchone()
        assert payment == ("partially_refunded", 10000)
    finally:
        connection.close()

    # Deciding again is a safe no-op: no second provider refund.
    replay = seller.patch(
        f"{API}/seller/returns/{created['id']}", json={"decision": "approve"}, headers=csrf(stoken)
    )
    assert replay.status_code == 200, replay.text
    assert fake_provider.refund_calls == 1


def test_partial_return_refunds_only_returned_units(app, fake_provider) -> None:
    order, seller, stoken, customer, ctoken, product = world(app)
    assert _pay(customer, ctoken, order["id"]).status_code == 200
    _created, decided = _return_and_approve(app, customer, ctoken, seller, stoken, order, quantity=1)
    assert decided.status_code == 200, decided.text
    assert decided.json()["quantity"] == 1
    assert decided.json()["refund_amount_cents"] == 5000
    assert _stock(product["id"]) == 4  # one unit back

    connection = _db()
    try:
        order_hex = uuid.UUID(order["id"]).hex
        refunds = connection.execute(
            "SELECT amount_cents FROM refunds WHERE order_id = ?", (order_hex,)
        ).fetchall()
        assert refunds == [(5000,)]
        payment = connection.execute(
            "SELECT status, refunded_cents FROM payments WHERE order_id = ?", (order_hex,)
        ).fetchone()
        assert payment == ("partially_refunded", 5000)
    finally:
        connection.close()


def test_failed_refund_retry_still_obeys_remaining_payment_cap(app, fake_provider) -> None:
    order, seller, stoken, customer, ctoken, _product = world(app)
    assert _pay(customer, ctoken, order["id"]).status_code == 200
    item = order["suborders"][0]["items"][0]
    created = customer.post(
        f"{API}/orders/items/{item['id']}/returns",
        json={"reason": "Broken", "quantity": 1},
        headers=csrf(ctoken),
    ).json()
    fake_provider.fail_refunds = 1
    failed = seller.patch(
        f"{API}/seller/returns/{created['id']}", json={"decision": "approve"}, headers=csrf(stoken)
    )
    assert failed.status_code == 502, failed.text

    admin = TestClient(app)
    from testsupport import register_and_login

    _, atoken = register_and_login(admin, "refund-cap-admin@example.com")
    set_role("refund-cap-admin@example.com", "ADMIN")
    connection = _db()
    try:
        connection.execute(
            "UPDATE users SET mfa_enabled = 1 WHERE email = 'refund-cap-admin@example.com'"
        )
        connection.commit()
    finally:
        connection.close()

    consume_most = order["total_cents"] - 4000
    manual = admin.post(
        f"{API}/admin/orders/{order['id']}/refund",
        json={"amount_cents": consume_most, "idempotency_key": "failed-retry-cap-manual", "reason": "Adjustment"},
        headers=csrf(atoken),
    )
    assert manual.status_code == 200, manual.text
    retry = seller.patch(
        f"{API}/seller/returns/{created['id']}", json={"decision": "approve"}, headers=csrf(stoken)
    )
    assert retry.status_code == 409, retry.text
    assert retry.json()["error"]["code"] == "refund_exceeds_payment"
    assert fake_provider.refund_calls == 2  # failure and manual refund; retry rejected locally


def test_partial_unit_refunds_preserve_all_discounted_cents() -> None:
    from types import SimpleNamespace

    from app.modules.orders.service import _refundable_amount

    suborder = SimpleNamespace(discount_cents=0, subtotal_cents=100, commission_rate_bps=0)
    item = SimpleNamespace(line_total_cents=100, quantity=3)
    pieces = [
        _refundable_amount(suborder, item, 1, previously_refunded_quantity=previous)[0]
        for previous in (0, 1, 2)
    ]
    assert pieces == [33, 33, 34]
    assert sum(pieces) == 100


def test_failed_provider_refund_moves_no_money_and_can_retry(app, fake_provider) -> None:
    order, seller, stoken, customer, ctoken, product = world(app)
    assert _pay(customer, ctoken, order["id"]).status_code == 200
    item = order["suborders"][0]["items"][0]
    created = customer.post(
        f"{API}/orders/items/{item['id']}/returns",
        json={"reason": "Broken"},
        headers=csrf(ctoken),
    ).json()
    fake_provider.fail_refunds = 1
    failed = seller.patch(
        f"{API}/seller/returns/{created['id']}", json={"decision": "approve"}, headers=csrf(stoken)
    )
    assert failed.status_code == 502, failed.text
    assert _stock(product["id"]) == 3  # nothing restocked

    connection = _db()
    try:
        order_hex = uuid.UUID(order["id"]).hex
        ledger_refunds = connection.execute(
            "SELECT COUNT(*) FROM ledger_entries WHERE order_id = ? AND entry_type = 'refund'",
            (order_hex,),
        ).fetchone()[0]
        assert ledger_refunds == 0
        failed_refunds = connection.execute(
            "SELECT status, attempts FROM refunds WHERE order_id = ?", (order_hex,)
        ).fetchall()
        assert failed_refunds == [("failed", 1)]
        return_status = connection.execute(
            "SELECT status FROM return_requests WHERE order_id = ?", (order_hex,)
        ).fetchone()[0]
        assert return_status == "refund_failed"
    finally:
        connection.close()

    retried = seller.patch(
        f"{API}/seller/returns/{created['id']}", json={"decision": "approve"}, headers=csrf(stoken)
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "refunded"
    assert _stock(product["id"]) == 5


def test_duplicate_return_request_is_rejected(app, fake_provider) -> None:
    order, _seller, _st, customer, ctoken, _product = world(app)
    assert _pay(customer, ctoken, order["id"]).status_code == 200
    item = order["suborders"][0]["items"][0]
    first = customer.post(
        f"{API}/orders/items/{item['id']}/returns", json={"reason": "Broken"}, headers=csrf(ctoken)
    )
    assert first.status_code == 201, first.text
    second = customer.post(
        f"{API}/orders/items/{item['id']}/returns", json={"reason": "Broken again"}, headers=csrf(ctoken)
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "return_exists"


def test_manual_partial_refund_is_idempotent_and_capped(app, fake_provider) -> None:
    order, _seller, _st, customer, ctoken, _product = world(app)
    assert _pay(customer, ctoken, order["id"]).status_code == 200

    admin = TestClient(app)
    from testsupport import register_and_login

    _, atoken = register_and_login(admin, "fin-admin@example.com")
    set_role("fin-admin@example.com", "ADMIN")
    # ADMIN requires MFA for capabilities; enable it in the test DB.
    connection = _db()
    try:
        connection.execute(
            "UPDATE users SET mfa_enabled = 1 WHERE email = 'fin-admin@example.com'"
        )
        connection.commit()
    finally:
        connection.close()

    payload = {"amount_cents": 3000, "idempotency_key": "manual-refund-0001", "reason": "Goodwill"}
    first = admin.post(f"{API}/admin/orders/{order['id']}/refund", json=payload, headers=csrf(atoken))
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "refunded"
    replay = admin.post(f"{API}/admin/orders/{order['id']}/refund", json=payload, headers=csrf(atoken))
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == first.json()["id"]
    assert fake_provider.refund_calls == 1

    mismatched_replay = admin.post(
        f"{API}/admin/orders/{order['id']}/refund",
        json={**payload, "amount_cents": 2500},
        headers=csrf(atoken),
    )
    assert mismatched_replay.status_code == 409, mismatched_replay.text
    assert mismatched_replay.json()["error"]["code"] == "idempotency_key_conflict"
    assert fake_provider.refund_calls == 1

    too_much = admin.post(
        f"{API}/admin/orders/{order['id']}/refund",
        json={"amount_cents": 999999, "idempotency_key": "manual-refund-0002", "reason": "Oops"},
        headers=csrf(atoken),
    )
    assert too_much.status_code == 409, too_much.text
    assert too_much.json()["error"]["code"] == "refund_exceeds_payment"


def test_full_manual_refund_never_reverses_more_than_original_commission(app, fake_provider) -> None:
    order, _seller, _st, _customer, _ctoken, _product = world(app)
    assert _pay(_customer, _ctoken, order["id"]).status_code == 200

    admin = TestClient(app)
    from testsupport import register_and_login

    _, atoken = register_and_login(admin, "full-refund-admin@example.com")
    set_role("full-refund-admin@example.com", "ADMIN")
    connection = _db()
    try:
        connection.execute("UPDATE users SET mfa_enabled = 1 WHERE email = ?", ("full-refund-admin@example.com",))
        connection.commit()
        commission = connection.execute(
            "SELECT commission_cents FROM suborders WHERE order_id = ?", (uuid.UUID(order["id"]).hex,)
        ).fetchone()[0]
    finally:
        connection.close()

    refunded = admin.post(
        f"{API}/admin/orders/{order['id']}/refund",
        json={"amount_cents": order["total_cents"], "idempotency_key": "full-refund-with-shipping-1", "reason": "Full order refund"},
        headers=csrf(atoken),
    )
    assert refunded.status_code == 200, refunded.text
    connection = _db()
    try:
        reversal = connection.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries "
            "WHERE order_id = ? AND entry_type = 'commission_reversal'",
            (uuid.UUID(order["id"]).hex,),
        ).fetchone()[0]
        sale_commission = connection.execute(
            "SELECT COALESCE(SUM(-amount_cents), 0) FROM ledger_entries "
            "WHERE order_id = ? AND entry_type = 'commission'",
            (uuid.UUID(order["id"]).hex,),
        ).fetchone()[0]
        order_status = connection.execute(
            "SELECT status FROM orders WHERE id = ?", (uuid.UUID(order["id"]).hex,)
        ).fetchone()[0]
        suborder_status = connection.execute(
            "SELECT status FROM suborders WHERE order_id = ?", (uuid.UUID(order["id"]).hex,)
        ).fetchone()[0]
        assert reversal <= commission
        assert reversal == sale_commission == commission
        assert order_status == "refunded"
        assert suborder_status == "refunded"
    finally:
        connection.close()


# --- Expiry -------------------------------------------------------------------


def test_expired_reservation_releases_stock_and_cancels_order(app, fake_provider) -> None:
    order, _seller, _st, customer, _ctoken, product = world(app)
    assert _stock(product["id"]) == 3

    async def run_expiry() -> int:
        from app.core.db import get_sessionmaker
        from app.modules.inventory.service import expire_due_reservations

        async with get_sessionmaker()() as session:
            released = await expire_due_reservations(session, now=utcnow() + timedelta(hours=2))
            await session.commit()
            return released

    released = asyncio.run(run_expiry())
    assert released == 1
    assert _stock(product["id"]) == 5

    fetched = customer.get(f"{API}/orders/{order['id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] == "cancelled"
    # Re-running expiry releases nothing more.
    assert asyncio.run(run_expiry()) == 0
    assert _stock(product["id"]) == 5


def test_paying_after_expiry_is_refused(app, fake_provider) -> None:
    order, _seller, _st, customer, ctoken, product = world(app)
    connection = _db()
    try:
        connection.execute(
            "UPDATE orders SET payment_expires_at = '2000-01-01 00:00:00' WHERE id = ?",
            (uuid.UUID(order["id"]).hex,),
        )
        connection.commit()
    finally:
        connection.close()
    refused = _pay(customer, ctoken, order["id"])
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "payment_expired"
    assert fake_provider.capture_calls == 0
    # The refused payment rolls back its own cancellation; the periodic
    # expiry job performs the release (covered by the expiry test above).
    assert _stock(product["id"]) == 3


# --- Security -----------------------------------------------------------------


def test_x_real_ip_is_ignored_from_untrusted_peers(client) -> None:
    """Spoofed X-Real-IP must not rotate the login rate-limit bucket."""
    from testsupport import register

    register(client, "victim@example.com")
    codes = []
    for index in range(7):
        response = client.post(
            f"{API}/auth/login",
            json={"email": "victim@example.com", "password": "WrongPassw0rd!"},
            headers={"X-Real-IP": f"198.51.100.{index}"},
        )
        codes.append(response.status_code)
    # 5 attempts allowed, then 429 — regardless of the spoofed header.
    assert codes[:5] == [401] * 5, codes
    assert codes[5] == 429, codes


def test_field_encryption_rotation_keeps_old_values_readable(monkeypatch) -> None:
    from app.core import field_encryption
    from app.core.config import Settings

    old_key = "4f" * 32
    new_key = "5a" * 32
    encrypted_old = field_encryption.encrypt_field("rotated-secret", old_key)
    assert encrypted_old is not None

    settings = Settings(
        environment="test",
        secret_key="test-secret-key-not-for-production",
        field_encryption_key=new_key,
        field_encryption_previous_keys=old_key,
    )
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)

    assert field_encryption.decrypt_field(encrypted_old) == "rotated-secret"
    assert field_encryption.needs_reencryption(encrypted_old) is True
    encrypted_new = field_encryption.encrypt_field("fresh-secret")
    assert encrypted_new is not None
    assert field_encryption.decrypt_field(encrypted_new) == "fresh-secret"
    assert field_encryption.needs_reencryption(encrypted_new) is False


def test_corrupt_image_upload_is_rejected(client) -> None:
    from testsupport import register_and_login

    _, token = register_and_login(client, "polyglot@example.com")
    # PNG magic bytes followed by a script payload: sniffing passes the
    # prefix check historically, but the bytes do not decode as an image.
    payload = b"\x89PNG\r\n\x1a\n" + b"<script>alert(1)</script>" + b"\x00" * 32
    response = client.post(
        f"{API}/media",
        files={"file": ("evil.png", payload, "image/png")},
        headers=csrf(token),
    )
    assert response.status_code == 422, response.text


def test_http_gateway_retries_transient_failures_with_same_key() -> None:
    import httpx
    from app.modules.orders.payments import HttpPaymentProvider

    seen_keys: list[str] = []
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        import json

        body = json.loads(request.content)
        seen_keys.append(body["idempotency_key"])
        if calls["count"] < 3:
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(200, json={"status": "captured", "charge_id": "ch_test_1"})

    async def run() -> PaymentResult:
        provider = HttpPaymentProvider(
            base_url="https://gateway.example.com",
            api_key="gw-test-key",
            backoff_base_seconds=0.0,
            transport=httpx.MockTransport(handler),
        )
        return await provider.capture(
            order_id=uuid.uuid4(), amount_cents=1000, currency="EGP", idempotency_key="order:abc:capture"
        )

    result = asyncio.run(run())
    assert result.status == "captured"
    assert result.provider_ref == "ch_test_1"
    assert calls["count"] == 3
    assert seen_keys == ["order:abc:capture"] * 3


def test_http_gateway_does_not_retry_permanent_decline() -> None:
    import httpx
    from app.modules.orders.payments import HttpPaymentProvider

    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(402, json={"status": "failed", "decline_code": "card_declined"})

    async def run() -> PaymentResult:
        provider = HttpPaymentProvider(
            base_url="https://gateway.example.com",
            api_key="gw-test-key",
            backoff_base_seconds=0.0,
            transport=httpx.MockTransport(handler),
        )
        return await provider.capture(
            order_id=uuid.uuid4(), amount_cents=1000, currency="EGP", idempotency_key="order:abc:capture"
        )

    result = asyncio.run(run())
    assert result.status == "failed"
    assert calls["count"] == 1


def test_settings_defaults_keep_reservation_window() -> None:
    settings = get_settings()
    assert settings.payment_reservation_ttl_minutes == 30
    assert orders_service.payment_idempotency_key(uuid.UUID(int=1)).startswith("order:")
