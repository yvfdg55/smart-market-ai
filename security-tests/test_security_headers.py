"""Baseline HTTP hardening: headers, request ids and host filtering."""

from __future__ import annotations


def test_security_headers_are_present(client) -> None:
    response = client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.headers["permissions-policy"]


def test_request_id_is_echoed(client) -> None:
    response = client.get("/health", headers={"X-Request-ID": "test-request-1"})
    assert response.headers["x-request-id"] == "test-request-1"


def test_request_id_is_generated_when_missing(client) -> None:
    response = client.get("/health")
    assert len(response.headers["x-request-id"]) == 32


def test_unknown_host_is_rejected(client) -> None:
    response = client.get("/health", headers={"Host": "evil.example.com"})
    assert response.status_code == 400
