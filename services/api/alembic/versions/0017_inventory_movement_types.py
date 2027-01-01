"""Align inventory movement check constraint with reservation lifecycle.

Migration 0011 created ``inventory_movements`` with a check constraint that
only allowed ``initial``, ``adjustment``, ``sale`` and ``return``. The
reservation lifecycle added later (migration 0016 and
``app.modules.inventory.service``) records ``reserve``, ``release`` and
``expire`` movements, which the stale constraint rejects on PostgreSQL.
This migration replaces the constraint with the full set declared by the
``InventoryMovement`` model, keeping the constraint itself enforced.

Revision ID: 0017_inventory_movement_types
Revises: 0016_enterprise_money_safety
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0017_inventory_movement_types"
down_revision: str | None = "0016_enterprise_money_safety"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_TYPES = "movement_type IN ('initial', 'adjustment', 'sale', 'return')"
_NEW_TYPES = (
    "movement_type IN ('initial', 'adjustment', 'sale', 'return', "
    "'reserve', 'release', 'expire')"
)


def upgrade() -> None:
    op.drop_constraint("ck_inventory_movements_type", "inventory_movements", type_="check")
    op.create_check_constraint("ck_inventory_movements_type", "inventory_movements", _NEW_TYPES)


def downgrade() -> None:
    # Guard: rows recorded with the newer types would violate the old
    # constraint, so refuse the downgrade while any such movement exists.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM inventory_movements
                WHERE movement_type IN ('reserve', 'release', 'expire')
            ) THEN
                RAISE EXCEPTION
                    'cannot downgrade 0017: reserve/release/expire movements exist';
            END IF;
        END $$;
        """
    )
    op.drop_constraint("ck_inventory_movements_type", "inventory_movements", type_="check")
    op.create_check_constraint("ck_inventory_movements_type", "inventory_movements", _OLD_TYPES)
