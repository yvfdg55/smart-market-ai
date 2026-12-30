"""Coupons and promotions: coupon tables, order discount columns and checks.

Revision ID: 0012_coupons_promotions
Revises: 0011_database_integrity
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012_coupons_promotions"
down_revision: str | None = "0011_database_integrity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "coupons",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("description_ar", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("description_en", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("discount_type", sa.String(length=8), nullable=False),
        sa.Column("discount_value", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EGP"),
        sa.Column("min_order_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("max_discount_cents", sa.BigInteger()),
        sa.Column("scope", sa.String(length=8), nullable=False, server_default="platform"),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="CASCADE")),
        sa.Column("usage_limit_total", sa.Integer()),
        sa.Column("usage_limit_per_customer", sa.Integer()),
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("discount_type IN ('fixed', 'percent')", name="ck_coupons_discount_type"),
        sa.CheckConstraint("discount_value > 0", name="ck_coupons_discount_positive"),
        sa.CheckConstraint(
            "discount_type <> 'percent' OR (discount_value >= 1 AND discount_value <= 100)",
            name="ck_coupons_percent_range",
        ),
        sa.CheckConstraint("min_order_cents >= 0", name="ck_coupons_min_order_nonnegative"),
        sa.CheckConstraint(
            "max_discount_cents IS NULL OR max_discount_cents > 0",
            name="ck_coupons_max_discount_positive",
        ),
        sa.CheckConstraint(
            "(scope = 'platform' AND store_id IS NULL) OR (scope = 'seller' AND store_id IS NOT NULL)",
            name="ck_coupons_scope_store",
        ),
        sa.CheckConstraint(
            "expires_at IS NULL OR starts_at IS NULL OR expires_at > starts_at",
            name="ck_coupons_window_order",
        ),
    )
    op.create_index("ix_coupons_code", "coupons", ["code"], unique=True)
    op.create_index("ix_coupons_store_id", "coupons", ["store_id"])
    op.create_index("ix_coupons_scope_store", "coupons", ["scope", "store_id"])

    op.create_table(
        "promotions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("coupon_id", sa.Uuid(), sa.ForeignKey("coupons.id", ondelete="CASCADE")),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="CASCADE")),
        sa.Column("name", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("coupon_id", name="uq_promotions_coupon"),
    )
    op.create_index("ix_promotions_coupon_id", "promotions", ["coupon_id"])

    op.create_table(
        "promotion_products",
        sa.Column(
            "promotion_id",
            sa.Uuid(),
            sa.ForeignKey("promotions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_promotion_products_product_id", "promotion_products", ["product_id"])

    op.create_table(
        "promotion_categories",
        sa.Column(
            "promotion_id",
            sa.Uuid(),
            sa.ForeignKey("promotions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "category_id",
            sa.Uuid(),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_promotion_categories_category_id", "promotion_categories", ["category_id"])

    op.create_table(
        "coupon_redemptions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("coupon_id", sa.Uuid(), sa.ForeignKey("coupons.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("discount_cents", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("coupon_id", "order_id", name="uq_coupon_redemptions_coupon_order"),
        sa.CheckConstraint("discount_cents > 0", name="ck_coupon_redemptions_positive"),
    )
    op.create_index("ix_coupon_redemptions_coupon_id", "coupon_redemptions", ["coupon_id"])
    op.create_index("ix_coupon_redemptions_customer_id", "coupon_redemptions", ["customer_id"])
    op.create_index("ix_coupon_redemptions_order_id", "coupon_redemptions", ["order_id"])
    op.create_index("ix_coupon_redemptions_coupon_customer", "coupon_redemptions", ["coupon_id", "customer_id"])

    op.add_column("orders", sa.Column("discount_cents", sa.BigInteger(), nullable=False, server_default="0"))
    op.add_column("orders", sa.Column("coupon_id", sa.Uuid(), sa.ForeignKey("coupons.id", ondelete="SET NULL")))
    op.add_column("orders", sa.Column("coupon_code", sa.String(length=40)))
    op.drop_constraint("ck_orders_total_consistent", "orders", type_="check")
    op.create_check_constraint(
        "ck_orders_total_consistent",
        "orders",
        "total_cents = subtotal_cents + shipping_cents - discount_cents",
    )
    op.create_check_constraint("ck_orders_discount_nonnegative", "orders", "discount_cents >= 0")

    op.add_column("suborders", sa.Column("discount_cents", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_check_constraint("ck_suborders_discount_nonnegative", "suborders", "discount_cents >= 0")
    op.create_check_constraint(
        "ck_suborders_total_consistent",
        "suborders",
        "total_cents = subtotal_cents + shipping_cents - discount_cents",
    )
    op.create_check_constraint("ck_suborders_discount_within_subtotal", "suborders", "discount_cents <= subtotal_cents")


def downgrade() -> None:
    op.drop_constraint("ck_suborders_discount_within_subtotal", "suborders", type_="check")
    op.drop_constraint("ck_suborders_total_consistent", "suborders", type_="check")
    op.drop_constraint("ck_suborders_discount_nonnegative", "suborders", type_="check")
    op.drop_column("suborders", "discount_cents")

    op.drop_constraint("ck_orders_discount_nonnegative", "orders", type_="check")
    op.drop_constraint("ck_orders_total_consistent", "orders", type_="check")
    op.create_check_constraint("ck_orders_total_consistent", "orders", "total_cents = subtotal_cents + shipping_cents")
    op.drop_column("orders", "coupon_code")
    op.drop_column("orders", "coupon_id")
    op.drop_column("orders", "discount_cents")

    op.drop_index("ix_coupon_redemptions_coupon_customer", table_name="coupon_redemptions")
    op.drop_index("ix_coupon_redemptions_order_id", table_name="coupon_redemptions")
    op.drop_index("ix_coupon_redemptions_customer_id", table_name="coupon_redemptions")
    op.drop_index("ix_coupon_redemptions_coupon_id", table_name="coupon_redemptions")
    op.drop_table("coupon_redemptions")
    op.drop_index("ix_promotion_categories_category_id", table_name="promotion_categories")
    op.drop_table("promotion_categories")
    op.drop_index("ix_promotion_products_product_id", table_name="promotion_products")
    op.drop_table("promotion_products")
    op.drop_index("ix_promotions_coupon_id", table_name="promotions")
    op.drop_table("promotions")
    op.drop_index("ix_coupons_scope_store", table_name="coupons")
    op.drop_index("ix_coupons_store_id", table_name="coupons")
    op.drop_index("ix_coupons_code", table_name="coupons")
    op.drop_table("coupons")
