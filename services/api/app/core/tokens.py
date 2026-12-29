"""Opaque tokens, hashing and HMAC-signed short-lived challenges."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
import time

from app.core.config import get_settings


def new_token(nbytes: int = 32) -> str:
    """Cryptographically random URL-safe token."""
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    """Hash a bearer token so the database never stores it in clear."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def sign_challenge(payload: str, ttl_seconds: int) -> str:
    """Return an HMAC-signed, time-limited challenge token for ``payload``."""
    expires_at = int(time.time()) + ttl_seconds
    value = f"{payload}:{expires_at}"
    signature = hmac.new(
        get_settings().secret_key.encode("utf-8"),
        value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return base64.urlsafe_b64encode(f"{value}:{signature}".encode()).decode("ascii")


def verify_challenge(token: str) -> str | None:
    """Return the payload of a valid, unexpired challenge token, else None."""
    try:
        decoded = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        payload, expires_raw, signature = decoded.rsplit(":", 2)
        expires_at = int(expires_raw)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    if expires_at < int(time.time()):
        return None
    expected = hmac.new(
        get_settings().secret_key.encode("utf-8"),
        f"{payload}:{expires_at}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    return payload
