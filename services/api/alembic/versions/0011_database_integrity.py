"""Database integrity: checks, indexes, inventory movements, status history, double-entry ledger.

Revision ID: 0011_database_integrity
Revises: 0010_agents
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0011_database_integrity"
down_revision: str | None = "0010_agents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- check constraints on existing tables ---------------------------------
    checks = [
        ("orders", "ck_orders_subtotal_nonnegative", "subtotal_cents >= 0"),
        ("orders", "ck_orders_shipping_nonnegative", "shipping_cents >= 0"),
        ("orders", "ck_orders_total_nonnegative", "total_cents >= 0"),
        ("orders", "ck_orders_total_consistent", "total_cents = subtotal_cents + shipping_cents"),
        ("suborders", "ck_suborders_subtotal_nonnegative", "subtotal_cents >= 0"),
        ("suborders", "ck_suborders_shipping_nonnegative", "shipping_cents >= 0"),
        ("suborders", "ck_suborders_commission_nonnegative", "commission_cents >= 0"),
        ("suborders", "ck_suborders_seller_net_nonnegative", "seller_net_cents >= 0"),
        (
            "suborders",
            "ck_suborders_commission_rate_range",
            "commission_rate_bps >= 0 AND commission_rate_bps <= 10000",
        ),
        ("order_items", "ck_order_items_unit_price_nonnegative", "unit_price_cents >= 0"),
        ("order_items", "ck_order_items_quantity_positive", "quantity > 0"),
        (
            "order_items",
            "ck_order_items_line_consistent",
            "line_total_cents = unit_price_cents * quantity",
        ),
        ("payments", "ck_payments_amount_positive", "amount_cents > 0"),
        ("products", "ck_products_price_nonnegative", "price_cents >= 0"),
        ("products", "ck_products_stock_nonnegative", "stock_quantity >= 0"),
        (
            "product_variants",
            "ck_product_variants_price_nonnegative",
            "price_cents IS NULL OR price_cents >= 0",
        ),
        ("product_variants", "ck_product_variants_stock_nonnegative", "stock_quantity >= 0"),
        ("cart_items", "ck_cart_items_quantity_positive", "quantity > 0"),
        ("product_reviews", "ck_product_reviews_rating_range", "rating >= 1 AND rating <= 5"),
        (
            "platform_settings",
            "ck_platform_settings_commission_range",
            "commission_rate_bps >= 0 AND commission_rate_bps <= 10000",
        ),
        (
            "users",
            "ck_users_role_valid",
            "role IN ('SUPER_ADMIN', 'ADMIN', 'SELLER', 'CUSTOMER', 'SUPPORT', 'AI_AGENT')",
        ),
    ]
    for table, name, condition in checks:
        op.create_check_constraint(name, table, condition)

    # --- indexes for frequent query paths -------------------------------------
    indexes = [
        ("ix_orders_customer_created", "orders", ["customer_id", "created_at"]),
        ("ix_orders_status_created", "orders", ["status", "created_at"]),
        ("ix_suborders_store_status", "suborders", ["store_id", "status"]),
        ("ix_payments_order_status", "payments", ["order_id", "status"]),
        ("ix_ledger_entries_store_created", "ledger_entries", ["store_id", "created_at"]),
        ("ix_ledger_entries_order_id", "ledger_entries", ["order_id"]),
        ("ix_products_store_status", "products", ["store_id", "status"]),
        ("ix_products_category_status", "products", ["category_id", "status"]),
        ("ix_product_reviews_product_created", "product_reviews", ["product_id", "created_at"]),
        ("ix_notifications_user_read", "notifications", ["user_id", "is_read"]),
    ]
    for name, table, columns in indexes:
        op.create_index(name, table, columns)

    # --- inventory movements + order status history ---------------------------
    op.create_table(
        "inventory_movements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", sa.Uuid(), sa.ForeignKey("product_variants.id", ondelete="SET NULL")),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("orders.id", ondelete="SET NULL")),
        sa.Column("order_item_id", sa.Uuid(), sa.ForeignKey("order_items.id", ondelete="SET NULL")),
        sa.Column("movement_type", sa.String(length=16), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "movement_type IN ('initial', 'adjustment', 'sale', 'return')",
            name="ck_inventory_movements_type",
        ),
        sa.CheckConstraint("quantity_delta <> 0", name="ck_inventory_movements_nonzero"),
    )
    op.create_index("ix_inventory_movements_store_id", "inventory_movements", ["store_id"])
    op.create_index("ix_inventory_movements_product_id", "inventory_movements", ["product_id"])
    op.create_index("ix_inventory_movements_variant_id", "inventory_movements", ["variant_id"])
    op.create_index("ix_inventory_movements_order_id", "inventory_movements", ["order_id"])
    op.create_index("ix_inventory_movements_order_item_id", "inventory_movements", ["order_item_id"])
    op.create_index("ix_inventory_movements_store_created", "inventory_movements", ["store_id", "created_at"])
    op.create_index("ix_inventory_movements_product_created", "inventory_movements", ["product_id", "created_at"])

    op.create_table(
        "order_status_history",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            primary_key=True,
            autoincrement=True,
        ),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("suborder_id", sa.Uuid(), sa.ForeignKey("suborders.id", ondelete="CASCADE")),
        sa.Column("from_status", sa.String(length=24)),
        sa.Column("to_status", sa.String(length=24), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("note", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_order_status_history_order_id", "order_status_history", ["order_id"])
    op.create_index("ix_order_status_history_order_created", "order_status_history", ["order_id", "created_at"])
    op.create_index(
        "ix_order_status_history_suborder_created",
        "order_status_history",
        ["suborder_id", "created_at"],
    )

    # --- double-entry ledger --------------------------------------------------
    op.create_table(
        "ledger_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EGP"),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("account_type", sa.String(length=16), nullable=False),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("code", "currency", name="uq_ledger_accounts_code_currency"),
        sa.CheckConstraint(
            "account_type IN ('asset', 'liability', 'revenue', 'expense', 'equity')",
            name="ck_ledger_accounts_type",
        ),
    )
    op.create_index("ix_ledger_accounts_store_id", "ledger_accounts", ["store_id"])

    op.create_table(
        "ledger_transactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("orders.id", ondelete="SET NULL")),
        sa.Column("suborder_id", sa.Uuid(), sa.ForeignKey("suborders.id", ondelete="SET NULL")),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL")),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("memo", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('sale', 'refund')", name="ck_ledger_transactions_kind"),
    )
    op.create_index("ix_ledger_transactions_order_id", "ledger_transactions", ["order_id"])
    op.create_index("ix_ledger_transactions_store_id", "ledger_transactions", ["store_id"])
    op.create_index("ix_ledger_transactions_store_created", "ledger_transactions", ["store_id", "created_at"])

    op.create_table(
        "ledger_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "transaction_id",
            sa.Uuid(),
            sa.ForeignKey("ledger_transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("ledger_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("side IN ('debit', 'credit')", name="ck_ledger_lines_side"),
        sa.CheckConstraint("amount_cents > 0", name="ck_ledger_lines_positive"),
    )
    op.create_index("ix_ledger_lines_transaction_id", "ledger_lines", ["transaction_id"])
    op.create_index("ix_ledger_lines_account_id", "ledger_lines", ["account_id"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Posted journal entries are immutable at the database level.
        op.execute(
            """
            CREATE OR REPLACE FUNCTION ledger_block_mutation() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'posted ledger records are immutable (% on %)', TG_OP, TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        for table in ("ledger_transactions", "ledger_lines"):
            op.execute(
                f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION ledger_block_mutation()"
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in ("ledger_lines", "ledger_transactions"):
            op.execute(f"DROP TRIGGER IF EXISTS {table}_immutable ON {table}")
        op.execute("DROP FUNCTION IF EXISTS ledger_block_mutation()")

    op.drop_index("ix_ledger_lines_account_id", table_name="ledger_lines")
    op.drop_index("ix_ledger_lines_transaction_id", table_name="ledger_lines")
    op.drop_table("ledger_lines")
    op.drop_index("ix_ledger_transactions_store_created", table_name="ledger_transactions")
    op.drop_index("ix_ledger_transactions_store_id", table_name="ledger_transactions")
    op.drop_index("ix_ledger_transactions_order_id", table_name="ledger_transactions")
    op.drop_table("ledger_transactions")
    op.drop_index("ix_ledger_accounts_store_id", table_name="ledger_accounts")
    op.drop_table("ledger_accounts")

    op.drop_index("ix_order_status_history_suborder_created", table_name="order_status_history")
    op.drop_index("ix_order_status_history_order_created", table_name="order_status_history")
    op.drop_index("ix_order_status_history_order_id", table_name="order_status_history")
    op.drop_table("order_status_history")

    op.drop_index("ix_inventory_movements_product_created", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_store_created", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_order_item_id", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_order_id", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_variant_id", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_product_id", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_store_id", table_name="inventory_movements")
    op.drop_table("inventory_movements")

    op.drop_index("ix_notifications_user_read", table_name="notifications")
    op.drop_index("ix_product_reviews_product_created", table_name="product_reviews")
    op.drop_index("ix_products_category_status", table_name="products")
    op.drop_index("ix_products_store_status", table_name="products")
    op.drop_index("ix_ledger_entries_order_id", table_name="ledger_entries")
    op.drop_index("ix_ledger_entries_store_created", table_name="ledger_entries")
    op.drop_index("ix_payments_order_status", table_name="payments")
    op.drop_index("ix_suborders_store_status", table_name="suborders")
    op.drop_index("ix_orders_status_created", table_name="orders")
    op.drop_index("ix_orders_customer_created", table_name="orders")

    for table, name in (
        ("users", "ck_users_role_valid"),
        ("platform_settings", "ck_platform_settings_commission_range"),
        ("product_reviews", "ck_product_reviews_rating_range"),
        ("cart_items", "ck_cart_items_quantity_positive"),
        ("product_variants", "ck_product_variants_stock_nonnegative"),
        ("product_variants", "ck_product_variants_price_nonnegative"),
        ("products", "ck_products_stock_nonnegative"),
        ("products", "ck_products_price_nonnegative"),
        ("payments", "ck_payments_amount_positive"),
        ("order_items", "ck_order_items_line_consistent"),
        ("order_items", "ck_order_items_quantity_positive"),
        ("order_items", "ck_order_items_unit_price_nonnegative"),
        ("suborders", "ck_suborders_commission_rate_range"),
        ("suborders", "ck_suborders_seller_net_nonnegative"),
        ("suborders", "ck_suborders_commission_nonnegative"),
        ("suborders", "ck_suborders_shipping_nonnegative"),
        ("suborders", "ck_suborders_subtotal_nonnegative"),
        ("orders", "ck_orders_total_consistent"),
        ("orders", "ck_orders_total_nonnegative"),
        ("orders", "ck_orders_shipping_nonnegative"),
        ("orders", "ck_orders_subtotal_nonnegative"),
    ):
        op.drop_constraint(name, table, type_="check")
