"""Request-id, security headers and Prometheus metrics (pure ASGI)."""

from __future__ import annotations

import logging
import time
import uuid

from prometheus_client import Counter, Histogram
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import reset_request_id, set_request_id

http_logger = logging.getLogger("smart_market.http")

REQUEST_COUNT = Counter(
    "http_requests_total",
    "HTTP requests handled by the API.",
    ["method", "route", "status"],
)
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Latency of HTTP requests handled by the API.",
    ["method", "route"],
)

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "cross-origin-opener-policy": "same-origin",
}


class RequestContextMiddleware:
    """Reuses an inbound request id (or mints one) and adds baseline headers."""

    def __init__(self, app: ASGIApp, request_id_header: str = "X-Request-ID") -> None:
        self.app = app
        self.request_id_header = request_id_header

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        wanted = self.request_id_header.lower()
        request_id = None
        for name, value in scope.get("headers", []):
            if name.decode("latin-1").lower() == wanted:
                request_id = value.decode("latin-1").strip()[:64] or None
                break
        request_id = request_id or uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        context_token = set_request_id(request_id)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.append(self.request_id_header, request_id)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            reset_request_id(context_token)


class MetricsMiddleware:
    """Counts requests and records latency by route template, not raw path."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            route = scope.get("route")
            path = getattr(route, "path", None) or "unmatched"
            method = scope.get("method", "GET")
            elapsed = time.perf_counter() - started
            REQUEST_COUNT.labels(method=method, route=path, status=str(status)).inc()
            REQUEST_LATENCY.labels(method=method, route=path).observe(elapsed)
            http_logger.info(
                "request completed",
                extra={
                    "event": "http_request",
                    "method": method,
                    "route": path,
                    "status": status,
                    "duration_ms": round(elapsed * 1000, 2),
                    "request_id": scope.get("state", {}).get("request_id"),
                },
            )


class SessionCommitMiddleware:
    """Commits the request's DB session before the response starts.

    FastAPI runs ``yield`` dependency teardown after the response has been
    sent, so without this a client could read the database before its write
    was committed (for example signing in immediately after registering).
    Only successful responses (< 400) are committed; anything else is left
    to the session's rollback on close.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        committed = False

        async def send_with_commit(message: Message) -> None:
            nonlocal committed
            if message["type"] == "http.response.start" and not committed:
                committed = True
                session = scope.get("db_session")
                if session is not None and message.get("status", 500) < 400 and session.in_transaction():
                    await session.commit()
            await send(message)

        await self.app(scope, receive, send_with_commit)
