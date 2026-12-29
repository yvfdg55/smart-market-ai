"""Embedding indexing, semantic search, similarity and content-based recommendations."""

from __future__ import annotations

import re
import uuid
from typing import Any, Literal

from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import utcnow
from app.modules.ai.embeddings import (
    EMBEDDING_DIM,
    MODEL_NAME,
    cosine_similarity,
    embed_text,
)
from app.modules.ai.models import ProductEmbedding
from app.modules.catalog.models import Product

SearchMode = Literal["semantic", "keyword", "hybrid"]
SortMode = Literal["relevance", "price_asc", "price_desc", "newest"]
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def product_text(product: Product) -> str:
    """The searchable text of a product: both languages, names weighted double."""
    return " ".join(
        [
            product.name_ar,
            product.name_en,
            product.name_ar,
            product.name_en,
            product.description_ar or "",
            product.description_en or "",
        ]
    )


def _vector_literal(vector: list[float]) -> str:
    # Values are generated floats, never user input, so inlining is safe and
    # avoids driver-specific casting quirks.
    return "[" + ",".join(f"{float(value):.6f}" for value in vector) + "]"


def _tokens(value: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall(value.lower()) if len(token) >= 2}


async def upsert_product_embedding(session: AsyncSession, product: Product) -> None:
    """Index a published product; remove any stale vector for a hidden one."""
    if product.status != "published":
        await delete_product_embedding(session, product.id)
        return
    vector = embed_text(product_text(product))
    row = await session.get(ProductEmbedding, product.id)
    if row is None:
        row = ProductEmbedding(
            product_id=product.id,
            store_id=product.store_id,
            model=MODEL_NAME,
            dimensions=EMBEDDING_DIM,
            embedding=vector,
        )
        session.add(row)
    else:
        row.store_id = product.store_id
        row.model = MODEL_NAME
        row.dimensions = EMBEDDING_DIM
        row.embedding = vector
        row.updated_at = utcnow()
    await session.flush()


async def delete_product_embedding(session: AsyncSession, product_id: uuid.UUID) -> None:
    await session.execute(delete(ProductEmbedding).where(ProductEmbedding.product_id == product_id))


async def reindex_all_products(session: AsyncSession) -> int:
    """Rebuild the whole product index; returns the number of indexed products."""
    await session.execute(delete(ProductEmbedding))
    products = list((await session.execute(select(Product))).scalars())
    indexed = 0
    for product in products:
        if product.status == "published":
            await upsert_product_embedding(session, product)
            indexed += 1
    return indexed


def _filter_clauses(
    *,
    category_id: uuid.UUID | None,
    store_id: uuid.UUID | None,
    exclude_ids: list[uuid.UUID] | None,
):
    clauses = ["p.status = 'published'"]
    params: dict[str, Any] = {}
    if category_id is not None:
        clauses.append("p.category_id = :category_id")
        params["category_id"] = category_id
    if store_id is not None:
        clauses.append("p.store_id = :store_id")
        params["store_id"] = store_id
    if exclude_ids:
        clauses.append("pe.product_id <> ALL(:exclude_ids)")
        params["exclude_ids"] = exclude_ids
    return clauses, params


