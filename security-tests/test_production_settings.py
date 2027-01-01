from __future__ import annotations

import pytest
from app.core.config import DEFAULT_DEV_SECRET, Settings
from app.core.errors import ApiError
from app.modules.orders import payments
from pydantic import ValidationError

VALID_FIELD_KEY = "a" * 64


def test_production_rejects_missing_or_short_secret() -> None:
    for secret in ("", "short", DEFAULT_DEV_SECRET):
        with pytest.raises(ValidationError, match="SMA_SECRET_KEY"):
            Settings(
                environment="production",
                secret_key=secret,
                field_encryption_key=VALID_FIELD_KEY,
            )


def test_production_accepts_long_secrets_and_a_valid_field_key() -> None:
    settings = Settings(
        environment="production",
        secret_key="s" * 32,
        field_encryption_key=VALID_FIELD_KEY,
        payment_provider="http_gateway",
        payment_gateway_base_url="https://gateway.example.com",
        payment_gateway_api_key="gw-key",
    )
    assert settings.secret_key == "s" * 32
    assert settings.field_encryption_key == VALID_FIELD_KEY


def test_production_rejects_local_simulator_and_insecure_gateway() -> None:
    with pytest.raises(ValidationError, match="local_simulator"):
        Settings(
            environment="production",
            secret_key="s" * 32,
            field_encryption_key=VALID_FIELD_KEY,
            payment_provider="local_simulator",
        )
    with pytest.raises(ValidationError, match="https"):
        Settings(
            environment="production",
            secret_key="s" * 32,
            field_encryption_key=VALID_FIELD_KEY,
            payment_provider="http_gateway",
            payment_gateway_base_url="http://gateway.example.com",
            payment_gateway_api_key="gw-key",
        )
    with pytest.raises(ValidationError, match="API_KEY"):
        Settings(
            environment="production",
            secret_key="s" * 32,
            field_encryption_key=VALID_FIELD_KEY,
            payment_provider="http_gateway",
            payment_gateway_base_url="https://gateway.example.com",
            payment_gateway_api_key="",
        )


@pytest.mark.parametrize("field_key", (None, "", "z" * 64, "a" * 62))
def test_production_rejects_missing_or_malformed_field_encryption_key(
    field_key: str | None,
) -> None:
    with pytest.raises(ValidationError, match="SMA_FIELD_ENCRYPTION_KEY"):
        Settings(
            environment="production",
            secret_key="s" * 32,
            field_encryption_key=field_key,
        )


def test_local_payment_simulator_fails_closed_in_production(monkeypatch) -> None:
    settings = Settings(
        environment="development",
        secret_key="s" * 32,
        field_encryption_key=VALID_FIELD_KEY,
        payment_provider="local_simulator",
    )
    object.__setattr__(settings, "environment", "production")
    monkeypatch.setattr(payments, "get_settings", lambda: settings)

    with pytest.raises(ApiError, match="disabled in production") as error:
        payments.get_provider()
    assert error.value.status_code == 503
    assert error.value.code == "payment_unavailable"
