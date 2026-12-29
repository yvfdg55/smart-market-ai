"""Rate limiting for sensitive endpoints (login, registration, uploads).

Uses Redis when configured, with an in-process fallback so tests and a
single-process deployment still enforce the limit. Keys are scoped and
hashed so no raw email or IP is stored as a cache key.
"""

from __future__ import annotations

import hashlib
import time
from collections import deque

from starlette.requests import Request

from app.core.config import get_settings

_FALLBACK_BUCKETS: dict[str, deque[float]] = {}


def client_key(request: Request, extra: str = "") -> str:
    """Stable, non-reversible key for the caller (IP + optional part)."""
    forwarded = request.headers.get("x-real-ip")
    host = forwarded or (request.client.host if request.client else "unknown")
    digest = hashlib.sha256(f"{host}|{extra}".encode()).hexdigest()[:32]
    return digest


async def _redis_hit(key: str, window: int) -> int | None:
    url = get_settings().redis_url
    if url is None:
        return None
    try:
        from redis.asyncio import Redis

        client = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
        try:
            full_key = f"rl:{key}"
            count = await client.incr(full_key)
            if count == 1:
                await client.expire(full_key, window)
            return int(count)
        finally:
            await client.aclose()
    except Exception:  # noqa: BLE001 - a cache outage must not take auth down
        return None


def _fallback_hit(key: str, window: int) -> int:
    now = time.monotonic()
    bucket = _FALLBACK_BUCKETS.setdefault(key, deque())
    while bucket and bucket[0] <= now - window:
        bucket.popleft()
    bucket.append(now)
    return len(bucket)


async def hit(key: str, window_seconds: int) -> int:
    """Record one attempt and return the count inside the window."""
    redis_count = await _redis_hit(key, window_seconds)
    if redis_count is not None:
        return redis_count
    return _fallback_hit(key, window_seconds)


async def check(scope: str, request: Request, extra: str = "") -> bool:
    """Return True when the caller is still within the configured limit."""
    settings = get_settings()
    limit = settings.login_rate_limit_attempts
    window = settings.login_rate_limit_window_seconds
    key = f"{scope}:{client_key(request, extra)}"
    return await hit(key, window) <= limit


def reset_fallback() -> None:
    """Clear the in-process buckets (tests only)."""
    _FALLBACK_BUCKETS.clear()
