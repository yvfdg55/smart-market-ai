"""Provider refunds: real money movement with idempotency and caps.

A refund is created ``pending`` with a unique idempotency key derived from
its logical operation, sent to the provider, and only marked ``refunded``
when the provider confirms. Re-running the same operation (retry after a
crash, double click, redelivered job) finds the existing row and replays
the provider call with the same key instead of refunding twice.

Caps are enforced against the captured payment: the sum of confirmed
refunds plus the new amount may never exceed the captured amount.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.modules.orders.models import Payment, Refund
from app.modules.orders.payments import get_provider


def refund_idempotency_key(return_request_id: uuid.UUID) -> str:
    return f"return:{return_request_id}"


def manual_refund_idempotency_key(payment_id: uuid.UUID, amount_cents: int, sequence: int) -> str:
    return f"manual:{payment_id}:{amount_cents}:{sequence}"


async def _confirmed_refunded_total(session: AsyncSession, payment_id: uuid.UUID) -> int:
    total = (
        await session.execute(
            select(func.coalesce(func.sum(Refund.amount_cents), 0)).where(
                Refund.payment_id == payment_id, Refund.status == "refunded"
            )
        )
    ).scalar_one()
    return int(total)


async def captured_payment_for_order(session: AsyncSession, order_id: uuid.UUID) -> Payment:
    """Return the captured payment for an order, locked for refund accounting."""
    payment = (
        await session.execute(
            select(Payment)
            .where(Payment.order_id == order_id, Payment.status.in_(["captured", "partially_refunded"]))
            .order_by(Payment.captured_at.desc())
            .with_for_update()
        )
    ).scalars().first()
    if payment is None:
        raise ApiError(409, "payment_not_captured", "This order has no captured payment to refund")
    return payment


async def execute_refund(
    session: AsyncSession,
    *,
    payment: Payment,
    order_id: uuid.UUID,
    amount_cents: int,
    currency: str,
    idempotency_key: str,
    suborder_id: uuid.UUID | None = None,
    return_request_id: uuid.UUID | None = None,
) -> Refund:
    """Run (or replay) one provider refund. Ledger posting is the caller's job,
    and must only happen when the returned refund is ``refunded`` and was not
    already posted (see ``just_refunded`` usage in the orders service)."""
    if amount_cents <= 0:
        raise ApiError(422, "invalid_amount", "Refund amount must be positive")
    existing = (
        await session.execute(select(Refund).where(Refund.idempotency_key == idempotency_key))
    ).scalar_one_or_none()
    if existing is not None:
        if (
            existing.payment_id != payment.id
            or existing.order_id != order_id
            or existing.suborder_id != suborder_id
            or existing.return_request_id != return_request_id
            or existing.amount_cents != amount_cents
            or existing.currency != currency
        ):
            raise ApiError(409, "idempotency_key_conflict", "This refund key is already bound to another operation")
        if existing.status == "refunded":
            return existing
        refund = existing
        refund.attempts += 1
    else:
        already = await _confirmed_refunded_total(session, payment.id)
        # Pending refunds for other operations also reserve headroom.
        pending = int(
            (
                await session.execute(
                    select(func.coalesce(func.sum(Refund.amount_cents), 0)).where(
                        Refund.payment_id == payment.id, Refund.status == "pending"
                    )
                )
            ).scalar_one()
            or 0
        )
        if already + pending + amount_cents > payment.amount_cents:
            raise ApiError(409, "refund_exceeds_payment", "Refund exceeds the captured payment amount")
        provider = get_provider()
        refund = Refund(
            payment_id=payment.id,
            order_id=order_id,
            suborder_id=suborder_id,
            return_request_id=return_request_id,
            amount_cents=amount_cents,
            currency=currency,
            status="pending",
            provider=provider.name,
            idempotency_key=idempotency_key,
            attempts=1,
        )
        session.add(refund)
        await session.flush()

    if not payment.provider_ref:
        raise ApiError(409, "payment_not_captured", "This order has no captured payment to refund")
    provider = get_provider()
    result = await provider.refund(
        payment_ref=payment.provider_ref,
        amount_cents=refund.amount_cents,
        currency=currency,
        idempotency_key=idempotency_key,
    )
    refund.provider = provider.name
    refund.provider_ref = result.provider_ref or refund.provider_ref
    refund.decline_code = result.decline_code
    if result.status == "refunded":
        from app.core.timeutil import utcnow

        refund.status = "refunded"
        refund.refunded_at = utcnow()
        already = await _confirmed_refunded_total(session, payment.id)
        payment.refunded_cents = already
        payment.status = "refunded" if already >= payment.amount_cents else "partially_refunded"
    else:
        refund.status = "failed"
    await session.flush()
    return refund
