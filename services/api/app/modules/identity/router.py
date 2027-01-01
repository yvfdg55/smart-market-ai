"""Identity endpoints: registration, login, sessions, password, MFA."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.audit import record_audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.passwords import WeakPasswordError, hash_password, validate_password_strength
from app.core.tokens import sign_challenge, verify_challenge
from app.modules.identity import service
from app.modules.identity.deps import AuthDep
from app.modules.identity.models import User, UserSession
from app.modules.identity.rbac import Role, capabilities_for
from app.modules.identity.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    MeResponse,
    MfaActivateRequest,
    MfaEnrollRequest,
    MfaEnrollResponse,
    MfaLoginRequest,
    PasswordChangedResponse,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    ProfileUpdate,
    RegisterRequest,
    SessionOut,
    StatusResponse,
    TokenRequest,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

DB = Annotated[AsyncSession, Depends(get_db)]


def _set_session_cookie(response: Response, raw_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(settings.session_cookie_name, path="/")


def _capabilities(role: str) -> list[str]:
    return sorted(capability.value for capability in capabilities_for(Role(role)))


@router.post("/register", status_code=201, response_model=UserOut)
async def register(payload: RegisterRequest, request: Request, session: DB) -> User:
    if not await rate_limit.check("register", request, extra=payload.email):
        raise ApiError(429, "rate_limited", "Too many attempts, try again later")
    user = await service.register_user(
        session,
        email=payload.email,
        password=payload.password,
        full_name=payload.full_name,
        role=Role(payload.role),
    )
    await record_audit(
        session,
        action="user.registered",
        actor_id=user.id,
        actor_role=user.role,
        resource_type="user",
        resource_id=user.id,
        request=request,
    )
    await service.send_verification_email(session, user)
    return user


@router.post("/email/verify", response_model=UserOut)
async def verify_email(payload: TokenRequest, session: DB) -> User:
    user = await service.consume_auth_token(session, payload.token, "email_verify")
    if user is None:
        raise ApiError(400, "invalid_token", "This verification code is invalid or has expired")
    user.email_verified = True
    await session.flush()
    await record_audit(
        session,
        action="auth.email_verified",
        actor_id=user.id,
        actor_role=user.role,
        resource_type="user",
        resource_id=user.id,
    )
    return user


@router.post("/email/verify/request", status_code=202, response_model=StatusResponse)
async def request_email_verification(request: Request, auth: AuthDep, session: DB) -> StatusResponse:
    if not await rate_limit.check("email_verify", request, extra=str(auth.user.id)):
        raise ApiError(429, "rate_limited", "Too many attempts, try again later")
    if auth.user.email_verified:
        return StatusResponse(status="already_verified")
    await service.send_verification_email(session, auth.user)
    await record_audit(
        session,
        action="auth.email_verification_sent",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        request=request,
    )
    return StatusResponse()


@router.post("/password/reset/request", status_code=202, response_model=StatusResponse)
async def request_password_reset(payload: PasswordResetRequestIn, request: Request, session: DB) -> StatusResponse:
    if not await rate_limit.check("password_reset", request, extra=payload.email):
        raise ApiError(429, "rate_limited", "Too many attempts, try again later")
    user = await service.get_user_by_email(session, payload.email)
    # Always answer the same way so the endpoint cannot be used to enumerate accounts.
    if user is not None and user.is_active:
        await service.send_password_reset_email(session, user)
    await record_audit(
        session,
        action="auth.password_reset_requested",
        actor_id=user.id if user is not None else None,
        actor_role=user.role if user is not None else None,
        resource_type="user",
        resource_id=user.id if user is not None else None,
        request=request,
        details={"matched": user is not None},
    )
    return StatusResponse()


@router.post("/password/reset/confirm", response_model=StatusResponse)
async def confirm_password_reset(payload: PasswordResetConfirmIn, request: Request, session: DB) -> StatusResponse:
    if not await rate_limit.check("password_reset_confirm", request):
        raise ApiError(429, "rate_limited", "Too many attempts, try again later")
    try:
        validate_password_strength(payload.new_password)
    except WeakPasswordError as exc:
        raise ApiError(422, "weak_password", str(exc)) from exc
    user = await service.consume_auth_token(session, payload.token, "password_reset")
    if user is None or not user.is_active:
        raise ApiError(400, "invalid_token", "This reset code is invalid or has expired")
    user.password_hash = hash_password(payload.new_password)
    await service.revoke_all_sessions(session, user.id)
    await session.flush()
    await record_audit(
        session,
        action="auth.password_reset_completed",
        actor_id=user.id,
        actor_role=user.role,
        request=request,
    )
    return StatusResponse()


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, request: Request, response: Response, session: DB) -> LoginResponse:
    if not await rate_limit.check("login", request, extra=payload.email):
        raise ApiError(429, "rate_limited", "Too many sign-in attempts, try again later")

    user = await service.authenticate(session, email=payload.email, password=payload.password)
    if user is None:
        await record_audit(
            session,
            action="auth.login_failed",
            request=request,
            details={"email": payload.email.strip().lower()[:320]},
        )
        await session.commit()
        raise ApiError(401, "invalid_credentials", "Incorrect email or password")

    if not user.is_active:
        await record_audit(
            session,
            action="auth.login_blocked",
            actor_id=user.id,
            actor_role=user.role,
            request=request,
        )
        await session.commit()
        raise ApiError(403, "account_disabled", "This account is disabled")

    if user.mfa_enabled:
        challenge = sign_challenge(str(user.id), get_settings().mfa_challenge_ttl_seconds)
        return LoginResponse(mfa_required=True, challenge=challenge)

    user_session, raw_token = await service.issue_session(session, user, request)
    await record_audit(
        session,
        action="auth.login_success",
        actor_id=user.id,
        actor_role=user.role,
        resource_type="session",
        resource_id=user_session.id,
        request=request,
    )
    _set_session_cookie(response, raw_token)
    return LoginResponse(
        user=UserOut.model_validate(user),
        csrf_token=user_session.csrf_token,
        capabilities=_capabilities(user.role),
    )


@router.post("/login/mfa", response_model=LoginResponse)
async def login_mfa(payload: MfaLoginRequest, request: Request, response: Response, session: DB) -> LoginResponse:
    if not await rate_limit.check("login_mfa", request):
        raise ApiError(429, "rate_limited", "Too many attempts, try again later")

    try:
        user_id = uuid.UUID(verify_challenge(payload.challenge) or "")
    except ValueError:
        raise ApiError(401, "invalid_challenge", "Sign-in challenge expired or invalid") from None

    user = await session.get(User, user_id)
    if user is None or not user.is_active or not user.mfa_enabled:
        raise ApiError(401, "invalid_challenge", "Sign-in challenge expired or invalid")

    if not service.verify_totp(user.mfa_secret, payload.code):
        await record_audit(session, action="auth.mfa_failed", actor_id=user.id, actor_role=user.role, request=request)
        await session.commit()
        raise ApiError(401, "invalid_code", "The verification code is not valid")

    user_session, raw_token = await service.issue_session(session, user, request)
    await record_audit(
        session,
        action="auth.login_success",
        actor_id=user.id,
        actor_role=user.role,
        resource_type="session",
        resource_id=user_session.id,
        request=request,
        details={"mfa": True},
    )
    _set_session_cookie(response, raw_token)
    return LoginResponse(
        user=UserOut.model_validate(user),
        csrf_token=user_session.csrf_token,
        capabilities=_capabilities(user.role),
    )


@router.post("/logout", response_model=StatusResponse)
async def logout(response: Response, auth: AuthDep, session: DB) -> StatusResponse:
    await service.revoke_session(session, auth.session)
    await record_audit(
        session,
        action="auth.logout",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="session",
        resource_id=auth.session.id,
    )
    _clear_session_cookie(response)
    return StatusResponse()


@router.get("/me", response_model=MeResponse)
async def me(auth: AuthDep) -> MeResponse:
    return MeResponse(
        user=UserOut.model_validate(auth.user),
        capabilities=_capabilities(auth.user.role),
        store_id=auth.store_id,
        csrf_token=auth.session.csrf_token,
    )


@router.patch("/me", response_model=UserOut)
async def update_profile(payload: ProfileUpdate, auth: AuthDep, session: DB) -> User:
    changed: dict[str, str | None] = {}
    if payload.full_name is not None and payload.full_name != auth.user.full_name:
        auth.user.full_name = payload.full_name
        changed["full_name"] = payload.full_name
    if "phone" in payload.model_fields_set and payload.phone != auth.user.phone:
        auth.user.phone = payload.phone
        changed["phone"] = payload.phone
    if changed:
        await session.flush()
        await record_audit(
            session,
            action="user.profile_updated",
            actor_id=auth.user.id,
            actor_role=auth.user.role,
            resource_type="user",
            resource_id=auth.user.id,
            details=changed,
        )
    return auth.user


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(auth: AuthDep, session: DB) -> list[SessionOut]:
    rows = await service.list_sessions(session, auth.user.id)
    return [SessionOut.model_validate(row).model_copy(update={"current": row.id == auth.session.id}) for row in rows]


@router.delete("/sessions/{session_id}", response_model=StatusResponse)
async def revoke_session(session_id: uuid.UUID, auth: AuthDep, session: DB) -> StatusResponse:
    row = await session.get(UserSession, session_id)
    if row is None or row.user_id != auth.user.id or row.revoked_at is not None:
        raise ApiError(404, "not_found", "Session not found")
    await service.revoke_session(session, row)
    await record_audit(
        session,
        action="auth.session_revoked",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="session",
        resource_id=row.id,
    )
    return StatusResponse()


@router.post("/password", response_model=PasswordChangedResponse)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    auth: AuthDep,
    session: DB,
) -> PasswordChangedResponse:
    # CSRF is enforced by get_auth (POST + header match).
    await service.change_password(
        session,
        auth.user,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    await service.revoke_all_sessions(session, auth.user.id)
    new_session, raw_token = await service.issue_session(session, auth.user, request)
    await record_audit(
        session,
        action="auth.password_changed",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        request=request,
    )
    _set_session_cookie(response, raw_token)
    return PasswordChangedResponse(csrf_token=new_session.csrf_token)


@router.post("/mfa/enroll", response_model=MfaEnrollResponse)
async def mfa_enroll(
    request: Request,
    auth: AuthDep,
    session: DB,
    payload: MfaEnrollRequest | None = None,
) -> MfaEnrollResponse:
    if auth.user.mfa_enabled and (
        payload is None or not service.verify_totp(auth.user.mfa_secret, payload.current_code or "")
    ):
        raise ApiError(403, "mfa_verification_required", "The current verification code is required to rotate MFA")

    secret = service.new_totp_secret()
    auth.user.mfa_pending_secret = secret
    await session.flush()
    await record_audit(
        session,
        action="auth.mfa_enrollment_started",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        request=request,
    )
    return MfaEnrollResponse(secret=secret, otpauth_uri=service.totp_uri(secret, auth.user.email))


@router.post("/mfa/activate", response_model=StatusResponse)
async def mfa_activate(
    payload: MfaActivateRequest,
    request: Request,
    auth: AuthDep,
    session: DB,
) -> StatusResponse:
    if not service.verify_totp(auth.user.mfa_pending_secret, payload.code):
        raise ApiError(422, "invalid_code", "The verification code is not valid")
    was_enabled = auth.user.mfa_enabled
    auth.user.mfa_secret = auth.user.mfa_pending_secret
    auth.user.mfa_pending_secret = None
    auth.user.mfa_enabled = True
    await record_audit(
        session,
        action="auth.mfa_rotated" if was_enabled else "auth.mfa_enabled",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        request=request,
    )
    return StatusResponse()
