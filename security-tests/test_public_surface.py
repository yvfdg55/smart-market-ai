"""Route inventory: a route is anonymous only if it is on this allowlist.

Every route that is not listed here must reject an anonymous caller with
401 — verified behaviourally, because an unlisted public endpoint is a
security defect, not a documentation detail.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from fastapi.routing import APIRoute

PUBLIC_ALLOWLIST = {
    "/health",
    "/api/v1/health/ready",
    "/metrics",
    "/api/v1/auth/register",
    "/api/v1/auth/login",
    "/api/v1/auth/login/mfa",
    # Public storefront: browsing published products needs no account.
    "/api/v1/catalog/categories",
    "/api/v1/catalog/products",
    "/api/v1/catalog/products/{product_id}",
    # Optional auth: anonymous callers only reach images of published products.
    "/api/v1/media/{media_id}",
    # Reading reviews is public; writing one is not (covered by test_customer_features).
    "/api/v1/catalog/products/{product_id}/reviews",
    # Reading answered product questions is public; asking one is not.
    "/api/v1/catalog/products/{product_id}/questions",
    # Public search and similar products only ever expose published products.
    "/api/v1/search/products",
    "/api/v1/catalog/products/{product_id}/similar",
    # Account recovery and verification are reachable before a session exists.
    "/api/v1/auth/email/verify",
    "/api/v1/auth/password/reset/request",
    "/api/v1/auth/password/reset/confirm",
}

_ANY_UUID = "00000000-0000-0000-0000-000000000000"


def _iter_api_routes(routes, prefix: str = "") -> Iterator[tuple[str, tuple[str, ...]]]:
    """Yield (path, methods) for every API route, descending into routers."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, tuple(sorted(route.methods or ()))
            continue
        original = getattr(route, "original_router", None)
        if original is None:
            continue
        context = getattr(route, "include_context", None)
        extra = getattr(context, "prefix", "") or ""
        yield from _iter_api_routes(original.routes, prefix + extra)


def test_public_allowlist_is_anonymous_reachable(client) -> None:
    """Sanity: the allowlisted paths really are reachable without a session."""
    assert client.get("/health").status_code == 200
    assert client.get("/metrics").status_code == 200
    assert client.get("/api/v1/health/ready").status_code in (200, 503)
    assert client.get("/api/v1/catalog/categories").status_code == 200
    assert client.get("/api/v1/catalog/products").status_code == 200
    # A draft or unknown product must not leak through the public path.
    assert client.get("/api/v1/catalog/products/00000000-0000-0000-0000-000000000000").status_code == 404


def test_every_other_route_rejects_anonymous_callers(app, client) -> None:
    protected = [
        (path, methods)
        for path, methods in _iter_api_routes(app.routes)
        if path not in PUBLIC_ALLOWLIST
    ]
    assert protected, "expected protected routes to exist"

    for path, methods in protected:
        url = re.sub(r"\{[^}]+\}", _ANY_UUID, path)
        for method in methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            response = client.request(method, url)
            assert response.status_code == 401, f"{method} {url} -> {response.status_code}: {response.text[:200]}"
            body = response.json()
            assert body["error"]["code"] == "unauthenticated"
