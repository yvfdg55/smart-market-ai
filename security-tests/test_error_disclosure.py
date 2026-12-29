"""Error responses must never disclose internals."""

from __future__ import annotations

LEAK_MARKERS = ("traceback", "sqlalchemy", "file \"", "venv", "site-packages", "error at line")


def test_not_found_uses_the_standard_envelope(client) -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "not_found"
    assert body["error"]["request_id"]


def test_not_found_body_leaks_no_internals(client) -> None:
    response = client.get("/does-not-exist")
    lowered = response.text.lower()
    for marker in LEAK_MARKERS:
        assert marker not in lowered


def test_method_not_allowed_is_handled(client) -> None:
    response = client.post("/health")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
