"""Account recovery, email verification, suspension and checkout idempotency."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pyotp
from fastapi.testclient import TestClient

from testsupport import (
    API,
    DEFAULT_PASSWORD,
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


def _mail_for(email: str) -> str:
    root = Path(os.environ["SMA_MAIL_DIR"])
    files = sorted(root.glob("*.eml"), key=lambda path: path.stat().st_mtime)
    for path in reversed(files):
        content = path.read_text(encoding="utf-8")
        if f"To: {email}" in content:
            return content
    raise AssertionError(f"no local mail found for {email}")


def _code_from(mail: str, label: str) -> str:
    match = re.search(rf"{label} code: (\S+)", mail)
    assert match, mail
    return match.group(1)


def _staff(app, email: str, role: str) -> tuple[TestClient, str, str]:
    client = TestClient(app)
    user, token = register_and_login(client, email, role="CUSTOMER")
    set_role(email, role)
    enroll = client.post(f"{API}/auth/mfa/enroll", headers=csrf(token)).json()
    assert client.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(enroll["secret"]).now()},
        headers=csrf(token),
    ).status_code == 200
    return client, token, user["id"]


def test_email_verification_flow(app) -> None:
    email = "verify-flow@example.com"
    client = TestClient(app)
    _, token = register_and_login(client, email)
    assert client.get(f"{API}/auth/me").json()["user"]["email_verified"] is False

    mail = _mail_for(email)
    assert "Verify your Smart Market AI email" in mail
    code = _code_from(mail, "Verification")

    verified = TestClient(app).post(f"{API}/auth/email/verify", json={"token": code})
    assert verified.status_code == 200, verified.text
    assert verified.json()["email_verified"] is True
    assert client.get(f"{API}/auth/me").json()["user"]["email_verified"] is True

    # Single use: replaying the same code fails.
    replay = TestClient(app).post(f"{API}/auth/email/verify", json={"token": code})
    assert replay.status_code == 400
    assert replay.json()["error"]["code"] == "invalid_token"

    assert TestClient(app).post(f"{API}/auth/email/verify", json={"token": "short"}).status_code == 422

    # Asking again for an already verified account says so without sending a new code.
    again = client.post(f"{API}/auth/email/verify/request", headers=csrf(token))
    assert again.status_code == 202
    assert again.json()["status"] == "already_verified"


def test_password_reset_flow_revokes_sessions_and_rejects_bad_tokens(app) -> None:
    email = "reset-flow@example.com"
    client, _token = make_customer(app, email)
    assert client.get(f"{API}/auth/me").status_code == 200

    anon = TestClient(app)
    known = anon.post(f"{API}/auth/password/reset/request", json={"email": email})
    unknown = anon.post(f"{API}/auth/password/reset/request", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()

    mail = _mail_for(email)
    assert "Reset your Smart Market AI password" in mail
    code = _code_from(mail, "Reset")

    # Weak password is rejected before the code is spent.
    weak = anon.post(f"{API}/auth/password/reset/confirm", json={"token": code, "new_password": "short"})
    assert weak.status_code == 422
    assert weak.json()["error"]["code"] == "weak_password"

    completed = anon.post(
        f"{API}/auth/password/reset/confirm",
        json={"token": code, "new_password": "NewStr0ngPassw0rd!"},
    )
    assert completed.status_code == 200, completed.text

    # The code is single-use and the old session is revoked.
    reuse = anon.post(
        f"{API}/auth/password/reset/confirm",
        json={"token": code, "new_password": "AnotherStr0ngPassw0rd!"},
    )
    assert reuse.status_code == 400
    assert reuse.json()["error"]["code"] == "invalid_token"
    assert client.get(f"{API}/auth/me").status_code == 401

    old_login = anon.post(f"{API}/auth/login", json={"email": email, "password": DEFAULT_PASSWORD})
    assert old_login.status_code == 401
    new_login = anon.post(f"{API}/auth/login", json={"email": email, "password": "NewStr0ngPassw0rd!"})
    assert new_login.status_code == 200, new_login.text


def test_account_suspension_blocks_login_and_revokes_sessions(app) -> None:
    customer, ctoken = make_customer(app, "suspend-cust@example.com")
    customer_user = customer.get(f"{API}/auth/me").json()["user"]
    admin, atoken, _ = _staff(app, "suspend-admin@example.com", "ADMIN")
    _other_admin, _, other_admin_id = _staff(app, "suspend-admin2@example.com", "ADMIN")
    support, support_token, _ = _staff(app, "suspend-support@example.com", "SUPPORT")

    assert customer.patch(
        f"{API}/admin/users/{customer_user['id']}/status",
        json={"is_active": False},
        headers=csrf(ctoken),
    ).status_code == 403
    assert support.patch(
        f"{API}/admin/users/{customer_user['id']}/status",
        json={"is_active": False},
        headers=csrf(support_token),
    ).status_code == 403

    suspended = admin.patch(
        f"{API}/admin/users/{customer_user['id']}/status",
        json={"is_active": False},
        headers=csrf(atoken),
    )
    assert suspended.status_code == 200, suspended.text
    assert suspended.json()["is_active"] is False

    # Existing session dies immediately and login is refused.
    assert customer.get(f"{API}/auth/me").status_code == 401
    blocked = TestClient(app).post(
        f"{API}/auth/login", json={"email": "suspend-cust@example.com", "password": DEFAULT_PASSWORD}
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "account_disabled"

    # An ordinary admin cannot suspend privileged accounts or themselves.
    privileged = admin.patch(
        f"{API}/admin/users/{other_admin_id}/status",
        json={"is_active": False},
        headers=csrf(atoken),
    )
    assert privileged.status_code == 403
    admin_me = admin.get(f"{API}/auth/me").json()["user"]
    self_target = admin.patch(
        f"{API}/admin/users/{admin_me['id']}/status",
        json={"is_active": False},
        headers=csrf(atoken),
    )
    assert self_target.status_code == 409

    # Reactivating restores access.
    restored = admin.patch(
        f"{API}/admin/users/{customer_user['id']}/status",
        json={"is_active": True},
        headers=csrf(atoken),
    )
    assert restored.status_code == 200
    assert TestClient(app).post(
        f"{API}/auth/login", json={"email": "suspend-cust@example.com", "password": DEFAULT_PASSWORD}
    ).status_code == 200


def test_checkout_idempotency_key_returns_same_order(app) -> None:
    seller, stoken, _ = make_seller(app, "idem-seller@example.com", "idem-shop")
    product = create_product(seller, stoken, "idem-item", price_cents=5000, stock=5)
    customer, ctoken = make_customer(app, "idem-cust@example.com")
    assert customer.post(
        f"{API}/cart/items", json={"product_id": product["id"], "quantity": 1}, headers=csrf(ctoken)
    ).status_code == 201

    key = "checkout-key-0001"
    first = customer.post(
        f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers={**csrf(ctoken), "Idempotency-Key": key}
    )
    assert first.status_code == 201, first.text
    order = first.json()

    # Replaying with the same key and payload returns the same order even though
    # the cart is now empty (no duplicate order, no empty_cart error).
    replay = customer.post(
        f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers={**csrf(ctoken), "Idempotency-Key": key}
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == order["id"]
    assert len(customer.get(f"{API}/orders").json()) == 1

    # Reusing the key with a different payload is refused.
    changed = dict(SHIPPING, address="99 Other Street")
    conflict = customer.post(
        f"{API}/orders/checkout", json={"shipping": changed}, headers={**csrf(ctoken), "Idempotency-Key": key}
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_key_reused"

    # Keys are scoped per customer: another customer may use the same value.
    other, otoken = make_customer(app, "idem-cust2@example.com")
    assert other.post(
        f"{API}/cart/items", json={"product_id": product["id"], "quantity": 1}, headers=csrf(otoken)
    ).status_code == 201
    other_order = other.post(
        f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers={**csrf(otoken), "Idempotency-Key": key}
    )
    assert other_order.status_code == 201
    assert other_order.json()["id"] != order["id"]

    assert other.post(
        f"{API}/cart/items", json={"product_id": product["id"], "quantity": 1}, headers=csrf(otoken)
    ).status_code == 201
    bad_key = other.post(
        f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers={**csrf(otoken), "Idempotency-Key": "short"}
    )
    assert bad_key.status_code == 422
