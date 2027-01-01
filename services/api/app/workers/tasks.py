"""Celery tasks: thin sync wrappers around ``app.workers.jobs``.

Every task runs in its own event loop with a fresh database engine (disposed
afterwards), records failures, and retries with exponential backoff. Jobs are
idempotent, so a redelivered message is always safe.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import dispose_engine, get_sessionmaker
from app.workers import bootstrap as _bootstrap  # noqa: F401 - registers every model
from app.workers import jobs
from app.workers.celery_app import celery_app

logger = logging.getLogger("smart_market.worker")


async def _execute[T](job: Callable[[AsyncSession], Awaitable[T]]) -> T:
    await dispose_engine()
    try:
        async with get_sessionmaker()() as session:
            result = await job(session)
            await session.commit()
            return result
    finally:
        await dispose_engine()


def _retry(self, exc: Exception, task_name: str):  # type: ignore[no-untyped-def]
    logger.exception("task %s failed; scheduling retry (attempt %s)", task_name, self.request.retries + 1)
    countdown = min(300, 30 * (2**self.request.retries))
    raise self.retry(exc=exc, countdown=countdown)


@celery_app.task(bind=True, name="smart_market.products.index_product", max_retries=3, acks_late=True)
def index_product(self, product_id: str) -> int:  # type: ignore[no-untyped-def]
    try:
        return asyncio.run(_execute(lambda s: jobs.index_product_job(s, uuid.UUID(product_id))))
    except Exception as exc:  # noqa: BLE001 - re-raised through Celery retry
        _retry(self, exc, "index_product")


@celery_app.task(bind=True, name="smart_market.products.reindex", max_retries=2, acks_late=True)
def reindex_products(self) -> int:  # type: ignore[no-untyped-def]
    try:
        return asyncio.run(_execute(jobs.reindex_products_job))
    except Exception as exc:  # noqa: BLE001
        _retry(self, exc, "reindex_products")


@celery_app.task(bind=True, name="smart_market.maintenance.cleanup_expired_tokens", max_retries=2, acks_late=True)
def cleanup_expired_tokens(self) -> int:  # type: ignore[no-untyped-def]
    try:
        return asyncio.run(_execute(jobs.cleanup_expired_tokens_job))
    except Exception as exc:  # noqa: BLE001
        _retry(self, exc, "cleanup_expired_tokens")


@celery_app.task(
    bind=True, name="smart_market.maintenance.cleanup_expired_idempotency_keys", max_retries=2, acks_late=True
)
def cleanup_expired_idempotency_keys(self) -> int:  # type: ignore[no-untyped-def]
    try:
        return asyncio.run(_execute(jobs.cleanup_expired_idempotency_keys_job))
    except Exception as exc:  # noqa: BLE001
        _retry(self, exc, "cleanup_expired_idempotency_keys")


@celery_app.task(
    bind=True, name="smart_market.maintenance.expire_reservations", max_retries=2, acks_late=True
)
def expire_reservations(self) -> int:  # type: ignore[no-untyped-def]
    try:
        return asyncio.run(_execute(jobs.expire_reservations_job))
    except Exception as exc:  # noqa: BLE001
        _retry(self, exc, "expire_reservations")
