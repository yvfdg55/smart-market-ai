"""Customer profile phone, product questions and seller answers.

Revision ID: 0006_profile_questions
Revises: 0005_customer_features
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_profile_questions"
down_revision: str | None = "0005_customer_features"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("phone", sa.String(length=32), nullable=True))

    op.create_table(
        "product_questions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("answer_body", sa.Text(), nullable=True),
        sa.Column("answered_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_product_questions_product_id", "product_questions", ["product_id"])
    op.create_index("ix_product_questions_store_id", "product_questions", ["store_id"])
    op.create_index("ix_product_questions_customer_id", "product_questions", ["customer_id"])


def downgrade() -> None:
    op.drop_index("ix_product_questions_customer_id", table_name="product_questions")
    op.drop_index("ix_product_questions_store_id", table_name="product_questions")
    op.drop_index("ix_product_questions_product_id", table_name="product_questions")
    op.drop_table("product_questions")
    op.drop_column("users", "phone")
