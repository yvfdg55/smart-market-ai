"""Role isolation: a role only does what its capabilities allow.

Covers: customer vs seller, seller vs admin, admin without MFA, admin vs
super-admin, support limits. Every check is made against the real endpoints.
"""

from __future__ import annotations

import pyotp

from testsupport import API, csrf, register_and_login, set_role


def _enable_mfa(client, csrf_token: str) -> None:
    enroll = client.post(f"{API}/auth/mfa/enroll", headers=csrf(csrf_token))
    assert enroll.status_code == 200, enroll.text
    secret = enroll.json()["secret"]
    activated = client.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(secret).now()},
        headers=csrf(csrf_token),
    )
    assert activated.status_code == 200, activated.text


def test_customer_cannot_use_seller_endpoints(client) -> None:
    _, token = register_and_login(client, "cust1@example.com", role="CUSTOMER")
    assert client.get(f"{API}/seller/store").status_code == 403
    created = client.post(
        f"{API}/seller/store",
        json={"name": "Shop", "slug": "shop-one"},
        headers=csrf(token),
    )
    assert created.status_code == 403
    assert created.json()["error"]["code"] == "forbidden"


def test_seller_cannot_use_admin_endpoints(client) -> None:
    register_and_login(client, "seller1@example.com", role="SELLER")
    assert client.get(f"{API}/admin/users").status_code == 403
    assert client.get(f"{API}/admin/audit").status_code == 403
    assert client.get(f"{API}/admin/stores").status_code == 403
    # A seller also cannot reach the seller-only capability through its own role.
    assert client.get(f"{API}/seller/store").status_code == 404  # has no store yet, not a 403


def test_admin_without_mfa_is_refused_admin_capabilities(client) -> None:
    register_and_login(client, "admin0@example.com", role="CUSTOMER")
    set_role("admin0@example.com", "ADMIN")
    response = client.get(f"{API}/admin/users")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "mfa_required"


def test_admin_with_mfa_can_read_users_and_audit(client) -> None:
    _, token = register_and_login(client, "admin1@example.com", role="CUSTOMER")
    set_role("admin1@example.com", "ADMIN")
    _enable_mfa(client, token)

    users = client.get(f"{API}/admin/users")
    assert users.status_code == 200
    emails = {user["email"] for user in users.json()}
    assert "admin1@example.com" in emails

    audit = client.get(f"{API}/admin/audit")
    assert audit.status_code == 200
    assert audit.json()


def test_admin_cannot_assign_roles(client, app) -> None:
    from fastapi.testclient import TestClient

    admin = TestClient(app)
    _, token = register_and_login(admin, "admin2@example.com", role="CUSTOMER")
    set_role("admin2@example.com", "ADMIN")
    _enable_mfa(admin, token)

    other = TestClient(app)
    register_and_login(other, "promote-me@example.com")
    users = admin.get(f"{API}/admin/users").json()
    target_id = next(user["id"] for user in users if user["email"] == "promote-me@example.com")

    response = admin.patch(
        f"{API}/admin/users/{target_id}/role",
        json={"role": "ADMIN"},
        headers=csrf(token),
    )
    assert response.status_code == 403


def test_super_admin_can_assign_role_but_not_their_own(app) -> None:
    from fastapi.testclient import TestClient

    root_client = TestClient(app)
    _, token = register_and_login(root_client, "root@example.com", role="CUSTOMER")
    set_role("root@example.com", "SUPER_ADMIN")
    _enable_mfa(root_client, token)

    other = TestClient(app)
    register_and_login(other, "target@example.com")
    users = root_client.get(f"{API}/admin/users").json()
    target_id = next(user["id"] for user in users if user["email"] == "target@example.com")
    root_id = next(user["id"] for user in users if user["email"] == "root@example.com")

    promoted = root_client.patch(
        f"{API}/admin/users/{target_id}/role",
        json={"role": "SUPPORT"},
        headers=csrf(token),
    )
    assert promoted.status_code == 200
    assert promoted.json()["role"] == "SUPPORT"

    self_change = root_client.patch(
        f"{API}/admin/users/{root_id}/role",
        json={"role": "ADMIN"},
        headers=csrf(token),
    )
    assert self_change.status_code == 409


def test_support_cannot_read_audit_or_users(client) -> None:
    _, token = register_and_login(client, "support1@example.com", role="CUSTOMER")
    set_role("support1@example.com", "SUPPORT")
    _enable_mfa(client, token)

    assert client.get(f"{API}/admin/audit").status_code == 403
    assert client.get(f"{API}/admin/users").status_code == 403


def test_customer_cannot_read_admin_routes_by_path(client) -> None:
    register_and_login(client, "cust2@example.com")
    for path in ("/admin/users", "/admin/stores", "/admin/audit", "/seller/store"):
        assert client.get(f"{API}{path}").status_code == 403
