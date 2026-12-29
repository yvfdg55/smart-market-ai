"""Application configuration.

Every value comes from the environment (prefix ``SMA_``) or from a local
``.env`` file that is never committed. No secret lives in source code.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    @field_validator("redis_url", "migration_database_url", mode="before")
    @classmethod
    def _empty_string_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings instance."""
    return Settings()
