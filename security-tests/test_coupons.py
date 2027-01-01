"""Coupons and promotions: server-side validation, limits, scoping, ledger effect."""

from __future__ import annotations

import os
import sqlite3
import uuid

import pyotp
from fastapi.testclient import TestClient

from testsupport import (
    API,
    create_product,
    csrf,
    make_customer,
    make_seller,
    register_and_login,
    set_role,
)

SHIPPING = {
    "name": "Customer Name",
    "phone": "+201000000000",
    "address": "12 Example Street",
    "city": "Cairo",
    "country": "EG",
}


def _staff(app, email: str, role: str) -> tuple[TestClient, str]:
    client = TestClient(app)
    _, token = register_and_login(client, email, role="CUSTOMER")
    set_role(email, role)
    enroll = client.post(f"{API}/auth/mfa/enroll", headers=csrf(token)).json()
    assert (
        client.post(
            f"{API}/auth/mfa/activate",
            json={"code": pyotp.TOTP(enroll["secret"]).now()},
            headers=csrf(token),
        ).status_code
        == 200
    )
    return client, token


def _checkout(customer, token: str, product_id: str, quantity: int = 1, coupon_code: str | None = None):
    assert (
        customer.post(
            f"{API}/cart/items",
            json={"product_id": product_id, "quantity": quantity},
            headers=csrf(token),
        ).status_code
        == 201
    )
    body = {"shipping": SHIPPING}
    if coupon_code is not None:
        body["coupon_code"] = coupon_code
    return customer.post(f"{API}/orders/checkout", json=body, headers=csrf(token))


def _clear_cart(customer, token: str) -> None:
    cart = customer.get(f"{API}/cart").json()
    for item in cart.get("items", []):
        customer.delete(f"{API}/cart/items/{item['id']}", headers=csrf(token))


def _db() -> sqlite3.Connection:
    path = os.environ["SMA_DATABASE_URL"].split("///", 1)[1]
    return sqlite3.connect(path, timeout=10)


def _admin_coupon(admin, token, **overrides) -> dict:
    payload = {
        "code": f"SAVE{overrides.pop('suffix', uuid.uuid4().hex[:6]).upper()}",
        "description_ar": "خصم تجريبي",
        "description_en": "Test coupon",
        "discount_type": "percent",
        "discount_value": 10,
        "currency": "EGP",
    }
    payload.update(overrides)
    response = admin.post(f"{API}/admin/coupons", json=payload, headers=csrf(token))
    return response


def test_percent_coupon_discounts_order_commission_and_ledger(app) -> None:
    seller, token, _ = make_seller(app, "cp-s@example.com", "cp-shop")
    product = create_product(seller, token, "cp-item", price_cents=5000, stock=10)
    customer, ctoken = make_customer(app, "cp-c@example.com")
    admin, admin_token = _staff(app, "cp-admin@example.com", "ADMIN")

    created = _admin_coupon(admin, admin_token, discount_type="percent", discount_value=10, max_discount_cents=1500)
    assert created.status_code == 201, created.text
    coupon = created.json()
    assert coupon["scope"] == "platform" and coupon["used_count"] == 0

    response = _checkout(customer, ctoken, product["id"], quantity=2, coupon_code=coupon["code"].lower())
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["subtotal_cents"] == 10000
    assert order["discount_cents"] == 1000
    assert order["total_cents"] == 10000 + order["shipping_cents"] - 1000
    assert order["coupon_code"] == coupon["code"]
    sub = order["suborders"][0]
    assert sub["discount_cents"] == 1000
    assert sub["total_cents"] == 10000 + sub["shipping_cents"] - 1000
    assert sub["commission_cents"] == (9000 * 500 + 5000) // 10000
    assert sub["seller_net_cents"] == sub["total_cents"] - sub["commission_cents"]

    connection = _db()
    try:
        redemption = connection.execute(
            "SELECT discount_cents, currency FROM coupon_redemptions WHERE order_id = ?",
            (uuid.UUID(order["id"]).hex,),
        ).fetchone()
        assert redemption == (1000, "EGP")
    finally:
        connection.close()

    paid = customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(ctoken))
    assert paid.status_code == 200, paid.text

    connection = _db()
    try:
        debit, credit = connection.execute(
            "SELECT "
            "COALESCE(SUM(CASE WHEN l.side = 'debit' THEN l.amount_cents ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN l.side = 'credit' THEN l.amount_cents ELSE 0 END), 0) "
            "FROM ledger_lines l JOIN ledger_transactions t ON t.id = l.transaction_id "
            "WHERE t.order_id = ?",
            (uuid.UUID(order["id"]).hex,),
        ).fetchone()
        assert debit == credit == order["total_cents"]
    finally:
        connection.close()

    listed = admin.get(f"{API}/admin/coupons")
    assert listed.status_code == 200
    used = next(item for item in listed.json()["coupons"] if item["code"] == coupon["code"])
    assert used["used_count"] == 1


