"""Encrypt existing MFA TOTP secrets at rest using the configured field key.

Revision ID: 0014_encrypt_mfa_secrets
Revises: 0013_review_moderation
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.config import get_settings
from app.core.field_encryption import decrypt_field, encrypt_field

revision: str = "0014_encrypt_mfa_secrets"
down_revision: str | None = "0013_review_moderation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _key() -> str:
    key = get_settings().field_encryption_key
    if not key:
        raise RuntimeError("SMA_FIELD_ENCRYPTION_KEY is required to migrate MFA secrets")
    return key


def upgrade() -> None:
    key = _key()
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.alter_column(
            "users",
            "mfa_secret",
            existing_type=sa.String(length=64),
            type_=sa.String(length=256),
            existing_nullable=True,
        )

    rows = bind.execute(sa.text("SELECT id, mfa_secret FROM users WHERE mfa_secret IS NOT NULL")).all()
    for user_id, secret in rows:
        encrypted = encrypt_field(secret, key)
        bind.execute(
            sa.text("UPDATE users SET mfa_secret = :secret WHERE id = :user_id"),
            {"secret": encrypted, "user_id": user_id},
        )


def downgrade() -> None:
    key = _key()
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, mfa_secret FROM users WHERE mfa_secret IS NOT NULL")).all()
    for user_id, secret in rows:
        plaintext = decrypt_field(secret, key)
        bind.execute(
            sa.text("UPDATE users SET mfa_secret = :secret WHERE id = :user_id"),
            {"secret": plaintext, "user_id": user_id},
        )
    if bind.dialect.name == "postgresql":
        op.alter_column(
            "users",
            "mfa_secret",
            existing_type=sa.String(length=256),
            type_=sa.String(length=64),
            existing_nullable=True,
        )
