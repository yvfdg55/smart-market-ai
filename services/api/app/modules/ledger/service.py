"""Posting balanced double-entry journal transactions.

Accounts are created on first use. A transaction is rejected unless debit
and credit totals match and every amount is positive, so the ledger always
balances. Posted lines are never updated or deleted by the application; a
refund is posted as its own reversing entry.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.modules.ledger.models import LedgerAccount, LedgerLine, LedgerTransaction

PLATFORM_CASH = "platform:cash"
PLATFORM_COMMISSION = "platform:commission_revenue"


@dataclass(frozen=True)
class AccountSpec:
    code: str
    name: str
    account_type: str
    store_id: uuid.UUID | None = None


@dataclass(frozen=True)
class LineInput:
    account_code: str
    side: str  # debit | credit
    amount_cents: int


def seller_payable_code(store_id: uuid.UUID) -> str:
    return f"seller_payable:{store_id}"


def _account_spec(code: str, store_id: uuid.UUID | None) -> AccountSpec:
    if code == PLATFORM_CASH:
        return AccountSpec(code=code, name="Platform cash", account_type="asset")
    if code == PLATFORM_COMMISSION:
        return AccountSpec(code=code, name="Platform commission revenue", account_type="revenue")
    if code.startswith("seller_payable:"):
        raw_store = code.split(":", 1)[1]
        parsed = uuid.UUID(raw_store)
        if store_id is not None and parsed != store_id:
            raise ApiError(422, "invalid_ledger_account", "Seller payable account does not match the store")
        return AccountSpec(
            code=code,
            name="Seller payable",
            account_type="liability",
            store_id=parsed,
        )
    raise ApiError(422, "invalid_ledger_account", "Unknown ledger account code")


async def get_account(
    session: AsyncSession, *, code: str, currency: str, store_id: uuid.UUID | None = None
) -> LedgerAccount:
    spec = _account_spec(code, store_id)
    existing = (
        await session.execute(
            select(LedgerAccount).where(LedgerAccount.code == code, LedgerAccount.currency == currency)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    account = LedgerAccount(
        code=spec.code,
        currency=currency,
        name=spec.name,
        account_type=spec.account_type,
        store_id=spec.store_id,
    )
    session.add(account)
    await session.flush()
    return account


async def post_transaction(
    session: AsyncSession,
    *,
    kind: str,
    currency: str,
    lines: Sequence[LineInput],
    order_id: uuid.UUID | None = None,
    suborder_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    memo: str = "",
    idempotency_key: str | None = None,
) -> LedgerTransaction:
    """Post one balanced transaction; raises ``unbalanced_ledger`` otherwise."""
    if kind not in {"sale", "refund"}:
        raise ApiError(422, "invalid_ledger_kind", "Unknown ledger transaction kind")
    if not lines:
        raise ApiError(422, "unbalanced_ledger", "A ledger transaction needs at least one line")

    debit_total = 0
    credit_total = 0
    for line in lines:
        if line.side not in {"debit", "credit"}:
            raise ApiError(422, "invalid_ledger_line", "Line side must be debit or credit")
        if line.amount_cents <= 0:
            raise ApiError(422, "invalid_ledger_line", "Line amounts must be positive")
        if line.side == "debit":
            debit_total += line.amount_cents
        else:
            credit_total += line.amount_cents
    if debit_total != credit_total:
        raise ApiError(
            422,
            "unbalanced_ledger",
            f"Debit total {debit_total} does not match credit total {credit_total}",
        )

    if idempotency_key is not None:
        if not idempotency_key or len(idempotency_key) > 128:
            raise ApiError(422, "invalid_idempotency_key", "Ledger idempotency key must be 1-128 characters")
        existing = (
            await session.execute(
                select(LedgerTransaction).where(LedgerTransaction.idempotency_key == idempotency_key)
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing_lines = (
                await session.execute(
                    select(LedgerAccount.code, LedgerLine.side, LedgerLine.amount_cents)
                    .join(LedgerLine, LedgerLine.account_id == LedgerAccount.id)
                    .where(LedgerLine.transaction_id == existing.id)
                )
            ).all()
            expected_lines = sorted((line.account_code, line.side, line.amount_cents) for line in lines)
            if (
                existing.kind != kind
                or existing.currency != currency
                or existing.order_id != order_id
                or existing.suborder_id != suborder_id
                or existing.store_id != store_id
                or existing.memo != memo[:200]
                or sorted(existing_lines) != expected_lines
            ):
                raise ApiError(
                    409,
                    "ledger_idempotency_conflict",
                    "Ledger idempotency key was already used for a different transaction",
                )
            return existing

    transaction = LedgerTransaction(
        kind=kind,
        order_id=order_id,
        suborder_id=suborder_id,
        store_id=store_id,
        currency=currency,
        memo=memo[:200],
        idempotency_key=idempotency_key,
    )
    session.add(transaction)
    await session.flush()
    for line in lines:
        account = await get_account(session, code=line.account_code, currency=currency, store_id=store_id)
        session.add(
            LedgerLine(
                transaction_id=transaction.id,
                account_id=account.id,
                side=line.side,
                amount_cents=line.amount_cents,
            )
        )
    await session.flush()
    return transaction


def assert_balanced(lines: Sequence[tuple[str, int]]) -> None:
    """Pure helper used by tests and service: lines of (side, amount)."""
    debit = sum(amount for side, amount in lines if side == "debit")
    credit = sum(amount for side, amount in lines if side == "credit")
    if debit != credit:
        raise ValueError(f"unbalanced: debit={debit} credit={credit}")