def test_coupon_usage_limits_and_expiry(app) -> None:
    seller, token, _ = make_seller(app, "cp-lim-s@example.com", "cp-lim")
    product = create_product(seller, token, "cp-lim-item", price_cents=5000, stock=20)
    customer, ctoken = make_customer(app, "cp-lim-c@example.com")
    customer2, c2token = make_customer(app, "cp-lim-c2@example.com")
    admin, admin_token = _staff(app, "cp-lim-admin@example.com", "ADMIN")

    limited = _admin_coupon(admin, admin_token, code="ONEUSE", discount_type="fixed", discount_value=500, usage_limit_total=1).json()
    first = _checkout(customer, ctoken, product["id"], quantity=1, coupon_code=limited["code"])
    assert first.status_code == 201, first.text
    assert first.json()["discount_cents"] == 500
    second = _checkout(customer2, c2token, product["id"], quantity=1, coupon_code="ONEUSE")
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "coupon_exhausted"

    per_customer = _admin_coupon(
        admin, admin_token, code="PERSONE", discount_type="fixed", discount_value=250, usage_limit_per_customer=1
    ).json()
    assert _checkout(customer, ctoken, product["id"], quantity=1, coupon_code=per_customer["code"]).status_code == 201
    again = _checkout(customer, ctoken, product["id"], quantity=1, coupon_code="PERSONE")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "coupon_limit_reached"

    expired = _admin_coupon(
        admin,
        admin_token,
        code="OLD5",
        discount_type="fixed",
        discount_value=100,
        starts_at="2025-01-01T00:00:00Z",
        expires_at="2025-02-01T00:00:00Z",
    )
    assert expired.status_code == 201, expired.text
    rejected = _checkout(customer, ctoken, product["id"], quantity=1, coupon_code="OLD5")
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "coupon_invalid"

    deactivated = _admin_coupon(admin, admin_token, code="OFFNOW", discount_type="fixed", discount_value=100).json()
    off = admin.patch(
        f"{API}/admin/coupons/{deactivated['id']}", json={"is_active": False}, headers=csrf(admin_token)
    )
    assert off.status_code == 200 and off.json()["is_active"] is False
    assert _checkout(customer, ctoken, product["id"], quantity=1, coupon_code="OFFNOW").json()["error"]["code"] == "coupon_invalid"


def test_seller_coupon_is_store_scoped_and_isolated(app) -> None:
    seller_a, token_a, _ = make_seller(app, "cp-sc-a@example.com", "cp-sc-a")
    product_a = create_product(seller_a, token_a, "cp-sc-a-item", price_cents=4000, stock=5)
    seller_b, token_b, _ = make_seller(app, "cp-sc-b@example.com", "cp-sc-b")
    product_b = create_product(seller_b, token_b, "cp-sc-b-item", price_cents=4000, stock=5)
    customer, ctoken = make_customer(app, "cp-sc-c@example.com")

    created = seller_a.post(
        f"{API}/seller/coupons",
        json={"code": "SHOPA10", "discount_type": "percent", "discount_value": 10, "scope": "seller"},
        headers=csrf(token_a),
    )
    assert created.status_code == 201, created.text
    coupon = created.json()
    assert coupon["scope"] == "seller"
    assert coupon["store_id"] == str(uuid.UUID(product_a["store_id"]))

    cross = _checkout(customer, ctoken, product_b["id"], quantity=1, coupon_code="SHOPA10")
    assert cross.status_code == 409
    assert cross.json()["error"]["code"] == "coupon_not_applicable"

    ok = _checkout(customer, ctoken, product_a["id"], quantity=1, coupon_code="SHOPA10")
    assert ok.status_code == 201, ok.text
    assert ok.json()["discount_cents"] == 400

    b_list = seller_b.get(f"{API}/seller/coupons").json()["coupons"]
    assert all(item["code"] != "SHOPA10" for item in b_list)
    hidden = seller_b.patch(
        f"{API}/seller/coupons/{coupon['id']}", json={"is_active": False}, headers=csrf(token_b)
    )
    assert hidden.status_code == 404
    customer_create = customer.post(
        f"{API}/seller/coupons",
        json={"code": "NOPE", "discount_type": "fixed", "discount_value": 10},
        headers=csrf(ctoken),
    )
    assert customer_create.status_code == 403


