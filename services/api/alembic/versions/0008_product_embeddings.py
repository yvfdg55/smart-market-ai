"""Product embeddings for local semantic search (pgvector).

Revision ID: 0008_product_embeddings
Revises: 0007_platform_settings
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008_product_embeddings"
down_revision: str | None = "0007_platform_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
        CREATE TABLE product_embeddings (
            product_id uuid PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
            store_id uuid NOT NULL REFERENCES stores(id) ON DELETE CASCADE,
            model varchar(64) NOT NULL,
            dimensions integer NOT NULL DEFAULT 384,
            embedding vector(384) NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_product_embeddings_store_id ON product_embeddings (store_id)")
    # Approximate nearest-neighbour index for cosine distance (pgvector >= 0.5).
    op.execute(
        "CREATE INDEX ix_product_embeddings_embedding_hnsw "
        "ON product_embeddings USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_product_embeddings_embedding_hnsw")
    op.execute("DROP INDEX IF EXISTS ix_product_embeddings_store_id")
    op.execute("DROP TABLE IF EXISTS product_embeddings")
