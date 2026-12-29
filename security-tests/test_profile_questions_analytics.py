"""Profile editing, product questions and seller analytics: scoped to their owner."""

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


def _super_admin(app, email: str) -> tuple[TestClient, str]:
    client = TestClient(app)
    _, token = register_and_login(client, email, role="CUSTOMER")
    set_role(email, "SUPER_ADMIN")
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


def test_profile_update_changes_only_the_callers_account(app) -> None:
    alice, atoken = make_customer(app, "pf-alice@example.com")
    bob, btoken = make_customer(app, "pf-bob@example.com")

    updated = alice.patch(
        f"{API}/auth/me",
        json={"full_name": "Alice  Hassan", "phone": "+20 100 555 0101"},
        headers=csrf(atoken),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["full_name"] == "Alice Hassan"
    assert updated.json()["phone"] == "+20 100 555 0101"
    assert updated.json()["email"] == "pf-alice@example.com"

    assert bob.get(f"{API}/auth/me").json()["user"]["full_name"] == "Test User"
    assert bob.get(f"{API}/auth/me").json()["user"]["phone"] is None
    bob_update = bob.patch(f"{API}/auth/me", json={"phone": "+201119999999"}, headers=csrf(btoken))
    assert bob_update.status_code == 200
    assert alice.get(f"{API}/auth/me").json()["user"]["phone"] == "+20 100 555 0101"

    # CSRF and validation still apply to the profile endpoint.
    no_csrf = alice.patch(f"{API}/auth/me", json={"full_name": "No Header"})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "csrf_invalid"
    bad_phone = alice.patch(f"{API}/auth/me", json={"phone": "abc"}, headers=csrf(atoken))
    assert bad_phone.status_code == 422
    short_name = alice.patch(f"{API}/auth/me", json={"full_name": "A"}, headers=csrf(atoken))
    assert short_name.status_code == 422
    # A caller cannot change the role or the email through the profile endpoint.
    attempt = alice.patch(
        f"{API}/auth/me",
        json={"full_name": "Alice Hassan", "role": "ADMIN", "email": "root@example.com"},
        headers=csrf(atoken),
    )
    assert attempt.status_code == 200
    me = alice.get(f"{API}/auth/me").json()
    assert me["user"]["role"] == "CUSTOMER"
    assert me["user"]["email"] == "pf-alice@example.com"


def test_question_is_answered_only_by_its_own_store(app) -> None:
    seller_a, token_a, _ = make_seller(app, "qa-a@example.com", "qa-shop-a")
    seller_b, token_b, _ = make_seller(app, "qa-b@example.com", "qa-shop-b")
    product_a = create_product(seller_a, token_a, "qa-item-a", price_cents=4000, stock=5)

    customer, ctoken = make_customer(app, "qa-cust@example.com")
    anon = TestClient(app)

    asked = customer.post(
        f"{API}/catalog/products/{product_a['id']}/questions",
        json={"body": "Is this available in blue?"},
        headers=csrf(ctoken),
    )
    assert asked.status_code == 201, asked.text
    question_id = asked.json()["id"]

    # Unanswered questions are not public, and one pending question per product is the limit.
    assert anon.get(f"{API}/catalog/products/{product_a['id']}/questions").json() == []
    duplicate = customer.post(
        f"{API}/catalog/products/{product_a['id']}/questions",
        json={"body": "Same question again please"},
        headers=csrf(ctoken),
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "question_pending"

    # Another store sees none of it and cannot answer it.
    assert seller_b.get(f"{API}/seller/questions").json() == []
    hijack = seller_b.post(
        f"{API}/seller/questions/{question_id}/answer",
        json={"body": "Attempted answer from the wrong store"},
        headers=csrf(token_b),
    )
    assert hijack.status_code == 404

    # A support agent cannot ask as a customer, and a customer cannot answer.
    support, stoken = make_customer(app, "qa-support@example.com")
    set_role("qa-support@example.com", "SUPPORT")
    enroll = support.post(f"{API}/auth/mfa/enroll", headers=csrf(stoken)).json()
    support.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(enroll["secret"]).now()},
        headers=csrf(stoken),
    )
    assert support.post(
        f"{API}/catalog/products/{product_a['id']}/questions",
        json={"body": "Support asking a question"},
        headers=csrf(stoken),
    ).status_code == 403
    assert customer.post(
        f"{API}/seller/questions/{question_id}/answer",
        json={"body": "Customer answering"},
        headers=csrf(ctoken),
    ).status_code == 403

    assert [q["id"] for q in seller_a.get(f"{API}/seller/questions").json()] == [question_id]
    answered = seller_a.post(
        f"{API}/seller/questions/{question_id}/answer",
        json={"body": "Yes, it is available in blue."},
        headers=csrf(token_a),
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["answer"]["body"] == "Yes, it is available in blue."
    again = seller_a.post(
        f"{API}/seller/questions/{question_id}/answer",
        json={"body": "A second answer"},
        headers=csrf(token_a),
    )
    assert again.status_code == 409

    public = anon.get(f"{API}/catalog/products/{product_a['id']}/questions").json()
    assert len(public) == 1
    assert public[0]["body"] == "Is this available in blue?"
    assert public[0]["author"] == "Test"
    assert public[0]["answer"]["body"] == "Yes, it is available in blue."


def test_seller_analytics_is_scoped_to_own_store(app) -> None:
    seller_a, token_a, _ = make_seller(app, "an-a@example.com", "an-shop-a")
    seller_b, _token_b, _ = make_seller(app, "an-b@example.com", "an-shop-b")
    product_a = create_product(seller_a, token_a, "an-item", price_cents=10000, stock=5)

    customer, ctoken = make_customer(app, "an-cust@example.com")
    _paid_order_for(customer, ctoken, product_a["id"], quantity=2)

    suborder = seller_a.get(f"{API}/seller/suborders").json()[0]
    analytics = seller_a.get(f"{API}/seller/analytics?days=30")
    assert analytics.status_code == 200, analytics.text
    body = analytics.json()
    assert body["orders_count"] == 1
    assert body["gross_sales_cents"] == suborder["subtotal_cents"] + suborder["shipping_cents"]
    assert body["commission_cents"] == suborder["commission_cents"]
    assert body["refunds_cents"] == 0
    assert body["net_revenue_cents"] == suborder["seller_net_cents"]
    assert body["top_products"][0]["quantity"] == 2
    assert body["top_products"][0]["revenue_cents"] == 20000
    assert len(body["series"]) == body["days"]
    assert sum(point["gross_cents"] for point in body["series"]) == body["gross_sales_cents"]
    assert sum(point["orders"] for point in body["series"]) == 1

    assert seller_b.get(f"{API}/seller/suborders").json() == []
    other = seller_b.get(f"{API}/seller/analytics").json()
    assert other["orders_count"] == 0
    assert other["gross_sales_cents"] == 0
    assert other["net_revenue_cents"] == 0
    assert other["top_products"] == []

    assert customer.get(f"{API}/seller/analytics").status_code == 403
    assert TestClient(app).get(f"{API}/seller/analytics").status_code == 401


def test_admin_refunds_requires_mfa_and_lists_return_requests(app) -> None:
    seller, stoken, _ = make_seller(app, "rf-seller@example.com", "rf-shop")
    product = create_product(seller, stoken, "rf-item", price_cents=5000, stock=3)
    customer, ctoken = make_customer(app, "rf-cust@example.com")
    order = _paid_order_for(customer, ctoken, product["id"])
    suborder_id = order["suborders"][0]["id"]
    item_id = order["suborders"][0]["items"][0]["id"]
    assert (
        seller.patch(
            f"{API}/seller/suborders/{suborder_id}/ship",
            json={"tracking_code": "TRK-1"},
            headers=csrf(stoken),
        ).status_code
        == 200
    )
    returned = customer.post(
        f"{API}/orders/items/{item_id}/returns",
        json={"reason": "Damaged on arrival"},
        headers=csrf(ctoken),
    )
    assert returned.status_code == 201, returned.text

    admin, _atoken = _super_admin(app, "rf-admin@example.com")
    listed = admin.get(f"{API}/admin/refunds")
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["order_id"] == order["id"]
    assert rows[0]["status"] == "requested"

    assert customer.get(f"{API}/admin/refunds").status_code == 403
