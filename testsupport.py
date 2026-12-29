"""Small helpers shared by the API tests and the security tests."""

from __future__ import annotations

import os
import sqlite3

from fastapi.testclient import TestClient

API = "/api/v1"
DEFAULT_PASSWORD = "Str0ngPassw0rd!"


def register(
    client: TestClient,
    email: str,
    *,
    password: str = DEFAULT_PASSWORD,
    full_name: str = "Test User",
    role: str = "CUSTOMER",
):
    return client.post(
        f"{API}/auth/register",
        json={"email": email, "password": password, "full_name": full_name, "role": role},
    )


def login(client: TestClient, email: str, *, password: str = DEFAULT_PASSWORD):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def register_and_login(
    client: TestClient,
    email: str,
    *,
    role: str = "CUSTOMER",
    password: str = DEFAULT_PASSWORD,
) -> tuple[dict, str]:
    """Create an account, sign in, and return (user, csrf_token)."""
    created = register(client, email, password=password, role=role)
    assert created.status_code == 201, created.text
    response = login(client, email, password=password)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["csrf_token"], payload
    return payload["user"], payload["csrf_token"]


def csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token}


def _sqlite_path() -> str:
    return os.environ["SMA_DATABASE_URL"].split("///", 1)[1]


def set_role(email: str, role: str) -> None:
    """Promote an account directly in the test database (tests only)."""
    connection = sqlite3.connect(_sqlite_path())
    try:
        connection.execute("UPDATE users SET role = ? WHERE email = ?", (role, email))
        connection.commit()
    finally:
        connection.close()


def expire_session(email: str) -> None:
    """Force every session of a user into the past (tests only)."""
    connection = sqlite3.connect(_sqlite_path())
    try:
        connection.execute(
            "UPDATE user_sessions SET expires_at = '2000-01-01 00:00:00' "
            "WHERE user_id = (SELECT id FROM users WHERE email = ?)",
            (email,),
        )
        connection.commit()
    finally:
        connection.close()


def set_mfa_enabled(email: str, enabled: bool) -> None:
    connection = sqlite3.connect(_sqlite_path())
    try:
        connection.execute("UPDATE users SET mfa_enabled = ? WHERE email = ?", (int(enabled), email))
        connection.commit()
    finally:
        connection.close()


def make_customer(app, email: str):
    """A signed-in customer client."""
    customer = TestClient(app)
    _, token = register_and_login(customer, email, role="CUSTOMER")
    return customer, token


def make_seller(app, email: str, slug: str):
    """A seller with one store: returns (client, csrf_token, store_id)."""
    seller = TestClient(app)
    _, token = register_and_login(seller, email, role="SELLER")
    created = seller.post(
        f"{API}/seller/store",
        json={"name": f"Shop {slug}", "slug": slug},
        headers=csrf(token),
    )
    assert created.status_code == 201, created.text
    return seller, token, created.json()["id"]


def create_product(
    seller,
    token: str,
    slug: str,
    price_cents: int,
    stock: int = 5,
    status: str = "published",
    *,
    name_ar: str | None = None,
    name_en: str | None = None,
    description_ar: str = "",
    description_en: str = "",
):
    response = seller.post(
        f"{API}/seller/products",
        json={
            "slug": slug,
            "name_ar": name_ar or f"منتج {slug}",
            "name_en": name_en or f"Item {slug}",
            "description_ar": description_ar,
            "description_en": description_en,
            "price_cents": price_cents,
            "stock_quantity": stock,
            "status": status,
        },
        headers=csrf(token),
    )
    assert response.status_code == 201, response.text
    return response.json()
