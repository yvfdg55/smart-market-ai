"""Tenant isolation at the API level: a seller only ever touches their own store.

(The database-level Row-Level Security check lives in test_rls_postgres.py.)
"""

from __future__ import annotations

import pyotp

from testsupport import API, csrf, register_and_login, set_role


def test_seller_only_sees_their_own_store(client, app) -> None:
    from fastapi.testclient import TestClient

    seller_a = TestClient(app)
    _, token_a = register_and_login(seller_a, "ten-a@example.com", role="SELLER")
    created = seller_a.post(
        f"{API}/seller/store",
        json={"name": "Alpha Shop", "slug": "alpha-shop"},
        headers=csrf(token_a),
    )
    assert created.status_code == 201, created.text
    store_a_id = created.json()["id"]

    seller_b = TestClient(app)
    _, token_b = register_and_login(seller_b, "ten-b@example.com", role="SELLER")

    # B has no store of its own, and cannot see or edit A's store through any route.
    assert seller_b.get(f"{API}/seller/store").status_code == 404
    assert (
        seller_b.patch(
            f"{API}/seller/store",
            json={"name": "Hijacked"},
            headers=csrf(token_b),
        ).status_code
        == 404
    )

    # B creates its own store; A's store is untouched and still not visible to B.
    created_b = seller_b.post(
        f"{API}/seller/store",
        json={"name": "Beta Shop", "slug": "beta-shop"},
        headers=csrf(token_b),
    )
    assert created_b.status_code == 201
    assert seller_b.get(f"{API}/seller/store").json()["id"] == created_b.json()["id"]
    assert seller_a.get(f"{API}/seller/store").json()["id"] == store_a_id

    # A second store for the same seller is refused.
    duplicate = seller_a.post(
        f"{API}/seller/store",
        json={"name": "Second", "slug": "alpha-two"},
        headers=csrf(token_a),
    )
    assert duplicate.status_code == 409

    # An administrator (with MFA) sees both stores.
    admin = TestClient(app)
    _, admin_token = register_and_login(admin, "ten-admin@example.com", role="CUSTOMER")
    set_role("ten-admin@example.com", "ADMIN")
    enroll = admin.post(f"{API}/auth/mfa/enroll", headers=csrf(admin_token))
    secret = enroll.json()["secret"]
    admin.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(secret).now()},
        headers=csrf(admin_token),
    )
    stores = admin.get(f"{API}/admin/stores").json()
    slugs = {store["slug"] for store in stores}
    assert {"alpha-shop", "beta-shop"} <= slugs


def test_admin_store_list_is_capability_protected(client, app) -> None:
    from fastapi.testclient import TestClient

    customer = TestClient(app)
    register_and_login(customer, "ten-c@example.com")
    assert customer.get(f"{API}/admin/stores").status_code == 403
