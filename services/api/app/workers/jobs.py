"""Database jobs executed by background workers (pure async, testable directly)."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import ensure_utc, utcnow
from app.modules.ai.service import reindex_all_products, upsert_product_embedding
from app.modules.catalog.models import Product
from app.modules.identity.models import AuthToken
from app.modules.orders.models import IdempotencyRecord

logger = logging.getLogger("smart_market.worker")

TOKEN_RETENTION_AFTER_EXPIRY = timedelta(days=1)
IDEMPOTENCY_RETENTION = timedelta(hours=24)


async def index_product_job(session: AsyncSession, product_id: uuid.UUID) -> int:
    """Upsert the embedding for one product; idempotent and safe to retry."""
    product = await session.get(Product, product_id)
    if product is None:
        logger.warning("index_product: product %s no longer exists", product_id)
        return 0
    await upsert_product_embedding(session, product)
    return 1


async def reindex_products_job(session: AsyncSession) -> int:
    return await reindex_all_products(session)


async def cleanup_expired_tokens_job(session: AsyncSession) -> int:
    cutoff = utcnow() - TOKEN_RETENTION_AFTER_EXPIRY
    rows = (await session.execute(select(AuthToken.id, AuthToken.expires_at))).all()
    stale = [row[0] for row in rows if ensure_utc(row[1]) < cutoff]
    if stale:
        await session.execute(delete(AuthToken).where(AuthToken.id.in_(stale)))
    return len(stale)


async def cleanup_expired_idempotency_keys_job(session: AsyncSession) -> int:
    cutoff = utcnow() - IDEMPOTENCY_RETENTION
    rows = (await session.execute(select(IdempotencyRecord.id, IdempotencyRecord.created_at))).all()
    stale = [row[0] for row in rows if ensure_utc(row[1]) < cutoff]
    if stale:
        await session.execute(delete(IdempotencyRecord).where(IdempotencyRecord.id.in_(stale)))
    return len(stale)


async def expire_reservations_job(session: AsyncSession) -> int:
    """Release expired stock holds and cancel their unpaid orders."""
    from app.modules.inventory.service import expire_due_reservations

    return await expire_due_reservations(session)
