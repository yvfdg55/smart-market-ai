"""Application configuration.

Every value comes from the environment (prefix ``SMA_``) or from a local
``.env`` file that is never committed. No secret lives in source code.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DEV_SECRET = "dev-insecure-secret-change-me"


class Settings(BaseSettings):
    """Runtime settings for the Smart Market API."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="SMA_",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Smart Market AI API"
    version: str = "0.1.0"
    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    log_format: str = "json"  # json | text
    api_prefix: str = "/api/v1"

    # Runtime role: no superuser rights, no schema ownership (docs/SECURITY.md).
    database_url: str = "postgresql+asyncpg://smart_market_app:change-me@db:5432/smart_market"
    # Optional separate role used only by Alembic migrations.
    migration_database_url: str | None = None
    database_echo: bool = False
    db_pool_size: int = 5
    db_max_overflow: int = 10

    redis_url: str | None = "redis://cache:6379/0"

    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    cors_origins: list[str] = Field(default_factory=list)
    request_id_header: str = "X-Request-ID"

    # --- Authentication and sessions -------------------------------------
    secret_key: str = DEFAULT_DEV_SECRET
    field_encryption_key: str | None = None
    session_cookie_name: str = "sma_session"
    csrf_header_name: str = "X-CSRF-Token"
    session_ttl_hours: int = 12
    session_idle_timeout_minutes: int = 60
    cookie_secure: bool | None = None  # None -> True in production
    password_min_length: int = 10
    login_rate_limit_attempts: int = 5
    login_rate_limit_window_seconds: int = 300
    mfa_issuer: str = "Smart Market AI"
    mfa_challenge_ttl_seconds: int = 300

    # --- Marketplace rules ------------------------------------------------
    default_currency: str = "EGP"
    commission_rate_bps: int = 500  # 5.00% platform commission
    flat_shipping_cents: int = 3000  # 30.00 EGP per store shipment
    payment_provider: str = "local_simulator"
    # Real HTTPS gateway (required in production; see payments.HttpPaymentProvider).
    payment_gateway_base_url: str | None = None
    payment_gateway_api_key: str | None = None
    payment_gateway_timeout_seconds: float = 10.0
    payment_max_attempts: int = 3
    payment_retry_backoff_seconds: float = 0.25
    # Unpaid orders keep their stock reservation for this long, then expire.
    payment_reservation_ttl_minutes: int = 30
    # Previous field-encryption keys (comma-separated hex), oldest last.
    # Decryption tries them after the active key so rotation never strands
    # data: encrypt with the active key, rotate by moving it here.
    field_encryption_previous_keys: str | None = None
    # Only these proxies may set X-Real-IP / X-Forwarded-For. Empty = trust
    # nothing (the direct peer address is used).
    trusted_proxy_hosts: list[str] = Field(default_factory=list)

    # --- Uploads ----------------------------------------------------------
    media_root: Path = Path("/var/lib/smart-market/media")
    upload_max_bytes: int = 5 * 1024 * 1024

    # --- Local mail sink (no external provider required) ------------------
    mail_dir: Path = Path("var/mail")

    # --- Background jobs (Celery; Redis or RabbitMQ broker) ----------------
    worker_broker_url: str | None = None
    worker_result_backend: str | None = None
    worker_eager: bool = False
    worker_task_time_limit_seconds: int = 120
    worker_task_soft_time_limit_seconds: int = 90
    worker_retry_delay_seconds: int = 30

    @field_validator("redis_url", "migration_database_url", "worker_broker_url", "worker_result_backend", mode="before")
    @classmethod
    def _empty_string_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _production_requires_real_secret(self) -> Settings:
        if self.is_production and (
            self.secret_key == DEFAULT_DEV_SECRET or len(self.secret_key.strip()) < 32
        ):
            raise ValueError("SMA_SECRET_KEY must be a private value of at least 32 characters in production")
        if self.is_production and not re.fullmatch(r"[0-9a-fA-F]{64}", self.field_encryption_key or ""):
            raise ValueError("SMA_FIELD_ENCRYPTION_KEY must be 64 hexadecimal characters in production")
        if self.is_production:
            if self.payment_provider == "local_simulator":
                raise ValueError("SMA_PAYMENT_PROVIDER must name a real gateway in production (not local_simulator)")
            if self.payment_provider != "http_gateway":
                raise ValueError("SMA_PAYMENT_PROVIDER must be http_gateway in production")
            base_url = (self.payment_gateway_base_url or "").strip()
            if not base_url.startswith("https://"):
                raise ValueError("SMA_PAYMENT_GATEWAY_BASE_URL must be an https URL in production")
            if not (self.payment_gateway_api_key or "").strip():
                raise ValueError("SMA_PAYMENT_GATEWAY_API_KEY is required in production")
            if self.field_encryption_previous_keys:
                for previous in self.field_encryption_previous_keys.split(","):
                    if previous.strip() and not re.fullmatch(r"[0-9a-fA-F]{64}", previous.strip()):
                        raise ValueError(
                            "SMA_FIELD_ENCRYPTION_PREVIOUS_KEYS must be comma-separated 64-char hex keys"
                        )
        return self

    @property
    def field_encryption_keys(self) -> list[bytes]:
        """Active key first, then previous keys for decryption during rotation."""
        from app.core.field_encryption import FieldEncryptionError, _key_bytes

        keys = [_key_bytes(self.field_encryption_key)]
        if self.field_encryption_previous_keys:
            for raw in self.field_encryption_previous_keys.split(","):
                raw = raw.strip()
                if raw:
                    try:
                        keys.append(_key_bytes(raw))
                    except FieldEncryptionError as exc:
                        raise ValueError(str(exc)) from exc
        return keys

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def secure_cookies(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.is_production


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings instance."""
    return Settings()
