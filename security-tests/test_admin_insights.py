"""Admin reports and security summary, seller suborder detail, and own reviews."""

from __future__ import annotations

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
    activated = client.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(enroll["secret"]).now()},
        headers=csrf(token),
    )
    assert activated.status_code == 200
    return client, token


def _paid_order_for(customer, token: str, product_id: str, quantity: int = 1) -> dict:
    added = customer.post(
        f"{API}/cart/items",
        json={"product_id": product_id, "quantity": quantity},
        headers=csrf(token),
    )
    assert added.status_code == 201, added.text
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(token)).json()
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(token)).status_code == 200
    return order


def test_admin_reports_and_security_are_capability_and_mfa_gated(app) -> None:
    seller, stoken, _ = make_seller(app, "rp-seller@example.com", "rp-shop")
    product = create_product(seller, stoken, "rp-item", price_cents=8000, stock=5)
    customer, ctoken = make_customer(app, "rp-cust@example.com")
    order = _paid_order_for(customer, ctoken, product["id"], quantity=2)
    suborder = order["suborders"][0]

    assert TestClient(app).get(f"{API}/admin/reports").status_code == 401
    for client, token in (
        (customer, ctoken),
        (seller, stoken),
    ):
        assert client.get(f"{API}/admin/reports").status_code == 403
        assert client.get(f"{API}/admin/security").status_code == 403

    admin, _ = _staff(app, "rp-admin@example.com", "ADMIN")
    report = admin.get(f"{API}/admin/reports?days=30")
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["orders_count"] == 1
    assert body["gross_sales_cents"] == suborder["subtotal_cents"] + suborder["shipping_cents"]
    assert body["commission_cents"] == suborder["commission_cents"]
    assert body["platform_revenue_cents"] == suborder["commission_cents"]
    assert body["refunds_cents"] == 0
    assert body["users_count"] >= 3
    assert body["stores_count"] >= 1
    assert body["products_count"] >= 1
    assert len(body["series"]) == 30
    assert sum(point["orders"] for point in body["series"]) == 1
    assert sum(point["gross_cents"] for point in body["series"]) == body["gross_sales_cents"]

    # A failed sign-in shows up in the security summary; privileged accounts track MFA coverage.
    assert TestClient(app).post(
        f"{API}/auth/login", json={"email": "rp-cust@example.com", "password": "WrongPassw0rd!"}
    ).status_code == 401
    security = admin.get(f"{API}/admin/security")
    assert security.status_code == 200, security.text
    summary = security.json()
    assert summary["active_sessions"] >= 1
    assert summary["failed_logins_24h"] >= 1
    assert summary["privileged_accounts"] >= 1
    assert summary["privileged_mfa_enabled"] >= 1
    assert any(event["action"] == "auth.login_failed" for event in summary["recent_events"])

    support, _ = _staff(app, "rp-support@example.com", "SUPPORT")
    assert support.get(f"{API}/admin/reports").status_code == 403
    assert support.get(f"{API}/admin/security").status_code == 403


def test_seller_suborder_detail_is_scoped_to_its_store(app) -> None:
    seller_a, token_a, _ = make_seller(app, "sd-a@example.com", "sd-shop-a")
    seller_b, _token_b, _ = make_seller(app, "sd-b@example.com", "sd-shop-b")
    product_a = create_product(seller_a, token_a, "sd-item", price_cents=5000, stock=3)
    customer, ctoken = make_customer(app, "sd-cust@example.com")
    order = _paid_order_for(customer, ctoken, product_a["id"])
    suborder_id = order["suborders"][0]["id"]

    detail = seller_a.get(f"{API}/seller/suborders/{suborder_id}")
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["id"] == suborder_id
    assert len(payload["items"]) == 1
    assert payload["items"][0]["name_en"] == "Item sd-item"

    # Another seller cannot read it: indistinguishable from a missing suborder.
    assert seller_b.get(f"{API}/seller/suborders/{suborder_id}").status_code == 404
    assert seller_b.get(f"{API}/seller/suborders/00000000-0000-0000-0000-000000000000").status_code == 404
    assert customer.get(f"{API}/seller/suborders/{suborder_id}").status_code == 403
    assert TestClient(app).get(f"{API}/seller/suborders/{suborder_id}").status_code == 401


def test_my_reviews_lists_only_the_callers_reviews(app) -> None:
    seller, stoken, _ = make_seller(app, "mr-seller@example.com", "mr-shop")
    product = create_product(seller, stoken, "mr-item", price_cents=3000, stock=5)
    alice, atoken = make_customer(app, "mr-alice@example.com")
    bob, _btoken = make_customer(app, "mr-bob@example.com")
    _paid_order_for(alice, atoken, product["id"])

    created = alice.post(
        f"{API}/catalog/products/{product['id']}/reviews",
        json={"rating": 4, "comment": "Solid quality"},
        headers=csrf(atoken),
    )
    assert created.status_code == 201, created.text

    mine = alice.get(f"{API}/reviews/mine")
    assert mine.status_code == 200, mine.text
    rows = mine.json()
    assert len(rows) == 1
    assert rows[0]["rating"] == 4
    assert rows[0]["product_name_en"] == "Item mr-item"

    assert bob.get(f"{API}/reviews/mine").json() == []
    assert seller.get(f"{API}/reviews/mine").status_code == 403
    assert TestClient(app).get(f"{API}/reviews/mine").status_code == 401
