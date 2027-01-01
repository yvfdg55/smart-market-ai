"""Operational closure: structured logging and local model registry verification."""

from __future__ import annotations

import json
import logging

import pyotp
from fastapi.testclient import TestClient

from testsupport import API, csrf, make_customer, register_and_login, set_role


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


def test_json_logging_carries_request_id_and_redacts_secrets() -> None:
    from app.core.logging import JsonFormatter, redact, reset_request_id, set_request_id

    token = set_request_id("req-123")
    try:
        record = logging.LogRecord(
            name="smart_market.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="request completed",
            args=(),
            exc_info=None,
        )
        record.event = "http_request"
        record.method = "POST"
        record.status = 201
        record.duration_ms = 12.5
        record.password = "super-secret-value"
        payload = json.loads(JsonFormatter().format(record))
        assert payload["request_id"] == "req-123"
        assert payload["event"] == "http_request"
        assert payload["method"] == "POST"
        assert payload["status"] == 201
        assert payload["level"] == "INFO"
        assert "ts" in payload and "logger" in payload and "message" in payload
        assert "super-secret-value" not in json.dumps(payload)
        assert payload["password"] == "[redacted]"
    finally:
        reset_request_id(token)

    cleaned = redact({"user": {"email": "a@b.c", "password_hash": "x", "csrf_token": "y"}, "items": [{"api_key": "z"}]})
    assert cleaned["user"]["email"] == "a@b.c"
    assert cleaned["user"]["password_hash"] == "[redacted]"
    assert cleaned["user"]["csrf_token"] == "[redacted]"
    assert cleaned["items"][0]["api_key"] == "[redacted]"


def test_local_models_registry_lists_only_offline_components(app) -> None:
    customer, ctoken = make_customer(app, "ops-cust@example.com")
    assert customer.get(f"{API}/admin/models").status_code == 403
    assert customer.post(f"{API}/admin/models/hash-ngram-384-v1/verify", headers=csrf(ctoken)).status_code == 403

    no_mfa = TestClient(app)
    _, _token = register_and_login(no_mfa, "ops-admin-nomfa@example.com", role="CUSTOMER")
    set_role("ops-admin-nomfa@example.com", "ADMIN")
    assert no_mfa.get(f"{API}/admin/models").status_code == 403

    admin, admin_token = _staff(app, "ops-admin@example.com", "ADMIN")
    response = admin.get(f"{API}/admin/models")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["offline_only"] is True
    assert body["external_dependencies"] == []
    assert len(body["models"]) == 6
    kinds = {model["kind"] for model in body["models"]}
    assert kinds == {"embedding", "vision", "forecast", "pricing", "fraud", "agents"}
    for model in body["models"]:
        assert model["offline"] is True
        assert model["status"] == "active"
        assert model["external_dependencies"] == []
        assert all(not artifact.startswith("http") for artifact in model["artifacts"])

    missing = admin.post(f"{API}/admin/models/does-not-exist/verify", headers=csrf(admin_token))
    assert missing.status_code == 404


def test_local_models_verify_offline_and_audit(app) -> None:
    admin, admin_token = _staff(app, "ops-verify@example.com", "ADMIN")
    for model_id in (
        "hash-ngram-384-v1",
        "visual-grid-v1",
        "weekday-blend-v1",
        "market-median-pricing-v1",
        "rules-fraud-v1",
        "deterministic-planner-v1",
    ):
        response = admin.post(f"{API}/admin/models/{model_id}/verify", headers=csrf(admin_token))
        assert response.status_code == 200, (model_id, response.text)
        body = response.json()
        assert body["model_id"] == model_id
        assert body["offline"] is True
        assert body["checks"], model_id
        assert all("ok" in check and "name" in check for check in body["checks"])
        assert body["ok"] is True, (model_id, body["checks"])

    assert admin.get(f"{API}/admin/models/hash-ngram-384-v1").status_code in {404, 405}
