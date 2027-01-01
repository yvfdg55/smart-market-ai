"""Payment provider abstraction.

A real gateway would be an external dependency at run time, so the local
simulator is the default until a provider is chosen. Any other provider
implements the same Protocol and is selected with ``SMA_PAYMENT_PROVIDER``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from app.core.config import get_settings
from app.core.errors import ApiError


@dataclass(slots=True)
class PaymentResult:
    status: str  # "captured" | "failed"
    provider_ref: str


class PaymentProvider(Protocol):
    name: str

    async def capture(self, *, order_id: uuid.UUID, amount_cents: int, currency: str) -> PaymentResult: ...


class LocalSimulatorProvider:
    """Deterministic local provider: captures immediately, no network call."""

    name = "local_simulator"

    async def capture(self, *, order_id: uuid.UUID, amount_cents: int, currency: str) -> PaymentResult:
        if amount_cents <= 0:
            raise ApiError(422, "invalid_amount", "Order total must be positive")
        return PaymentResult(
            status="captured",
            provider_ref=f"sim-{order_id.hex[:20]}-{uuid.uuid4().hex[:8]}",
        )


def get_provider() -> PaymentProvider:
    settings = get_settings()
    if settings.payment_provider == "local_simulator":
        if settings.is_production:
            raise ApiError(503, "payment_unavailable", "The local payment simulator is disabled in production")
        return LocalSimulatorProvider()
    raise ApiError(503, "payment_unavailable", "The configured payment provider is not available")
