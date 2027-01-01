"""Add DB-enforced idempotency for posted ledger transactions.

Revision ID: 0018_ledger_idempotency
Revises: 0017_inventory_movement_types
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_ledger_idempotency"
down_revision: str | None = "0017_inventory_movement_types"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ledger_transactions", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.create_unique_constraint(
        "uq_ledger_transactions_idempotency_key", "ledger_transactions", ["idempotency_key"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_ledger_transactions_idempotency_key", "ledger_transactions", type_="unique")
    op.drop_column("ledger_transactions", "idempotency_key")