async def _scored_pg(
    session: AsyncSession,
    vector: list[float],
    *,
    category_id: uuid.UUID | None,
    store_id: uuid.UUID | None,
    exclude_ids: list[uuid.UUID] | None,
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    clauses, params = _filter_clauses(
        category_id=category_id, store_id=store_id, exclude_ids=exclude_ids
    )
    params.update({"qvec": _vector_literal(vector), "limit": limit})
    statement = text(
        "SELECT pe.product_id, 1 - (pe.embedding <=> CAST(:qvec AS vector)) AS score "
        "FROM product_embeddings pe JOIN products p ON p.id = pe.product_id "
        f"WHERE {' AND '.join(clauses)} "
        "ORDER BY pe.embedding <=> CAST(:qvec AS vector) ASC LIMIT :limit"
    )
    rows = (await session.execute(statement, params)).all()
    return [(row[0], float(row[1])) for row in rows]


async def _scored_python(
    session: AsyncSession,
    vector: list[float],
    *,
    category_id: uuid.UUID | None,
    store_id: uuid.UUID | None,
    exclude_ids: list[uuid.UUID] | None,
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    conditions = [Product.status == "published"]
    if category_id is not None:
        conditions.append(Product.category_id == category_id)
    if store_id is not None:
        conditions.append(Product.store_id == store_id)
    rows = (
        await session.execute(
            select(ProductEmbedding)
            .join(Product, Product.id == ProductEmbedding.product_id)
            .where(*conditions)
        )
    ).scalars().all()
    excluded = set(exclude_ids or [])
    scored = [
        (row.product_id, cosine_similarity(vector, row.embedding))
        for row in rows
        if row.product_id not in excluded
    ]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[:limit]


async def _score_vector(
    session: AsyncSession,
    vector: list[float],
    *,
    category_id: uuid.UUID | None,
    store_id: uuid.UUID | None,
    exclude_ids: list[uuid.UUID] | None,
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    dialect = session.bind.dialect.name if session.bind is not None else ""
    scorer = _scored_pg if dialect == "postgresql" else _scored_python
    return await scorer(
        session,
        vector,
        category_id=category_id,
        store_id=store_id,
        exclude_ids=exclude_ids,
        limit=limit,
    )


async def _products_in_order(session: AsyncSession, ids: list[uuid.UUID]) -> list[Product]:
    if not ids:
        return []
    rows = (await session.execute(select(Product).where(Product.id.in_(ids)))).scalars().all()
    by_id = {product.id: product for product in rows}
    return [by_id[product_id] for product_id in ids if product_id in by_id]


async def semantic_search(
    session: AsyncSession,
    query: str,
    *,
    category_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    limit: int = 20,
) -> list[tuple[Product, float]]:
    scores = await _score_vector(
        session,
        embed_text(query),
        category_id=category_id,
        store_id=store_id,
        exclude_ids=None,
        limit=limit,
    )
    products = await _products_in_order(session, [product_id for product_id, _ in scores])
    score_by_id = dict(scores)
    return [(product, score_by_id[product.id]) for product in products]


async def keyword_search(
    session: AsyncSession,
    query: str,
    *,
    category_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    limit: int = 20,
) -> list[Product]:
    needle = f"%{query.strip()}%"
    conditions = [
        Product.status == "published",
        or_(
            Product.name_ar.ilike(needle),
            Product.name_en.ilike(needle),
            Product.description_ar.ilike(needle),
            Product.description_en.ilike(needle),
        ),
    ]
    if category_id is not None:
        conditions.append(Product.category_id == category_id)
    if store_id is not None:
        conditions.append(Product.store_id == store_id)
    rows = await session.execute(
        select(Product).where(*conditions).order_by(Product.created_at.desc()).limit(limit)
    )
    return list(rows.scalars())


def _overlap(query_tokens: set[str], product: Product) -> float:
    if not query_tokens:
        return 0.0
    text_tokens = _tokens(product_text(product))
    return len(query_tokens & text_tokens) / len(query_tokens)


async def _scored_search(
    session: AsyncSession,
    query: str,
    *,
    mode: SearchMode = "semantic",
    category_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    limit: int = 20,
) -> list[tuple[Product, float]]:
    if mode == "keyword":
        matches = await keyword_search(
            session, query, category_id=category_id, store_id=store_id, limit=limit
        )
        return [(product, _overlap(_tokens(query), product)) for product in matches]

    if mode == "semantic":
        return await semantic_search(
            session, query, category_id=category_id, store_id=store_id, limit=limit
        )

    # Hybrid: semantic similarity plus lexical overlap, each covering the
    # other's blind spot (typos vs exact tokens).
    candidate_limit = min(max(limit * 5, 50), 200)
    semantic = await semantic_search(
        session, query, category_id=category_id, store_id=store_id, limit=candidate_limit
    )
    lexical = await keyword_search(
        session, query, category_id=category_id, store_id=store_id, limit=candidate_limit
    )
    query_tokens = _tokens(query)
    scores: dict[uuid.UUID, float] = {product.id: 0.7 * score for product, score in semantic}
    for product in lexical:
        scores[product.id] = scores.get(product.id, 0.0) + 0.3 * _overlap(query_tokens, product)
    ordered = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)[:limit]
    products = await _products_in_order(session, [product_id for product_id, _ in ordered])
    by_id = {product.id: product for product in products}
    return [(by_id[product_id], score) for product_id, score in ordered if product_id in by_id]


async def search_products(
    session: AsyncSession,
    query: str,
    *,
    mode: SearchMode = "semantic",
    sort: SortMode = "relevance",
    category_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    limit: int = 20,
) -> list[tuple[Product, float]]:
    if sort == "relevance":
        return await _scored_search(
            session, query, mode=mode, category_id=category_id, store_id=store_id, limit=limit
        )
    # Sorting by field applies to the best 100 relevance candidates so the
    # ranking remains bounded; ties keep relevance order.
    candidates = await _scored_search(
        session, query, mode=mode, category_id=category_id, store_id=store_id, limit=100
    )
    if sort == "price_asc":
        candidates.sort(key=lambda pair: (pair[0].price_cents, -pair[1]))
    elif sort == "price_desc":
        candidates.sort(key=lambda pair: (-pair[0].price_cents, -pair[1]))
    else:
        candidates.sort(key=lambda pair: (-ensure_utc_ts(pair[0].created_at), -pair[1]))
    return candidates[:limit]


def ensure_utc_ts(value: Any) -> float:
    from app.core.timeutil import ensure_utc

    return ensure_utc(value).timestamp()


async def similar_products(
    session: AsyncSession,
    product: Product,
    *,
    limit: int = 8,
) -> list[tuple[Product, float]]:
    if product.status != "published":
        return []
    row = await session.get(ProductEmbedding, product.id)
    vector = row.embedding if row is not None else embed_text(product_text(product))
    scores = await _score_vector(
        session,
        vector,
        category_id=None,
        store_id=None,
        exclude_ids=[product.id],
        limit=limit,
    )
    products = await _products_in_order(session, [product_id for product_id, _ in scores])
    score_by_id = dict(scores)
    return [(item, score_by_id[item.id]) for item in products]


async def _popular_products(
    session: AsyncSession, *, limit: int, exclude_ids: list[uuid.UUID] | None = None
) -> list[Product]:
    from app.modules.orders.models import OrderItem, Suborder

    rows = await session.execute(
        select(OrderItem.product_id, Product)
        .join(Product, Product.id == OrderItem.product_id)
        .join(Suborder, Suborder.id == OrderItem.suborder_id)
        .where(Product.status == "published", Suborder.status != "pending_payment")
        .order_by(OrderItem.quantity.desc())
        .limit(limit * 3)
    )
    excluded = set(exclude_ids or [])
    seen: set[uuid.UUID] = set()
    ranked: list[Product] = []
    for product_id, product in rows.all():
        if product_id in excluded or product_id in seen:
            continue
        seen.add(product_id)
        ranked.append(product)
        if len(ranked) >= limit:
            return ranked
    if len(ranked) < limit:
        fallback = (
            await session.execute(
                select(Product)
                .where(Product.status == "published")
                .order_by(Product.created_at.desc())
                .limit(limit * 2)
            )
        ).scalars()
        for product in fallback:
            if product.id in excluded or product.id in seen:
                continue
            seen.add(product.id)
            ranked.append(product)
            if len(ranked) >= limit:
                break
    return ranked


async def _purchase_baskets(session: AsyncSession) -> dict[uuid.UUID, set[uuid.UUID]]:
    """One basket per customer: every product they have actually paid for."""
    from app.modules.orders.models import Order, OrderItem, Suborder

    rows = await session.execute(
        select(Order.customer_id, OrderItem.product_id)
        .join(Suborder, Suborder.order_id == Order.id)
        .join(OrderItem, OrderItem.suborder_id == Suborder.id)
        .where(Order.status != "pending_payment", OrderItem.product_id.is_not(None))
    )
    baskets: dict[uuid.UUID, set[uuid.UUID]] = {}
    for customer_id, product_id in rows.all():
        if product_id is not None:
            baskets.setdefault(customer_id, set()).add(product_id)
    return baskets


async def collaborative_scores(
    session: AsyncSession,
    seed_ids: set[uuid.UUID],
    *,
    exclude_ids: list[uuid.UUID] | None = None,
    limit: int = 20,
) -> list[tuple[Product, float]]:
    """Item-item co-purchase scores normalised to the best match in (0, 1]."""
    if not seed_ids:
        return []
    baskets = await _purchase_baskets(session)
    popularity: dict[uuid.UUID, int] = {}
    co: dict[uuid.UUID, float] = {}
    for items in baskets.values():
        for item in items:
            popularity[item] = popularity.get(item, 0) + 1
        shared_seeds = items & seed_ids
        if not shared_seeds:
            continue
        for candidate in items - seed_ids:
            # Weight each basket by how specific its seed overlap is.
            co[candidate] = co.get(candidate, 0.0) + 1.0 / len(shared_seeds)
    if not co:
        return []
    seed_popularity = max(1, sum(popularity.get(seed, 0) for seed in seed_ids))
    scored = {
        candidate: weight / ((seed_popularity * popularity.get(candidate, 1)) ** 0.5)
        for candidate, weight in co.items()
    }
    peak = max(scored.values()) or 1.0
    excluded = set(exclude_ids or [])
    ordered = sorted(scored.items(), key=lambda pair: pair[1], reverse=True)[: max(limit * 3, limit)]
    candidates = [
        (candidate, value / peak) for candidate, value in ordered if candidate not in excluded
    ]
    ids = [candidate for candidate, _ in candidates]
    if not ids:
        return []
    rows = (
        await session.execute(
            select(Product).where(Product.id.in_(ids), Product.status == "published")
        )
    ).scalars()
    by_id = {product.id: product for product in rows}
    results: list[tuple[Product, float]] = []
    for candidate, score in candidates:
        product = by_id.get(candidate)
        if product is not None:
            results.append((product, score))
        if len(results) >= limit:
            break
    return results


async def recommend_for_customer(
    session: AsyncSession,
    customer_id: uuid.UUID,
    *,
    limit: int = 8,
    strategy: str = "hybrid",
) -> list[tuple[Product, float, str]]:
    """Recommendations from the customer's own signals.

    ``strategy``: ``content`` (embedding similarity to the profile),
    ``collaborative`` (item-item co-purchase), or ``hybrid`` (blended).
    Items the customer already owns or saved are excluded; the tail is filled
    with best sellers.
    """
    from app.modules.cart.models import Cart, CartItem
    from app.modules.orders.models import Order, OrderItem, Suborder
    from app.modules.wishlist.models import WishlistItem

    signal_ids: set[uuid.UUID] = set()
    signal_ids.update(
        (await session.execute(select(WishlistItem.product_id).where(WishlistItem.customer_id == customer_id)))
        .scalars()
        .all()
    )
    cart_ids = (
        await session.execute(
            select(CartItem.product_id)
            .join(Cart, Cart.id == CartItem.cart_id)
            .where(Cart.customer_id == customer_id)
        )
    ).scalars()
    signal_ids.update(cart_ids)
    order_ids = set(
        (
            await session.execute(
                select(OrderItem.product_id)
                .join(Suborder, Suborder.id == OrderItem.suborder_id)
                .join(Order, Order.id == Suborder.order_id)
                .where(Order.customer_id == customer_id, OrderItem.product_id.is_not(None))
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    order_ids = {product_id for product_id in order_ids if product_id is not None}
    signal_ids.update(order_ids)

    if not signal_ids:
        popular = await _popular_products(session, limit=limit)
        return [(product, 0.0, "popular") for product in popular]

    content_results: list[tuple[Product, float]] = []
    if strategy in ("content", "hybrid"):
        vectors = (
            (
                await session.execute(
                    select(ProductEmbedding.embedding).where(
                        ProductEmbedding.product_id.in_(list(signal_ids))
                    )
                )
            )
            .scalars()
            .all()
        )
        if vectors:
            profile = [0.0] * len(vectors[0])
            for vector in vectors:
                for index, value in enumerate(vector):
                    profile[index] += value
            norm = sum(value * value for value in profile) ** 0.5
            if norm > 0:
                profile = [value / norm for value in profile]
                scored = await _score_vector(
                    session,
                    profile,
                    category_id=None,
                    store_id=None,
                    exclude_ids=list(signal_ids),
                    limit=limit * 2,
                )
                products = await _products_in_order(session, [product_id for product_id, _ in scored])
                score_by_id = dict(scored)
                content_results = [(product, score_by_id[product.id]) for product in products]

    collab_results: list[tuple[Product, float]] = []
    if strategy in ("collaborative", "hybrid"):
        seed = order_ids or signal_ids
        collab_results = await collaborative_scores(
            session, seed, exclude_ids=list(signal_ids), limit=limit * 2
        )

    if strategy == "content":
        merged = [(product, score, "content") for product, score in content_results]
    elif strategy == "collaborative":
        merged = [(product, score, "collaborative") for product, score in collab_results]
    else:
        merged_by_id: dict[uuid.UUID, dict[str, Any]] = {}
        for product, score in content_results:
            merged_by_id.setdefault(product.id, {"product": product, "content": None, "collab": None})[
                "content"
            ] = score
        for product, score in collab_results:
            merged_by_id.setdefault(product.id, {"product": product, "content": None, "collab": None})[
                "collab"
            ] = score
        merged = []
        for entry in merged_by_id.values():
            has_content = entry["content"] is not None
            has_collab = entry["collab"] is not None
            if has_content and has_collab:
                final = 0.2 * entry["content"] + 0.8 * entry["collab"]
                reason = "hybrid"
            elif has_content:
                final = entry["content"]
                reason = "content"
            else:
                final = entry["collab"]
                reason = "collaborative"
            merged.append((entry["product"], final, reason))
        merged.sort(key=lambda row: row[1], reverse=True)

    results = merged[:limit]
    if len(results) < limit:
        seen = signal_ids | {product.id for product, _, _ in results}
        filler = await _popular_products(session, limit=limit - len(results), exclude_ids=list(seen))
        results.extend((product, 0.0, "popular") for product in filler)
    return results


# Kept importable for callers that refresh a vector in bulk after renames.
async def touch_embeddings_for_store(session: AsyncSession, store_id: uuid.UUID) -> int:
    products = (
        await session.execute(
            select(Product).where(Product.store_id == store_id, Product.status == "published")
        )
    ).scalars()
    count = 0
    for product in products:
        await upsert_product_embedding(session, product)
        count += 1
    await session.execute(
        update(ProductEmbedding)
        .where(ProductEmbedding.store_id == store_id)
        .values(updated_at=utcnow())
    )
    return count
