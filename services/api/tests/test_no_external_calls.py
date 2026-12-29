"""Phase 0 gate: the API must not reach the network while serving a request."""

from __future__ import annotations

import re
import socket
from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parents[1] / "app"

# Hosts that are part of the local compose stack. Anything else is external.
LOCAL_HOSTS = {"localhost", "127.0.0.1", "db", "cache", "api", "gateway", "prometheus", "grafana"}
URL_PATTERN = re.compile(r"https?://([A-Za-z0-9.\-]+)")


def test_no_external_urls_in_api_source() -> None:
    offenders: list[str] = []
    for path in APP_ROOT.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for match in URL_PATTERN.finditer(text):
            if match.group(1).lower() not in LOCAL_HOSTS:
                offenders.append(f"{path.relative_to(APP_ROOT)}: {match.group(0)}")
    assert not offenders, f"external URLs found in API source: {offenders}"


@pytest.fixture()
def blocked_sockets(monkeypatch: pytest.MonkeyPatch):
    allowed = {"127.0.0.1", "::1"}
    real_connect = socket.socket.connect

    def guarded_connect(self: socket.socket, address):  # type: ignore[no-untyped-def]
        host = address[0] if isinstance(address, tuple) else address
        if host not in allowed:
            raise AssertionError(f"outbound network call blocked: {address!r}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    yield


def test_requests_do_not_touch_the_network(client, blocked_sockets) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/health/ready").status_code == 200
    assert client.get("/missing-route").status_code == 404
