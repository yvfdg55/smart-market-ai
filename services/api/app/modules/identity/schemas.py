"""Request and response models for the identity API."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


class RegisterRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=256)
    full_name: str = Field(min_length=2, max_length=200)
    role: Literal["CUSTOMER", "SELLER"] = "CUSTOMER"

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not EMAIL_PATTERN.match(cleaned):
            raise ValueError("invalid email address")
        return cleaned

    @field_validator("full_name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        return " ".join(value.split())


class LoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=256)


class MfaLoginRequest(BaseModel):
    challenge: str = Field(max_length=512)
    code: str = Field(min_length=6, max_length=10)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class MfaActivateRequest(BaseModel):
    code: str = Field(min_length=6, max_length=10)


class MfaEnrollRequest(BaseModel):
    current_code: str | None = Field(default=None, min_length=6, max_length=10)


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    phone: str | None = Field(default=None, max_length=32)

    @field_validator("full_name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("full name is too short")
        return cleaned

    @field_validator("phone")
    @classmethod
    def _clean_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not re.fullmatch(r"\+?[0-9][0-9 -]{4,30}", cleaned):
            raise ValueError("invalid phone number")
        return cleaned


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: str
    mfa_enabled: bool
    phone: str | None = None
    email_verified: bool = False


class AuthResponse(BaseModel):
    user: UserOut
    csrf_token: str
    capabilities: list[str]


class LoginResponse(BaseModel):
    mfa_required: bool = False
    challenge: str | None = None
    user: UserOut | None = None
    csrf_token: str | None = None
    capabilities: list[str] = Field(default_factory=list)


class MeResponse(BaseModel):
    user: UserOut
    capabilities: list[str]
    store_id: uuid.UUID | None = None
    csrf_token: str


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    ip_address: str | None
    user_agent: str | None
    current: bool = False


class MfaEnrollResponse(BaseModel):
    secret: str
    otpauth_uri: str


class StatusResponse(BaseModel):
    status: str = "ok"


class PasswordChangedResponse(StatusResponse):
    csrf_token: str


class TokenRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)


class PasswordResetRequestIn(BaseModel):
    email: str = Field(max_length=320)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not EMAIL_PATTERN.match(cleaned):
            raise ValueError("invalid email address")
        return cleaned


class PasswordResetConfirmIn(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)
