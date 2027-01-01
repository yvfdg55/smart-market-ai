from __future__ import annotations

import pytest
from app.core.field_encryption import (
    EncryptedString,
    FieldEncryptionError,
    decrypt_field,
    encrypt_field,
)

TEST_KEY = "4f" * 32


def test_field_encryption_round_trip_uses_randomized_authenticated_ciphertext() -> None:
    secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
    encrypted_one = encrypt_field(secret, TEST_KEY)
    encrypted_two = encrypt_field(secret, TEST_KEY)

    assert encrypted_one is not None and encrypted_one.startswith("enc:v1:")
    assert encrypted_two is not None and encrypted_two.startswith("enc:v1:")
    assert encrypted_one != encrypted_two
    assert secret not in encrypted_one
    assert decrypt_field(encrypted_one, TEST_KEY) == secret
    assert decrypt_field(None, TEST_KEY) is None


def test_field_encryption_rejects_tampering_and_wrong_key() -> None:
    encrypted = encrypt_field("top-secret-totp", TEST_KEY)
    assert encrypted is not None
    replacement = "00" if encrypted[-1] != "0" else "01"
    tampered = encrypted[:-1] + replacement

    with pytest.raises(FieldEncryptionError, match="authenticated"):
        decrypt_field(tampered, TEST_KEY)
    with pytest.raises(FieldEncryptionError, match="authenticated"):
        decrypt_field(encrypted, "5a" * 32)


def test_field_encryption_rejects_missing_or_malformed_key() -> None:
    with pytest.raises(FieldEncryptionError, match="64-character hexadecimal"):
        encrypt_field("secret", "not-a-64-character-hex-key")
    with pytest.raises(FieldEncryptionError, match="32 bytes"):
        encrypt_field("secret", "00" * 31)


def test_sqlalchemy_type_has_room_for_ciphertext_and_preserves_legacy_reading() -> None:
    column_type = EncryptedString()
    assert column_type.impl.length == 256
    assert (
        column_type.process_result_value("legacy-plaintext", None) == "legacy-plaintext"
    )


def test_migration_encrypts_existing_secrets_and_downgrade_refuses_plaintext() -> None:
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, text

    migration_path = (
        Path(__file__).parents[1]
        / "services/api/alembic/versions/0014_encrypt_mfa_secrets.py"
    )
    spec = importlib.util.spec_from_file_location(
        "mfa_encryption_migration", migration_path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
    with engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE users (id TEXT PRIMARY KEY, mfa_secret VARCHAR(64))")
        )
        connection.execute(
            text("INSERT INTO users (id, mfa_secret) VALUES (:id, :secret)"),
            {"id": "test-user", "secret": secret},
        )
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration.upgrade()
        stored = connection.execute(
            text("SELECT mfa_secret FROM users WHERE id='test-user'")
        ).scalar_one()
        assert stored.startswith("enc:v1:")
        assert decrypt_field(stored) == secret

        with (
            Operations.context(context),
            pytest.raises(RuntimeError, match="expose MFA TOTP secrets as plaintext"),
        ):
            migration.downgrade()
        unchanged = connection.execute(
            text("SELECT mfa_secret FROM users WHERE id='test-user'")
        ).scalar_one()
        assert unchanged == stored
        assert decrypt_field(unchanged) == secret
    engine.dispose()


def test_pending_mfa_migration_adds_and_drops_only_the_pending_column() -> None:
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect, text

    migration_path = (
        Path(__file__).parents[1]
        / "services/api/alembic/versions/0015_mfa_pending_secret.py"
    )
    spec = importlib.util.spec_from_file_location(
        "mfa_pending_secret_migration", migration_path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE users (id TEXT PRIMARY KEY, mfa_secret VARCHAR(256))")
        )
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration.upgrade()
        columns_after_upgrade = {
            column["name"] for column in inspect(connection).get_columns("users")
        }
        assert "mfa_pending_secret" in columns_after_upgrade

        with Operations.context(context):
            migration.downgrade()
        columns_after_downgrade = {
            column["name"] for column in inspect(connection).get_columns("users")
        }
        assert "mfa_secret" in columns_after_downgrade
        assert "mfa_pending_secret" not in columns_after_downgrade
    engine.dispose()
