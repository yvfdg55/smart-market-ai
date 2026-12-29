"""Health, readiness and metrics behaviour."""

from __future__ import annotations


def test_liveness_returns_ok(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"]


def test_readiness_reports_components(client) -> None:
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["components"]["database"] is True
    # Caching is disabled in the test environment, so the component is not probed.
    assert body["components"]["cache"] is None


def test_metrics_endpoint_exposes_counters(client) -> None:
    client.get("/health")
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "http_requests_total" in response.text
