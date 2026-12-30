"""Business logic for identity: registration, credentials, sessions and MFA."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pyotp
from sqlalchemy import select, update
from starlette.requests import Request

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.mail import send_local_mail
from app.core.passwords import WeakPasswordError, hash_password, validate_password_strength, verify_password
from app.core.timeutil import ensure_utc, utcnow
from app.core.tokens import new_token, token_hash
from app.modules.identity.models import AuthToken, User, UserSession
from app.modules.identity.rbac import Role


def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    forwarded = request.headers.get("x-real-ip")
    if forwarded:
        return forwarded[:64]
    return request.client.host if request.client else None


def user_agent(request: Request | None) -> str | None:
    if request is None:
        return None
    return (request.headers.get("user-agent") or "")[:300] or None


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def get_user_by_email(session, email: str) -> User | None:
    result = await session.execute(select(User).where(User.email == normalize_email(email)))
    return result.scalar_one_or_none()


async def register_user(session, *, email: str, password: str, full_name: str, role: Role) -> User:
    """Create a customer or seller account. Elevated roles are never self-chosen."""
    normalized = normalize_email(email)
    if Role(role) not in (Role.CUSTOMER, Role.SELLER):
        raise ApiError(422, "invalid_role", "This role cannot be chosen at registration")
    if await get_user_by_email(session, normalized) is not None:
        raise ApiError(409, "email_taken", "An account with this email already exists")
    try:
        validate_password_strength(password)
    except WeakPasswordError as exc:
        raise ApiError(422, "weak_password", str(exc)) from exc

    user = User(
        email=normalized,
        password_hash=hash_password(password),
        full_name=" ".join(full_name.split()),
        role=Role(role).value,
    )
    session.add(user)
    await session.flush()
    return user


async def authenticate(session, *, email: str, password: str) -> User | None:
    """Return the user when the credentials match, else None (no oracle)."""
    user = await get_user_by_email(session, email)
    if user is None:
        # Verify against a dummy hash so timing does not reveal missing accounts.
        dummy_hash = (
            "$argon2id$v=19$m=19456,t=2,p=1$c29tZXNhbHRzb21lc2FsdA$"
            "0000000000000000000000000000000000000000000"
        )
        verify_password(password, dummy_hash)
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


async def issue_session(session, user: User, request: Request | None) -> tuple[UserSession, str]:
    """Create a server-side session and return (row, raw token for the cookie)."""
    settings = get_settings()
    now = utcnow()
    raw_token = new_token(32)
    user_session = UserSession(
        user_id=user.id,
        token_hash=token_hash(raw_token),
        csrf_token=new_token(24),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
        ip_address=client_ip(request),
        user_agent=user_agent(request),
    )
    session.add(user_session)
    user.last_login_at = now
    await session.flush()
    return user_session, raw_token


TOKEN_TTL_MINUTES = {"email_verify": 24 * 60, "password_reset": 60}


async def issue_auth_token(session, user_id: uuid.UUID, purpose: str) -> str:
    """Create a single-use token and return the raw value (only its hash is stored)."""
    raw = new_token(32)
    session.add(
        AuthToken(
            user_id=user_id,
            purpose=purpose,
            token_hash=token_hash(raw),
            expires_at=utcnow() + timedelta(minutes=TOKEN_TTL_MINUTES[purpose]),
        )
    )
    await session.flush()
    return raw


async def consume_auth_token(session, raw_token: str, purpose: str) -> User | None:
    """Mark a valid, unexpired token as used and return its owner."""
    row = (
        await session.execute(
            select(AuthToken).where(
                AuthToken.token_hash == token_hash(raw_token), AuthToken.purpose == purpose
            )
        )
    ).scalar_one_or_none()
    if row is None or row.used_at is not None:
        return None
    if ensure_utc(row.expires_at) <= utcnow():
        return None
    row.used_at = utcnow()
    user = await session.get(User, row.user_id)
    if user is None:
        return None
    await session.flush()
    return user


async def send_verification_email(session, user: User) -> None:
    raw = await issue_auth_token(session, user.id, "email_verify")
    await send_local_mail(
        to_email=user.email,
        subject="Verify your Smart Market AI email",
        body=(
            "Confirm this email address for your Smart Market AI account.\n"
            f"Verification code: {raw}\n"
            "The code is valid for 24 hours."
        ),
    )


async def send_password_reset_email(session, user: User) -> None:
    raw = await issue_auth_token(session, user.id, "password_reset")
    await send_local_mail(
        to_email=user.email,
        subject="Reset your Smart Market AI password",
        body=(
            "Use this code to choose a new password. All sessions will be signed out.\n"
            f"Reset code: {raw}\n"
            "The code is valid for one hour. Ignore this message if you did not ask for it."
        ),
    )


async def revoke_session(session, user_session: UserSession) -> None:
    if user_session.revoked_at is None:
        user_session.revoked_at = utcnow()
        await session.flush()


async def revoke_all_sessions(session, user_id: uuid.UUID, *, except_session_id: uuid.UUID | None = None) -> None:
    statement = update(UserSession).where(
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None),
    )
    if except_session_id is not None:
        statement = statement.where(UserSession.id != except_session_id)
    statement = statement.values(revoked_at=utcnow())
    await session.execute(statement)
    await session.flush()


async def list_sessions(session, user_id: uuid.UUID) -> list[UserSession]:
    result = await session.execute(
        select(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .order_by(UserSession.created_at.desc())
    )
    return list(result.scalars().all())


async def change_password(session, user: User, *, current_password: str, new_password: str) -> None:
    if not verify_password(current_password, user.password_hash):
        raise ApiError(403, "invalid_credentials", "Current password is incorrect")
    try:
        validate_password_strength(new_password)
    except WeakPasswordError as exc:
        raise ApiError(422, "weak_password", str(exc)) from exc
    if verify_password(new_password, user.password_hash):
        raise ApiError(422, "password_reused", "Choose a password different from the current one")
    user.password_hash = hash_password(new_password)
    await session.flush()


# --- MFA (TOTP) -------------------------------------------------------------

def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=get_settings().mfa_issuer)


def verify_totp(secret: str | None, code: str) -> bool:
    if not secret:
        return False
    try:
        return pyotp.TOTP(secret).verify(code.strip(), valid_window=1)
    except Exception:  # noqa: BLE001 - malformed code is simply invalid
        return False
