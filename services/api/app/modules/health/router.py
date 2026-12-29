"""Liveness and readiness probes (the only anonymous routes in phase 0)."""

from __future__ import annotations

from fastapi import APIRouter, Response
from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.db import check_database

router = APIRouter(tags=["health"])
api_router = APIRouter(prefix="/health", tags=["health"])

_redis: Redis | None = None


def _redis_client() -> Redis | None:
    """Return the shared Redis client, or None when caching is disabled."""
    global _redis
    url = get_settings().redis_url
    if url is None:
        return None
    if _redis is None:
        _redis = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
    return _redis


async def close_redis() -> None:
    """Close the shared Redis client on shutdown."""
    global _redis
    if _redis is not None:
        await _redis.aclose()
    _redis = None


async def _check_redis() -> bool | None:
    client = _redis_client()
    if client is None:
        return None
    try:
        return bool(await client.ping())
    except Exception:  # noqa: BLE001 - readiness must degrade, never crash
        return False


@router.get("/health", summary="Liveness probe")
async def liveness() -> dict[str, str]:
    settings = get_settings()
    return {"status": "ok", "service": settings.app_name, "version": settings.version}


@api_router.get("/ready", summary="Readiness probe")
async def readiness(response: Response) -> dict[str, object]:
    database_ok = await check_database()
    cache_ok = await _check_redis()
    ready = database_ok and cache_ok is not False
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "degraded",
        "components": {"database": database_ok, "cache": cache_ok},
    }
