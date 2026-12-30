"""Agent runs, step traces, proposals, scoped memory and visual fingerprints.

Revision ID: 0010_agents
Revises: 0009_auth_recovery_idempotency
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_agents"
down_revision: str | None = "0009_auth_recovery_idempotency"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("parent_run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id", ondelete="SET NULL")),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("agent", sa.String(length=40), nullable=False),
        sa.Column("requester_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("requester_role", sa.String(length=32)),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL")),
        sa.Column("scope", sa.String(length=16), nullable=False, server_default="public"),
        sa.Column("task", sa.Text(), nullable=False, server_default=""),
        sa.Column("input", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="running"),
        sa.Column("result", sa.JSON()),
        sa.Column("provenance", sa.JSON()),
        sa.Column("flags", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("steps_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_agent_runs_parent_run_id", "agent_runs", ["parent_run_id"])
    op.create_index("ix_agent_runs_trace_id", "agent_runs", ["trace_id"])
    op.create_index("ix_agent_runs_requester_created", "agent_runs", ["requester_id", "created_at"])
    op.create_index("ix_agent_runs_store_created", "agent_runs", ["store_id", "created_at"])
    op.create_index("ix_agent_runs_agent_created", "agent_runs", ["agent", "created_at"])

    op.create_table(
        "agent_steps",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            primary_key=True,
            autoincrement=True,
        ),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("index", sa.Integer(), nullable=False),
        sa.Column("node", sa.String(length=60), nullable=False),
        sa.Column("tool", sa.String(length=60)),
        sa.Column("effect", sa.String(length=16)),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ok"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("details", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_agent_steps_run_index", "agent_steps", ["run_id", "index"])

    op.create_table(
        "agent_proposals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id", ondelete="SET NULL")),
        sa.Column("agent", sa.String(length=40), nullable=False),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL")),
        sa.Column("requester_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("kind", sa.String(length=48), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("payload", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("reasons", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.String(length=400)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_agent_proposals_run_id", "agent_proposals", ["run_id"])
    op.create_index("ix_agent_proposals_store_status", "agent_proposals", ["store_id", "status"])
    op.create_index("ix_agent_proposals_requester_created", "agent_proposals", ["requester_id", "created_at"])

    op.create_table(
        "agent_memory",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("agent", sa.String(length=40), nullable=False),
        sa.Column("scope_kind", sa.String(length=16), nullable=False),
        sa.Column("scope_id", sa.String(length=64), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("agent", "scope_kind", "scope_id", "key", name="uq_agent_memory_key"),
    )

    op.create_table(
        "product_visual_embeddings",
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("media_id", sa.Uuid(), sa.ForeignKey("media_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model", sa.String(length=40), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_product_visual_embeddings_store", "product_visual_embeddings", ["store_id"])


def downgrade() -> None:
    op.drop_index("ix_product_visual_embeddings_store", table_name="product_visual_embeddings")
    op.drop_table("product_visual_embeddings")
    op.drop_table("agent_memory")
    op.drop_index("ix_agent_proposals_requester_created", table_name="agent_proposals")
    op.drop_index("ix_agent_proposals_store_status", table_name="agent_proposals")
    op.drop_index("ix_agent_proposals_run_id", table_name="agent_proposals")
    op.drop_table("agent_proposals")
    op.drop_index("ix_agent_steps_run_index", table_name="agent_steps")
    op.drop_table("agent_steps")
    op.drop_index("ix_agent_runs_agent_created", table_name="agent_runs")
    op.drop_index("ix_agent_runs_store_created", table_name="agent_runs")
    op.drop_index("ix_agent_runs_requester_created", table_name="agent_runs")
    op.drop_index("ix_agent_runs_trace_id", table_name="agent_runs")
    op.drop_index("ix_agent_runs_parent_run_id", table_name="agent_runs")
    op.drop_table("agent_runs")