def test_product_restricted_coupon_and_discount_refund_proportional(app) -> None:
    seller, token, _ = make_seller(app, "cp-res-s@example.com", "cp-res")
    target = create_product(seller, token, "cp-res-target", price_cents=3000, stock=5)
    other = create_product(seller, token, "cp-res-other", price_cents=8000, stock=5)
    customer, ctoken = make_customer(app, "cp-res-c@example.com")
    admin, admin_token = _staff(app, "cp-res-admin@example.com", "ADMIN")

    created = _admin_coupon(
        admin,
        admin_token,
        code="TARGET20",
        discount_type="percent",
        discount_value=20,
        product_ids=[target["id"]],
        min_order_cents=4000,
    ).json()
    wrong = _checkout(customer, ctoken, other["id"], quantity=2, coupon_code="TARGET20")
    assert wrong.status_code == 409
    assert wrong.json()["error"]["code"] == "coupon_not_applicable"
    _clear_cart(customer, ctoken)

    # Minimum order check: single low-priced target unit below min_order_cents -> rejected.
    below = _checkout(customer, ctoken, target["id"], quantity=1, coupon_code=created["code"])
    assert below.status_code == 409
    assert below.json()["error"]["code"] == "coupon_not_applicable"
    _clear_cart(customer, ctoken)
    response = _checkout(customer, ctoken, target["id"], quantity=2, coupon_code=created["code"])
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["subtotal_cents"] == 6000
    assert order["discount_cents"] == 1200
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(ctoken)).status_code == 200

    item = order["suborders"][0]["items"][0]
    requested = customer.post(
        f"{API}/orders/items/{item['id']}/returns", json={"reason": "Damaged"}, headers=csrf(ctoken)
    )
    assert requested.status_code == 201, requested.text
    approved = seller.patch(
        f"{API}/seller/returns/{requested.json()['id']}",
        json={"decision": "approve"},
        headers=csrf(token),
    )
    assert approved.status_code == 200, approved.text

    connection = _db()
    try:
        order_hex = uuid.UUID(order["id"]).hex
        rows = connection.execute(
            "SELECT t.kind, COALESCE(SUM(CASE WHEN l.side='debit' THEN l.amount_cents ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN l.side='credit' THEN l.amount_cents ELSE 0 END), 0) "
            "FROM ledger_transactions t JOIN ledger_lines l ON l.transaction_id = t.id "
            "WHERE t.order_id = ? GROUP BY t.kind ORDER BY t.kind",
            (order_hex,),
        ).fetchall()
        by_kind = {kind: (debit, credit) for kind, debit, credit in rows}
        assert by_kind["refund"][0] == by_kind["refund"][1]
        # Refund equals the discounted line total (6000 - 1200 = 4800), not the catalogue price.
        assert by_kind["refund"][0] == 4800
        refund_entry = connection.execute(
            "SELECT amount_cents FROM ledger_entries WHERE order_id = ? AND entry_type = 'refund'",
            (order_hex,),
        ).fetchone()[0]
        assert refund_entry == -4800
    finally:
        connection.close()


def test_coupon_admin_endpoints_require_admin_mfa(app) -> None:
    customer, ctoken = make_customer(app, "cp-auth-c@example.com")
    assert customer.get(f"{API}/admin/coupons").status_code == 403
    assert customer.post(
        f"{API}/admin/coupons",
        json={"code": "HACK", "discount_type": "fixed", "discount_value": 100},
        headers=csrf(ctoken),
    ).status_code == 403
    assert customer.get(f"{API}/seller/coupons").status_code == 403
