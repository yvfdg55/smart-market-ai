"""Client IP resolution that only trusts configured proxies.

``X-Real-IP`` / ``X-Forwarded-For`` are client-controlled unless the direct
peer is a known reverse proxy, so they are honoured only when the peer
host is listed in ``SMA_TRUSTED_PROXY_HOSTS``. Rate limiting and audit
records both use this helper, which prevents header spoofing from
rotating rate-limit buckets or forging audit IPs.
"""

from __future__ import annotations

from starlette.requests import Request

from app.core.config import get_settings


def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    peer = request.client.host if request.client else None
    if peer is None:
        return None
    trusted = {host.strip() for host in get_settings().trusted_proxy_hosts if host.strip()}
    if peer in trusted:
        forwarded = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for")
        if forwarded:
            first = forwarded.split(",", 1)[0].strip()
            if first:
                return first[:64]
    return peer[:64]
