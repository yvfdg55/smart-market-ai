"""Authenticated encryption for sensitive database fields.

The encryption key is supplied out of band through ``SMA_FIELD_ENCRYPTION_KEY``.
Stored values use a versioned prefix so migrations can distinguish plaintext
legacy values and future formats without ambiguity.
"""

from __future__ import annotations

import base64
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.types import String, TypeDecorator

_PREFIX = "enc:v1:"
_AAD = b"smart-market-ai:users:mfa_secret:v1"
_NONCE_BYTES = 12


class FieldEncryptionError(RuntimeError):
    """Raised when a field key is missing/invalid or ciphertext cannot be authenticated."""


def _key_bytes(key: str | bytes | None = None) -> bytes:
    if key is None:
        from app.core.config import get_settings

        key = get_settings().field_encryption_key
    if isinstance(key, str):
        try:
            key = bytes.fromhex(key)
        except ValueError as exc:
            raise FieldEncryptionError("SMA_FIELD_ENCRYPTION_KEY must be a 64-character hexadecimal value") from exc
    if not isinstance(key, bytes) or len(key) != 32:
        raise FieldEncryptionError("SMA_FIELD_ENCRYPTION_KEY must decode to exactly 32 bytes")
    return key


def encrypt_field(value: str | None, key: str | bytes | None = None) -> str | None:
    """Encrypt a non-null string using AES-256-GCM; preserve already encrypted values."""
    if value is None:
        return None
    raw_key = _key_bytes(key)
    if value.startswith(_PREFIX):
        # Validate instead of allowing accidental key rotation/re-encryption of corrupt data.
        decrypt_field(value, raw_key)
        return value
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(raw_key).encrypt(nonce, value.encode("utf-8"), _AAD)
    token = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return _PREFIX + token


def _decrypt_with_key(value: str, raw_key: bytes) -> str:
    payload = base64.b64decode(value[len(_PREFIX):].encode("ascii"), altchars=b"-_", validate=True)
    if len(payload) <= _NONCE_BYTES:
        raise ValueError("ciphertext is too short")
    nonce, ciphertext = payload[:_NONCE_BYTES], payload[_NONCE_BYTES:]
    return AESGCM(raw_key).decrypt(nonce, ciphertext, _AAD).decode("utf-8")


def decrypt_field(value: str | None, key: str | bytes | None = None) -> str | None:
    """Decrypt a versioned value; return pre-migration plaintext unchanged for rollback compatibility.

    When no explicit key is given, every configured key is tried (active
    first, then previous rotation keys) so values encrypted before a key
    rotation stay readable. ``encrypt_field`` always uses the active key,
    so rotated rows are re-encrypted on their next write.
    """
    if value is None or not value.startswith(_PREFIX):
        return value
    if key is not None:
        keys = [_key_bytes(key)]
    else:
        from app.core.config import get_settings

        keys = get_settings().field_encryption_keys
    last_exc: Exception | None = None
    for raw_key in keys:
        try:
            return _decrypt_with_key(value, raw_key)
        except (InvalidTag, UnicodeDecodeError, ValueError) as exc:
            last_exc = exc
            continue
    raise FieldEncryptionError(
        "Encrypted field could not be authenticated or decoded"
    ) from last_exc


def needs_reencryption(value: str | None) -> bool:
    """True when a stored value is plaintext or was encrypted with an old key."""
    if value is None:
        return False
    if not value.startswith(_PREFIX):
        return True
    from app.core.config import get_settings

    active = get_settings().field_encryption_keys[0]
    try:
        _decrypt_with_key(value, active)
        return False
    except (InvalidTag, UnicodeDecodeError, ValueError):
        return True


class EncryptedString(TypeDecorator[str]):
    """SQLAlchemy string type that encrypts on bind and decrypts on result."""

    impl = String
    cache_ok = True

    def __init__(self, length: int = 256, **kwargs: Any) -> None:
        super().__init__(length=length, **kwargs)

    def process_bind_param(self, value: str | None, dialect: Any) -> str | None:
        return encrypt_field(value)

    def process_result_value(self, value: str | None, dialect: Any) -> str | None:
        return decrypt_field(value)
