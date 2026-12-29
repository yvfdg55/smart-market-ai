"""Password hashing and password policy."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256

_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)


class WeakPasswordError(ValueError):
    """Raised when a password does not meet the policy."""


def validate_password_strength(raw: str) -> None:
    """Reject passwords that are too short or trivially weak."""
    if len(raw) < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long")
    if len(raw) > MAX_PASSWORD_LENGTH:
        raise WeakPasswordError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters long")
    if raw.lower() == raw or raw.upper() == raw:
        raise WeakPasswordError("Password must mix upper and lower case characters")
    if not any(ch.isdigit() for ch in raw):
        raise WeakPasswordError("Password must contain at least one digit")


def hash_password(raw: str) -> str:
    """Hash a password with Argon2id."""
    return _hasher.hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    """Constant-time verification of a password against its Argon2id hash."""
    try:
        return _hasher.verify(hashed, raw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(hashed: str) -> bool:
    """True when a stored hash uses outdated parameters."""
    return _hasher.check_needs_rehash(hashed)
