"""Session security: cookie-only auth, CSRF, revocation, rotation, throttling."""

from __future__ import annotations

import pyotp
from fastapi.testclient import TestClient

from testsupport import (
    API,
    DEFAULT_PASSWORD,
    csrf,
    expire_session,
    login,
    register,
    register_and_login,
)


def test_unauthenticated_me_is_rejected(client) -> None:
    response = client.get(f"{API}/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_login_sets_httponly_cookie_and_returns_csrf(client) -> None:
    register(client, "sess1@example.com")
    response = login(client, "sess1@example.com")
    assert response.status_code == 200
    set_cookie = response.headers.get("set-cookie", "")
    assert "sma_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    body = response.json()
    assert body["user"]["email"] == "sess1@example.com"
    assert body["csrf_token"]
    assert "catalog.browse" in body["capabilities"]


def test_csrf_header_required_for_unsafe_methods(client) -> None:
    _, token = register_and_login(client, "sess2@example.com")
    missing = client.post(f"{API}/auth/logout")
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "csrf_invalid"

    wrong = client.post(f"{API}/auth/logout", headers={"X-CSRF-Token": "not-the-token"})
    assert wrong.status_code == 403

    ok = client.post(f"{API}/auth/logout", headers=csrf(token))
    assert ok.status_code == 200


def test_logout_revokes_the_session(client) -> None:
    _, token = register_and_login(client, "sess3@example.com")
    assert client.post(f"{API}/auth/logout", headers=csrf(token)).status_code == 200
    assert client.get(f"{API}/auth/me").status_code == 401


def test_password_change_rotates_session_and_revokes_others(app) -> None:
    first = TestClient(app)
    second = TestClient(app)
    register(first, "sess4@example.com")
    login_response = login(first, "sess4@example.com")
    first_token = login_response.json()["csrf_token"]
    assert login(second, "sess4@example.com").status_code == 200
    assert second.get(f"{API}/auth/me").status_code == 200

    changed = first.post(
        f"{API}/auth/password",
        json={
            "current_password": DEFAULT_PASSWORD,
            "new_password": "N3wStr0ngPassw0rd!",
        },
        headers=csrf(first_token),
    )
    assert changed.status_code == 200, changed.text
    new_token = changed.json()["csrf_token"]
    assert new_token != first_token

    # The other session is dead; the current one still works with its new CSRF token.
    assert second.get(f"{API}/auth/me").status_code == 401
    assert first.get(f"{API}/auth/me").status_code == 200
    assert first.post(f"{API}/auth/logout", headers=csrf(new_token)).status_code == 200

    # Old password no longer works, the new one does.
    assert login(TestClient(app), "sess4@example.com").status_code == 401
    assert (
        login(
            TestClient(app), "sess4@example.com", password="N3wStr0ngPassw0rd!"
        ).status_code
        == 200
    )


def test_session_list_and_revoke_own_session(client) -> None:
    _, token = register_and_login(client, "sess5@example.com")
    register(client, "sess5b@example.com")
    # second session for the same user on another client
    other = TestClient(client.app)
    assert login(other, "sess5@example.com").status_code == 200

    sessions = client.get(f"{API}/auth/sessions").json()
    assert len(sessions) == 2
    other_id = next(s["id"] for s in sessions if not s["current"])

    revoked = client.delete(f"{API}/auth/sessions/{other_id}", headers=csrf(token))
    assert revoked.status_code == 200
    assert other.get(f"{API}/auth/me").status_code == 401


def test_cannot_revoke_someone_elses_session(client, app) -> None:
    register_and_login(client, "victim@example.com")
    other = TestClient(app)
    login(other, "victim@example.com")
    victim_sessions = other.get(f"{API}/auth/sessions").json()
    victim_session_id = victim_sessions[0]["id"]

    attacker = TestClient(app)
    _, attacker_token = register_and_login(attacker, "attacker@example.com")
    response = attacker.delete(
        f"{API}/auth/sessions/{victim_session_id}",
        headers=csrf(attacker_token),
    )
    assert response.status_code == 404
    assert other.get(f"{API}/auth/me").status_code == 200


def test_expired_session_is_rejected(client) -> None:
    register_and_login(client, "sess6@example.com")
    assert client.get(f"{API}/auth/me").status_code == 200
    expire_session("sess6@example.com")
    assert client.get(f"{API}/auth/me").status_code == 401


def test_repeated_failed_logins_are_rate_limited(client) -> None:
    register(client, "sess7@example.com")
    for _ in range(5):
        response = login(client, "sess7@example.com", password="Wr0ngPassword!")
        assert response.status_code == 401
    blocked = login(client, "sess7@example.com", password="Wr0ngPassword!")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"


def test_weak_password_is_rejected(client) -> None:
    response = register(client, "weak@example.com", password="short")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "weak_password"


def test_mfa_rotation_requires_current_factor_and_keeps_it_until_confirmation(
    client,
) -> None:
    email = "mfa-rotation@example.com"
    _, token = register_and_login(client, email)
    enrollment = client.post(f"{API}/auth/mfa/enroll", headers=csrf(token))
    assert enrollment.status_code == 200, enrollment.text
    original_secret = enrollment.json()["secret"]
    activated = client.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(original_secret).now()},
        headers=csrf(token),
    )
    assert activated.status_code == 200, activated.text

    denied = client.post(f"{API}/auth/mfa/enroll", headers=csrf(token))
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "mfa_verification_required"

    rotation = client.post(
        f"{API}/auth/mfa/enroll",
        json={"current_code": pyotp.TOTP(original_secret).now()},
        headers=csrf(token),
    )
    assert rotation.status_code == 200, rotation.text
    replacement_secret = rotation.json()["secret"]
    assert replacement_secret != original_secret

    existing_factor_client = TestClient(client.app)
    challenge = login(existing_factor_client, email)
    assert challenge.status_code == 200 and challenge.json()["mfa_required"] is True
    old_factor_login = existing_factor_client.post(
        f"{API}/auth/login/mfa",
        json={
            "challenge": challenge.json()["challenge"],
            "code": pyotp.TOTP(original_secret).now(),
        },
    )
    assert old_factor_login.status_code == 200, old_factor_login.text

    completed = client.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(replacement_secret).now()},
        headers=csrf(token),
    )
    assert completed.status_code == 200, completed.text

    old_factor_client = TestClient(client.app)
    old_challenge = login(old_factor_client, email)
    assert old_challenge.status_code == 200
    rejected_old_factor = old_factor_client.post(
        f"{API}/auth/login/mfa",
        json={
            "challenge": old_challenge.json()["challenge"],
            "code": pyotp.TOTP(original_secret).now(),
        },
    )
    assert rejected_old_factor.status_code == 401

    new_factor_client = TestClient(client.app)
    new_challenge = login(new_factor_client, email)
    assert new_challenge.status_code == 200
    accepted_new_factor = new_factor_client.post(
        f"{API}/auth/login/mfa",
        json={
            "challenge": new_challenge.json()["challenge"],
            "code": pyotp.TOTP(replacement_secret).now(),
        },
    )
    assert accepted_new_factor.status_code == 200, accepted_new_factor.text
