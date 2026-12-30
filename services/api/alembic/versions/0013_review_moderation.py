"""Review moderation: verified flag, status, images, votes, reports, moderation history.

Revision ID: 0013_review_moderation
Revises: 0012_coupons_promotions
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013_review_moderation"
down_revision: str | None = "0012_coupons_promotions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "product_reviews",
        sa.Column("is_verified_purchase", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "product_reviews",
        sa.Column("status", sa.String(length=16), nullable=False, server_default="published"),
    )
    op.create_check_constraint(
        "ck_product_reviews_status",
        "product_reviews",
        "status IN ('published', 'hidden', 'rejected')",
    )
    op.create_index("ix_product_reviews_product_status", "product_reviews", ["product_id", "status"])

    op.create_table(
        "review_images",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "review_id",
            sa.Uuid(),
            sa.ForeignKey("product_reviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("media_id", sa.Uuid(), sa.ForeignKey("media_assets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("review_id", "media_id", name="uq_review_images_review_media"),
    )
    op.create_index("ix_review_images_review_id", "review_images", ["review_id"])

    op.create_table(
        "review_votes",
        sa.Column(
            "review_id",
            sa.Uuid(),
            sa.ForeignKey("product_reviews.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("is_helpful", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_review_votes_user_id", "review_votes", ["user_id"])

    op.create_table(
        "review_moderation",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            primary_key=True,
            autoincrement=True,
        ),
        sa.Column(
            "review_id",
            sa.Uuid(),
            sa.ForeignKey("product_reviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(length=16)),
        sa.Column("to_status", sa.String(length=16), nullable=False),
        sa.Column("moderator_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("note", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_review_moderation_review_id", "review_moderation", ["review_id"])
    op.create_index("ix_review_moderation_review_created", "review_moderation", ["review_id", "created_at"])

    op.create_table(
        "review_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "review_id",
            sa.Uuid(),
            sa.ForeignKey("product_reviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reporter_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("resolved_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("review_id", "reporter_id", name="uq_review_reports_review_reporter"),
        sa.CheckConstraint("status IN ('open', 'resolved', 'dismissed')", name="ck_review_reports_status"),
    )
    op.create_index("ix_review_reports_review_id", "review_reports", ["review_id"])
    op.create_index("ix_review_reports_reporter_id", "review_reports", ["reporter_id"])
    op.create_index("ix_review_reports_status_created", "review_reports", ["status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_review_reports_status_created", table_name="review_reports")
    op.drop_index("ix_review_reports_reporter_id", table_name="review_reports")
    op.drop_index("ix_review_reports_review_id", table_name="review_reports")
    op.drop_table("review_reports")
    op.drop_index("ix_review_moderation_review_created", table_name="review_moderation")
    op.drop_index("ix_review_moderation_review_id", table_name="review_moderation")
    op.drop_table("review_moderation")
    op.drop_index("ix_review_votes_user_id", table_name="review_votes")
    op.drop_table("review_votes")
    op.drop_index("ix_review_images_review_id", table_name="review_images")
    op.drop_table("review_images")
    op.drop_index("ix_product_reviews_product_status", table_name="product_reviews")
    op.drop_constraint("ck_product_reviews_status", "product_reviews", type_="check")
    op.drop_column("product_reviews", "status")
    op.drop_column("product_reviews", "is_verified_purchase")
