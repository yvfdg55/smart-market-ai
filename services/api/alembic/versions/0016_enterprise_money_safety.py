"""Enterprise money safety: reservations, refunds, payment idempotency.

Adds ``stock_reservations`` and ``refunds``, payment attempt/idempotency
columns, order payment deadlines, and return quantity/refund tracking so
stock holds, provider refunds and partial returns are durable and
exactly-once.

Revision ID: 0016_enterprise_money_safety
Revises: 0015_mfa_pending_secret
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_enterprise_money_safety"
down_revision: str | None = "0015_mfa_pending_secret"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("payment_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payments", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.add_column("payments", sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("payments", sa.Column("decline_code", sa.String(length=80), nullable=True))
    op.add_column("payments", sa.Column("refunded_cents", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_unique_constraint("uq_payments_idempotency_key", "payments", ["idempotency_key"])
    op.create_check_constraint("ck_payments_attempts_positive", "payments", "attempts >= 1")
    op.create_check_constraint(
        "ck_payments_status_valid",
        "payments",
        "status IN ('pending', 'captured', 'failed', 'requires_action', 'refunded', 'partially_refunded')",
    )

    op.add_column("return_requests", sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"))
    op.add_column(
        "return_requests", sa.Column("refund_amount_cents", sa.BigInteger(), nullable=False, server_default="0")
    )
    op.create_check_constraint("ck_return_requests_quantity_positive", "return_requests", "quantity > 0")
    op.create_check_constraint(
        "ck_return_requests_refund_nonnegative", "return_requests", "refund_amount_cents >= 0"
    )
    op.create_check_constraint(
        "ck_return_requests_status_valid",
        "return_requests",
        "status IN ('requested', 'approved', 'rejected', 'refunded', 'refund_failed')",
    )
    op.create_index(
        "ix_return_requests_order_item_status", "return_requests", ["order_item_id", "status"], unique=False
    )

    op.create_table(
        "stock_reservations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("order_item_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("variant_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_stock_reservations_quantity_positive"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_item_id"], ["order_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["variant_id"], ["product_variants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_stock_reservations_order_id", "stock_reservations", ["order_id"], unique=False)
    op.create_index("ix_stock_reservations_expires", "stock_reservations", ["expires_at"], unique=False)
    op.create_index(
        "ix_stock_reservations_order_item_id", "stock_reservations", ["order_item_id"], unique=False
    )
    op.create_index("ix_stock_reservations_store_id", "stock_reservations", ["store_id"], unique=False)
    op.create_index("ix_stock_reservations_product_id", "stock_reservations", ["product_id"], unique=False)

    op.create_table(
        "refunds",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("suborder_id", sa.Uuid(), nullable=True),
        sa.Column("return_request_id", sa.Uuid(), nullable=True),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("provider", sa.String(length=30), nullable=False),
        sa.Column("provider_ref", sa.String(length=80), nullable=True),
        sa.Column("decline_code", sa.String(length=80), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount_cents > 0", name="ck_refunds_amount_positive"),
        sa.CheckConstraint("status IN ('pending', 'refunded', 'failed')", name="ck_refunds_status_valid"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["return_request_id"], ["return_requests.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["suborder_id"], ["suborders.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_refunds_idempotency_key"),
    )
    op.create_index("ix_refunds_order_created", "refunds", ["order_id", "created_at"], unique=False)
    op.create_index("ix_refunds_payment_id", "refunds", ["payment_id"], unique=False)
    op.create_index("ix_refunds_suborder_id", "refunds", ["suborder_id"], unique=False)
    op.create_index("ix_refunds_return_request_id", "refunds", ["return_request_id"], unique=False)


def downgrade() -> None:
    op.drop_table("refunds")
    op.drop_table("stock_reservations")
    op.drop_index("ix_return_requests_order_item_status", table_name="return_requests")
    op.drop_constraint("ck_return_requests_status_valid", "return_requests", type_="check")
    op.drop_constraint("ck_return_requests_refund_nonnegative", "return_requests", type_="check")
    op.drop_constraint("ck_return_requests_quantity_positive", "return_requests", type_="check")
    op.drop_column("return_requests", "refund_amount_cents")
    op.drop_column("return_requests", "quantity")
    op.drop_constraint("ck_payments_status_valid", "payments", type_="check")
    op.drop_constraint("ck_payments_attempts_positive", "payments", type_="check")
    op.drop_constraint("uq_payments_idempotency_key", "payments", type_="unique")
    op.drop_column("payments", "refunded_cents")
    op.drop_column("payments", "decline_code")
    op.drop_column("payments", "attempts")
    op.drop_column("payments", "idempotency_key")
    op.drop_column("orders", "payment_expires_at")
