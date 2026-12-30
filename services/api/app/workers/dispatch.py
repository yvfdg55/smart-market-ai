"""Safe enqueueing from HTTP handlers."""

from __future__ import annotations

from celery import Task

from app.core.errors import ApiError


def enqueue(task: Task, *args: object) -> str:
    """Send a task to the broker; fail clearly when the worker broker is down."""
    try:
        result = task.apply_async(args=list(args), retry=False)
        return str(result.id)
    except Exception as exc:  # noqa: BLE001 - any broker error is a clear 503
        raise ApiError(
            503, "worker_unavailable", "The background worker is not reachable right now"
        ) from exc
