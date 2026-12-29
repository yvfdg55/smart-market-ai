"""Platform settings, product moderation, and store reviews."""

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


def test_settings_change_needs_super_admin_and_applies_to_new_checkouts(app) -> None:
    admin, atoken = _staff(app, "st-admin@example.com", "ADMIN")
    root, rtoken = _staff(app, "st-root@example.com", "SUPER_ADMIN")
    customer, ctoken = make_customer(app, "st-cust@example.com")

    assert customer.get(f"{API}/admin/settings").status_code == 403
    assert TestClient(app).get(f"{API}/admin/settings").status_code == 401

    current = admin.get(f"{API}/admin/settings")
    assert current.status_code == 200, current.text
    assert current.json()["commission_rate_bps"] == 500

    # A regular admin can read settings but cannot change them.
    refused = admin.patch(
        f"{API}/admin/settings", json={"commission_rate_bps": 900}, headers=csrf(atoken)
    )
    assert refused.status_code == 403
    assert admin.get(f"{API}/admin/settings").json()["commission_rate_bps"] == 500

    assert root.patch(
        f"{API}/admin/settings", json={"commission_rate_bps": 20000}, headers=csrf(rtoken)
    ).status_code == 422
    updated = root.patch(
        f"{API}/admin/settings", json={"commission_rate_bps": 1000}, headers=csrf(rtoken)
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["commission_rate_bps"] == 1000
    assert root.get(f"{API}/admin/settings").json()["commission_rate_bps"] == 1000

    # The next checkout uses the new rate and records it on the suborder.
    seller, stoken, _ = make_seller(app, "st-seller@example.com", "st-shop")
    product = create_product(seller, stoken, "st-item", price_cents=10000, stock=5)
    assert customer.post(
        f"{API}/cart/items", json={"product_id": product["id"], "quantity": 1}, headers=csrf(ctoken)
    ).status_code == 201
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).json()
    suborder = order["suborders"][0]
    assert suborder["commission_rate_bps"] == 1000
    assert suborder["commission_cents"] == 1000
    assert suborder["seller_net_cents"] == suborder["subtotal_cents"] + suborder["shipping_cents"] - 1000

    audit = root.get(f"{API}/admin/audit?limit=50").json()
    assert any(event["action"] == "admin.settings_updated" for event in audit)


def test_admin_product_moderation_and_store_reviews(app) -> None:
    seller, stoken, _ = make_seller(app, "pm-seller@example.com", "pm-shop")
    seller_b, _stoken_b, _ = make_seller(app, "pm-seller-b@example.com", "pm-shop-b")
    live = create_product(seller, stoken, "pm-live", price_cents=4000, stock=3, status="published")
    draft = create_product(seller, stoken, "pm-draft", price_cents=2500, stock=1, status="draft")

    customer, ctoken = make_customer(app, "pm-cust@example.com")
    assert customer.get(f"{API}/admin/products").status_code == 403

    admin, atoken = _staff(app, "pm-admin@example.com", "ADMIN")
    listed = admin.get(f"{API}/admin/products")
    assert listed.status_code == 200, listed.text
    assert {item["id"] for item in listed.json()} >= {live["id"], draft["id"]}
    drafts = admin.get(f"{API}/admin/products?status=draft").json()
    assert [item["id"] for item in drafts] == [draft["id"]]

    archived = admin.patch(
        f"{API}/admin/products/{live['id']}/status", json={"status": "archived"}, headers=csrf(atoken)
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "archived"
    assert TestClient(app).get(f"{API}/catalog/products/{live['id']}").status_code == 404

    published = admin.patch(
        f"{API}/admin/products/{draft['id']}/status", json={"status": "published"}, headers=csrf(atoken)
    )
    assert published.status_code == 200
    assert TestClient(app).get(f"{API}/catalog/products/{draft['id']}").status_code == 200

    assert admin.patch(
        f"{API}/admin/products/00000000-0000-0000-0000-000000000000/status",
        json={"status": "archived"},
        headers=csrf(atoken),
    ).status_code == 404
    audit = admin.get(f"{API}/admin/audit?limit=50").json()
    assert sum(1 for event in audit if event["action"] == "admin.product_status_changed") >= 2

    # Store reviews: the seller sees reviews of their own products only.
    assert customer.post(
        f"{API}/cart/items", json={"product_id": draft["id"], "quantity": 1}, headers=csrf(ctoken)
    ).status_code == 201
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).json()
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(ctoken)).status_code == 200
    assert customer.post(
        f"{API}/catalog/products/{draft['id']}/reviews",
        json={"rating": 5, "comment": "Great item"},
        headers=csrf(ctoken),
    ).status_code == 201

    reviews = seller.get(f"{API}/seller/reviews")
    assert reviews.status_code == 200, reviews.text
    rows = reviews.json()
    assert len(rows) == 1
    assert rows[0]["product_name_en"] == "Item pm-draft"
    assert rows[0]["rating"] == 5

    assert seller_b.get(f"{API}/seller/reviews").json() == []
    assert customer.get(f"{API}/seller/reviews").status_code == 403
    assert TestClient(app).get(f"{API}/seller/reviews").status_code == 401
