"""Vector storage for product embeddings (pgvector on PostgreSQL, JSON on SQLite tests)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Uuid, func
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator, UserDefinedType

from app.core.db import Base
from app.modules.ai.embeddings import EMBEDDING_DIM

# The SQLite fallback stores ``[1, 2, 3]`` as JSON; PostgreSQL uses pgvector's
# native ``vector(384)`` column so distance operators work inside the database.
_SQLITE_FALLBACK = JSON()


class PgVector(UserDefinedType):
    """Minimal SQLAlchemy type that renders ``vector(n)`` on PostgreSQL."""

    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **kw: object) -> str:
        return f"vector({self.dimensions})"

    def get_dbapi_type(self, dbapi: object) -> object:
        return None


class EmbeddingVector(TypeDecorator):
    cache_ok = True
    impl = String

    def __init__(self, dimensions: int) -> None:
        super().__init__()
        self.dimensions = dimensions

    def load_dialect_impl(self, dialect: Dialect) -> object:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PgVector(self.dimensions))
        return dialect.type_descriptor(_SQLITE_FALLBACK)

    def process_bind_param(self, value: list[float] | None, dialect: Dialect) -> object:
        if value is None:
            return None
        if dialect.name == "postgresql":
            return "[" + ",".join(f"{float(item):.6f}" for item in value) + "]"
        return [float(item) for item in value]

    def process_result_value(self, value: object, dialect: Dialect) -> list[float] | None:
        if value is None:
            return None
        if isinstance(value, str):
            inner = value.strip().strip("[]")
            return [float(item) for item in inner.split(",") if item.strip()] if inner else []
        return [float(item) for item in value]  # type: ignore[union-attr]


class ProductEmbedding(Base):
    __tablename__ = "product_embeddings"
    __table_args__ = (
        Index(
            "ix_product_embeddings_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False, default=EMBEDDING_DIM)
    embedding: Mapped[list[float]] = mapped_column(EmbeddingVector(EMBEDDING_DIM), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
