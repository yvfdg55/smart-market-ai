"""Identity API: registration, login, /me, store scoping."""

from __future__ import annotations

from testsupport import API, csrf, login, register, register_and_login


def test_register_login_and_me_flow(client) -> None:
    created = register(client, "flow@example.com", full_name="Flow  Tester")
    assert created.status_code == 201
    body = created.json()
    assert body["email"] == "flow@example.com"
    assert body["full_name"] == "Flow Tester"
    assert body["role"] == "CUSTOMER"
    assert "password" not in body

    response = login(client, "flow@example.com")
    assert response.status_code == 200
    payload = response.json()
    assert payload["user"]["email"] == "flow@example.com"
    assert "catalog.browse" in payload["capabilities"]

    me = client.get(f"{API}/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "flow@example.com"
    assert me.json()["store_id"] is None


def test_duplicate_email_is_a_conflict(client) -> None:
    register(client, "dupe@example.com")
    again = register(client, "DUPE@example.com")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "email_taken"


def test_wrong_password_is_generic_unauthorized(client) -> None:
    register(client, "wrong@example.com")
    response = login(client, "wrong@example.com", password="BadPassword1")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"

    unknown = login(client, "nobody@example.com", password="BadPassword1")
    assert unknown.status_code == 401
    assert unknown.json()["error"]["code"] == "invalid_credentials"


def test_register_rejects_elevated_role_choice(client) -> None:
    response = register(client, "elev@example.com", role="ADMIN")
    assert response.status_code == 422


def test_seller_store_creation_scopes_me_to_store(client) -> None:
    _, token = register_and_login(client, "me-seller@example.com", role="SELLER")
    created = client.post(
        f"{API}/seller/store",
        json={"name": "My Shop", "slug": "my-shop", "description": "Hello"},
        headers=csrf(token),
    )
    assert created.status_code == 201
    me = client.get(f"{API}/auth/me").json()
    assert me["store_id"] == created.json()["id"]
    assert "seller.store.write" in me["capabilities"]
