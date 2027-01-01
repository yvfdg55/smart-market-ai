"""Celery application for background processing.

The API and the worker share the same settings; the broker is RabbitMQ in the
compose stack and Redis works for local development. Enqueueing never blocks
an HTTP request on a long-running job.
"""

from __future__ import annotations

from datetime import timedelta

from celery import Celery
from celery.schedules import crontab

from app.core.config import Settings, get_settings

DEFAULT_DEV_BROKER = "redis://127.0.0.1:6379/1"


def create_celery(settings: Settings | None = None) -> Celery:
    settings = settings or get_settings()
    app = Celery(
        "smart_market",
        broker=settings.worker_broker_url or DEFAULT_DEV_BROKER,
        backend=settings.worker_result_backend,
        include=["app.workers.tasks"],
    )
    app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_always_eager=settings.worker_eager,
        task_eager_propagates=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_time_limit=settings.worker_task_time_limit_seconds,
        task_soft_time_limit=settings.worker_task_soft_time_limit_seconds,
        task_default_retry_delay=settings.worker_retry_delay_seconds,
        worker_prefetch_multiplier=1,
        worker_max_tasks_per_child=200,
        broker_connection_retry_on_startup=True,
        broker_connection_timeout=2,
        result_expires=3600,
        task_routes={
            "smart_market.products.*": {"queue": "indexing"},
            "smart_market.maintenance.*": {"queue": "maintenance"},
        },
        task_annotations={
            "smart_market.products.index_product": {"rate_limit": "120/m"},
            "smart_market.products.reindex": {"rate_limit": "6/m"},
        },
        beat_schedule={
            "cleanup-auth-tokens": {
                "task": "smart_market.maintenance.cleanup_expired_tokens",
                "schedule": timedelta(hours=1),
            },
            "cleanup-idempotency-keys": {
                "task": "smart_market.maintenance.cleanup_expired_idempotency_keys",
                "schedule": timedelta(hours=6),
            },
            "expire-reservations": {
                "task": "smart_market.maintenance.expire_reservations",
                "schedule": timedelta(minutes=5),
            },
            "reindex-products": {
                "task": "smart_market.products.reindex",
                "schedule": crontab(hour=3, minute=0),
            },
        },
    )
    return app


celery_app = create_celery()
