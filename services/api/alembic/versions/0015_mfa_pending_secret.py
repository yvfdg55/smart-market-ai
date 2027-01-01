"""Add encrypted storage for an MFA factor pending user confirmation.

Revision ID: 0015_mfa_pending_secret
Revises: 0014_encrypt_mfa_secrets
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0015_mfa_pending_secret"
down_revision: str | None = "0014_encrypt_mfa_secrets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_pending_secret", sa.String(length=256), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "mfa_pending_secret")
