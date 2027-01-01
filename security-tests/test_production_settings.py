from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import DEFAULT_DEV_SECRET, Settings

VALID_FIELD_KEY = "a" * 64


def test_production_rejects_missing_or_short_secret() -> None:
    for secret in ("", "short", DEFAULT_DEV_SECRET):
        with pytest.raises(ValidationError, match="SMA_SECRET_KEY"):
            Settings(environment="production", secret_key=secret, field_encryption_key=VALID_FIELD_KEY)


def test_production_accepts_long_secrets_and_a_valid_field_key() -> None:
    settings = Settings(
        environment="production",
        secret_key="s" * 32,
        field_encryption_key=VALID_FIELD_KEY,
    )
    assert settings.secret_key == "s" * 32
    assert settings.field_encryption_key == VALID_FIELD_KEY


@pytest.mark.parametrize("field_key", (None, "", "z" * 64, "a" * 62))
def test_production_rejects_missing_or_malformed_field_encryption_key(field_key: str | None) -> None:
    with pytest.raises(ValidationError, match="SMA_FIELD_ENCRYPTION_KEY"):
        Settings(environment="production", secret_key="s" * 32, field_encryption_key=field_key)
