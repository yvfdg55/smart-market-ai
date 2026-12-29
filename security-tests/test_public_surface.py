"""Route inventory: a route is anonymous only if it is on this allowlist.

Adding a new public endpoint must be a deliberate change here, reviewed
against docs/SECURITY.md.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi.routing import APIRoute

PUBLIC_ALLOWLIST = {
    "/health",
    "/api/v1/health/ready",
    "/metrics",
}


def _iter_api_paths(routes, prefix: str = "") -> Iterator[str]:
    """Yield every API path, descending into included routers with their prefix."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path
            continue
        original = getattr(route, "original_router", None)
        if original is None:
            continue
        context = getattr(route, "include_context", None)
        extra = getattr(context, "prefix", "") or ""
        yield from _iter_api_paths(original.routes, prefix + extra)


def test_only_allowlisted_routes_are_exposed(app) -> None:
    registered = set(_iter_api_paths(app.routes))
    assert registered == PUBLIC_ALLOWLIST, (
        f"route inventory changed: new={registered - PUBLIC_ALLOWLIST}, "
        f"missing={PUBLIC_ALLOWLIST - registered}"
    )
