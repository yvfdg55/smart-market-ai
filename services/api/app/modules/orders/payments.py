"""Payment provider abstraction.

A real gateway is reached over HTTPS through :class:`HttpPaymentProvider`:
the capture and refund calls carry the local order/refund id as the
provider-side idempotency key, transient failures (network errors, 5xx and
429) are retried with exponential backoff, and permanent rejections are
never retried. The local simulator stays available for development and
tests only; it is disabled in production, and production refuses to start
without a configured gateway (see ``Settings``).

The provider protocol is intentionally small::

    capture(order_id, amount_cents, currency, idempotency_key) -> PaymentResult
    refund(payment_ref, amount_cents, currency, idempotency_key) -> RefundResult

``idempotency_key`` is stable across retries of the same logical operation,
so a gateway that honours provider-side idempotency can never double-charge
or double-refund even if a response is lost in transit.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import get_settings
from app.core.errors import ApiError

logger = logging.getLogger("smart_market.payments")

# Statuses a provider may report for a capture attempt.
CAPTURED = "captured"
FAILED = "failed"
REQUIRES_ACTION = "requires_action"

# Transient HTTP statuses worth retrying (rate limiting and server errors).
RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})


@dataclass(slots=True)
class PaymentResult:
    status: str  # captured | failed | requires_action
    provider_ref: str
    decline_code: str | None = None


@dataclass(slots=True)
class RefundResult:
    status: str  # refunded | failed
    provider_ref: str
    decline_code: str | None = None


class PaymentProvider(Protocol):
    name: str

    async def capture(
        self, *, order_id: uuid.UUID, amount_cents: int, currency: str, idempotency_key: str
    ) -> PaymentResult: ...

    async def refund(
        self, *, payment_ref: str, amount_cents: int, currency: str, idempotency_key: str
    ) -> RefundResult: ...


class LocalSimulatorProvider:
    """Deterministic local provider: captures immediately, no network call.

    Development/test only. ``get_provider`` refuses to hand it out in
    production, and ``Settings`` refuses to boot production with it.
    """

    name = "local_simulator"

    async def capture(
        self, *, order_id: uuid.UUID, amount_cents: int, currency: str, idempotency_key: str
    ) -> PaymentResult:
        if amount_cents <= 0:
            raise ApiError(422, "invalid_amount", "Order total must be positive")
        return PaymentResult(
            status=CAPTURED,
            provider_ref=f"sim-{order_id.hex[:20]}-{uuid.uuid4().hex[:8]}",
        )

    async def refund(
        self, *, payment_ref: str, amount_cents: int, currency: str, idempotency_key: str
    ) -> RefundResult:
        if amount_cents <= 0:
            raise ApiError(422, "invalid_amount", "Refund amount must be positive")
        return RefundResult(status="refunded", provider_ref=f"sim-refund-{uuid.uuid4().hex[:20]}")


class HttpPaymentProvider:
    """HTTPS gateway client speaking a small JSON protocol.

    Endpoints (relative to ``SMA_PAYMENT_GATEWAY_BASE_URL``):

    - ``POST /charges`` -- body ``{order_id, amount_cents, currency,
      idempotency_key}``; expects ``{status, charge_id, decline_code?}``
      with status ``captured`` / ``failed`` / ``requires_action``.
    - ``POST /refunds`` -- body ``{charge_id, amount_cents, currency,
      idempotency_key}``; expects ``{status, refund_id, decline_code?}``
      with status ``refunded`` / ``failed``.

    Authentication is a bearer API key sent over HTTPS only. The base URL
    must be https in production (enforced by ``Settings``).
    """

    name = "http_gateway"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 10.0,
        max_attempts: int = 3,
        backoff_base_seconds: float = 0.25,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._max_attempts = max(1, max_attempts)
        self._backoff_base = backoff_base_seconds
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(self._timeout),
            headers={"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"},
            transport=self._transport,
        )

    async def _post(self, path: str, payload: dict[str, object]) -> httpx.Response:
        """POST with bounded retries on transient failures only."""
        last_error: Exception | None = None
        async with self._client() as client:
            for attempt in range(1, self._max_attempts + 1):
                try:
                    response = await client.post(path, json=payload)
                except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as exc:
                    last_error = exc
                    if attempt < self._max_attempts:
                        await asyncio.sleep(self._backoff_base * (2 ** (attempt - 1)))
                        continue
                    raise ApiError(
                        503, "payment_unavailable", "The payment gateway could not be reached"
                    ) from exc
                if response.status_code in RETRYABLE_STATUS_CODES and attempt < self._max_attempts:
                    await asyncio.sleep(self._backoff_base * (2 ** (attempt - 1)))
                    continue
                return response
        raise ApiError(503, "payment_unavailable", "The payment gateway could not be reached") from last_error

    @staticmethod
    def _json_object(response: httpx.Response) -> dict[str, object]:
        try:
            body = response.json()
        except ValueError as exc:
            raise ApiError(502, "payment_gateway_error", "The payment gateway returned an invalid response") from exc
        if not isinstance(body, dict):
            raise ApiError(502, "payment_gateway_error", "The payment gateway returned an invalid response")
        return body

    async def capture(
        self, *, order_id: uuid.UUID, amount_cents: int, currency: str, idempotency_key: str
    ) -> PaymentResult:
        if amount_cents <= 0:
            raise ApiError(422, "invalid_amount", "Order total must be positive")
        response = await self._post(
            "/charges",
            {
                "order_id": str(order_id),
                "amount_cents": amount_cents,
                "currency": currency,
                "idempotency_key": idempotency_key,
            },
        )
        if response.status_code in RETRYABLE_STATUS_CODES:
            raise ApiError(503, "payment_unavailable", "The payment gateway is temporarily unavailable")
        body = self._json_object(response)
        status = str(body.get("status", "")).lower()
        provider_ref = str(body.get("charge_id") or body.get("provider_ref") or "")
        decline_code = body.get("decline_code")
        if response.status_code >= 400 or status not in {CAPTURED, FAILED, REQUIRES_ACTION}:
            return PaymentResult(status=FAILED, provider_ref=provider_ref, decline_code=str(decline_code or "declined"))
        if status == CAPTURED and not provider_ref.strip():
            raise ApiError(502, "payment_gateway_error", "The payment gateway returned no charge reference")
        return PaymentResult(
            status=status,
            provider_ref=provider_ref,
            decline_code=str(decline_code) if decline_code else None,
        )

    async def refund(
        self, *, payment_ref: str, amount_cents: int, currency: str, idempotency_key: str
    ) -> RefundResult:
        if amount_cents <= 0:
            raise ApiError(422, "invalid_amount", "Refund amount must be positive")
        response = await self._post(
            "/refunds",
            {
                "charge_id": payment_ref,
                "amount_cents": amount_cents,
                "currency": currency,
                "idempotency_key": idempotency_key,
            },
        )
        if response.status_code in RETRYABLE_STATUS_CODES:
            raise ApiError(503, "payment_unavailable", "The payment gateway is temporarily unavailable")
        body = self._json_object(response)
        status = str(body.get("status", "")).lower()
        provider_ref = str(body.get("refund_id") or body.get("provider_ref") or "")
        decline_code = body.get("decline_code")
        if response.status_code >= 400 or status != "refunded":
            return RefundResult(
                status="failed", provider_ref=provider_ref, decline_code=str(decline_code or "declined")
            )
        if not provider_ref.strip():
            raise ApiError(502, "payment_gateway_error", "The payment gateway returned no refund reference")
        return RefundResult(status="refunded", provider_ref=provider_ref)


def build_http_provider(settings: object) -> HttpPaymentProvider:
    return HttpPaymentProvider(
        base_url=settings.payment_gateway_base_url or "",
        api_key=settings.payment_gateway_api_key or "",
        timeout_seconds=settings.payment_gateway_timeout_seconds,
        max_attempts=settings.payment_max_attempts,
        backoff_base_seconds=settings.payment_retry_backoff_seconds,
    )


def get_provider() -> PaymentProvider:
    settings = get_settings()
    if settings.payment_provider == "http_gateway":
        if not settings.payment_gateway_base_url or not settings.payment_gateway_api_key:
            raise ApiError(503, "payment_unavailable", "The configured payment provider is not available")
        return build_http_provider(settings)
    if settings.payment_provider == "local_simulator":
        if settings.is_production:
            raise ApiError(503, "payment_unavailable", "The local payment simulator is disabled in production")
        return LocalSimulatorProvider()
    raise ApiError(503, "payment_unavailable", "The configured payment provider is not available")
