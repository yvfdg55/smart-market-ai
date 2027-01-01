"""HttpPaymentProvider resilience: retries, idempotency keys, bad payloads.

These tests drive the real provider code through an in-memory httpx
transport (no network). They pin the behaviours the production payment
path depends on:

- transient failures (5xx / connect errors) are retried with the *same*
  idempotency key, so a gateway honouring provider-side idempotency can
  never double-charge or double-refund;
- permanent declines are never retried;
- a malformed gateway response is a 502 ``payment_gateway_error`` and is
  never mistaken for a captured payment;
- exhausted retries surface as 503 ``payment_unavailable``.
"""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from app.core.errors import ApiError
from app.modules.orders.payments import HttpPaymentProvider


class _ScriptedTransport(httpx.AsyncBaseTransport):
    """Plays back a scripted sequence of responses/exceptions, recording keys."""

    def __init__(self, script: list[object]) -> None:
        self._script = list(script)
        self.keys: list[str] = []
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        payload = json.loads(request.content or b"{}")
        self.keys.append(str(payload.get("idempotency_key", "")))
        step = self._script.pop(0) if self._script else httpx.Response(500, json={"error": "unscripted"})
        if isinstance(step, BaseException):
            raise step
        return step  # type: ignore[return-value]


def _provider(transport: _ScriptedTransport) -> HttpPaymentProvider:
    return HttpPaymentProvider(
        base_url="https://gateway.example.com",
        api_key="test-key",
        transport=transport,
        backoff_base_seconds=0.0,
    )


@pytest.mark.asyncio
async def test_capture_retries_transient_failures_with_same_idempotency_key() -> None:
    transport = _ScriptedTransport(
        [
            httpx.Response(503, json={"error": "down"}),
            httpx.ConnectError("connection refused"),
            httpx.Response(200, json={"status": "captured", "charge_id": "ch_1"}),
        ]
    )
    provider = _provider(transport)
    result = await provider.capture(
        order_id=uuid.uuid4(), amount_cents=10000, currency="EGP", idempotency_key="order-42"
    )
    assert result.status == "captured"
    assert result.provider_ref == "ch_1"
    assert transport.calls == 3
    assert transport.keys == ["order-42", "order-42", "order-42"]


@pytest.mark.asyncio
async def test_permanent_decline_is_never_retried() -> None:
    transport = _ScriptedTransport(
        [httpx.Response(402, json={"status": "failed", "decline_code": "card_declined"})]
    )
    provider = _provider(transport)
    result = await provider.capture(
        order_id=uuid.uuid4(), amount_cents=500, currency="EGP", idempotency_key="order-43"
    )
    assert result.status == "failed"
    assert result.decline_code == "card_declined"
    assert transport.calls == 1


@pytest.mark.asyncio
async def test_malformed_gateway_body_is_a_502_never_a_capture() -> None:
    transport = _ScriptedTransport(
        [httpx.Response(200, content=b"not-json", headers={"Content-Type": "application/json"})]
    )
    provider = _provider(transport)
    with pytest.raises(ApiError) as excinfo:
        await provider.capture(
            order_id=uuid.uuid4(), amount_cents=500, currency="EGP", idempotency_key="order-44"
        )
    assert excinfo.value.status_code == 502
    assert excinfo.value.code == "payment_gateway_error"


@pytest.mark.parametrize(
    "body",
    [
        {"status": "captured"},
        {"status": "captured", "charge_id": ""},
        {"status": "captured", "provider_ref": "   "},
    ],
)
@pytest.mark.asyncio
async def test_capture_requires_nonempty_provider_reference(body: dict[str, str]) -> None:
    provider = _provider(_ScriptedTransport([httpx.Response(200, json=body)]))
    with pytest.raises(ApiError) as excinfo:
        await provider.capture(
            order_id=uuid.uuid4(), amount_cents=500, currency="EGP", idempotency_key="order-no-ref"
        )
    assert excinfo.value.status_code == 502
    assert excinfo.value.code == "payment_gateway_error"


@pytest.mark.asyncio
async def test_exhausted_retries_surface_as_503_unavailable() -> None:
    transport = _ScriptedTransport(
        [
            httpx.Response(503, json={"error": "down"}),
            httpx.Response(500, json={"error": "down"}),
            httpx.Response(502, json={"error": "down"}),
        ]
    )
    provider = _provider(transport)
    with pytest.raises(ApiError) as excinfo:
        await provider.capture(
            order_id=uuid.uuid4(), amount_cents=500, currency="EGP", idempotency_key="order-45"
        )
    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "payment_unavailable"
    assert transport.calls == 3
    assert transport.keys == ["order-45"] * 3


@pytest.mark.asyncio
async def test_refund_retries_with_same_key_and_reports_refunded() -> None:
    transport = _ScriptedTransport(
        [
            httpx.ConnectError("connection reset"),
            httpx.Response(200, json={"status": "refunded", "refund_id": "re_1"}),
        ]
    )
    provider = _provider(transport)
    result = await provider.refund(
        payment_ref="ch_1", amount_cents=2500, currency="EGP", idempotency_key="refund-9"
    )
    assert result.status == "refunded"
    assert result.provider_ref == "re_1"
    assert transport.keys == ["refund-9", "refund-9"]


@pytest.mark.parametrize(
    "body",
    [
        {"status": "refunded"},
        {"status": "refunded", "refund_id": ""},
        {"status": "refunded", "provider_ref": "   "},
    ],
)
@pytest.mark.asyncio
async def test_refund_success_requires_nonempty_provider_reference(body: dict[str, str]) -> None:
    provider = _provider(_ScriptedTransport([httpx.Response(200, json=body)]))
    with pytest.raises(ApiError) as excinfo:
        await provider.refund(
            payment_ref="ch_1", amount_cents=2500, currency="EGP", idempotency_key="refund-no-ref"
        )
    assert excinfo.value.status_code == 502
    assert excinfo.value.code == "payment_gateway_error"
