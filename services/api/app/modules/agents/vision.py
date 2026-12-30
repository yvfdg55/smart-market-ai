"""Local visual search: a deterministic image fingerprint, no external model or call.

The fingerprint packs downscaled colour blocks, a per-channel histogram and
edge energy into one unit-length vector. It is derived from the published
product images already stored under ``SMA_MEDIA_ROOT``; the customer's
uploaded image is held in memory for the request and never written to disk
or to the database.
"""

from __future__ import annotations

import io
import uuid

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.timeutil import utcnow
from app.modules.agents.models import ProductVisualEmbedding
from app.modules.catalog.models import Product, ProductImage
from app.modules.media.models import MediaAsset

VISUAL_MODEL = "visual-grid-v1"
VISUAL_DIM = 200
MAX_PIXELS = 25_000_000
MAX_INDEX_IMAGES = 500


def _normalize(vector: list[float]) -> list[float]:
    norm = sum(value * value for value in vector) ** 0.5
    if norm == 0:
        return [0.0] * len(vector)
    return [round(value / norm, 6) for value in vector]


def _decode(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
        width, height = image.size
        if width <= 0 or height <= 0 or width * height > MAX_PIXELS:
            raise ApiError(422, "image_too_large", "Image dimensions are not supported")
        image.load()
        return image.convert("RGB")
    except ApiError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ApiError(422, "invalid_image", "The uploaded file is not a readable image") from exc


def extract_visual_vector(data: bytes) -> list[float]:
    """Return a 200-dimension visual fingerprint for an image."""
    image = _decode(data)

    gray = image.convert("L").resize((8, 8), Image.Resampling.BILINEAR)
    gray_pixels = [value / 255.0 for value in gray.tobytes()]
    gray_grid = [round(value, 6) for value in gray_pixels]

    color = image.resize((4, 4), Image.Resampling.BILINEAR)
    color_grid = [round(channel / 255.0, 6) for channel in color.tobytes()]

    histogram = image.histogram()  # 256 bins per channel
    hist_bins: list[float] = []
    for channel in range(3):
        channel_hist = histogram[channel * 256 : (channel + 1) * 256]
        total = float(sum(channel_hist)) or 1.0
        for bucket in range(8):
            start = bucket * 32
            hist_bins.append(round(sum(channel_hist[start : start + 32]) / total, 6))

    edges: list[float] = []
    for row in range(8):
        for col in range(8):
            current = gray_pixels[row * 8 + col]
            right = gray_pixels[row * 8 + col + 1] if col < 7 else current
            below = gray_pixels[(row + 1) * 8 + col] if row < 7 else current
            edges.append(abs(current - right) + abs(current - below))
    edge_max = max(edges) or 1.0
    edge_grid = [round(value / edge_max, 6) for value in edges]

    vector = gray_grid + color_grid + hist_bins + edge_grid
    assert len(vector) == VISUAL_DIM
    return _normalize(vector)


def cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm_left = sum(a * a for a in left) ** 0.5
    norm_right = sum(b * b for b in right) ** 0.5
    if norm_left == 0 or norm_right == 0:
        return 0.0
    return dot / (norm_left * norm_right)


def _read_media_file(storage_path: str) -> bytes | None:
    root = get_settings().media_root.resolve()
    path = (root / storage_path).resolve()
    if path.parent != root or not path.is_file():
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


async def index_published_products(session: AsyncSession, *, limit: int = MAX_INDEX_IMAGES) -> int:
    """Refresh visual fingerprints for published product images (incremental)."""
    rows = (
        await session.execute(
            select(ProductImage.product_id, Product.store_id, ProductImage.media_id, MediaAsset)
            .join(Product, Product.id == ProductImage.product_id)
            .join(MediaAsset, MediaAsset.id == ProductImage.media_id)
            .where(Product.status == "published")
            .order_by(ProductImage.position, ProductImage.id)
            .limit(limit)
        )
    ).all()
    existing = {
        row.product_id: row
        for row in (
            await session.execute(
                select(ProductVisualEmbedding).where(ProductVisualEmbedding.product_id.in_([row[0] for row in rows]))
            )
        ).scalars()
    }
    indexed = 0
    for product_id, store_id, media_id, media in rows:
        current = existing.get(product_id)
        if current is not None and current.media_id == media_id and current.model == VISUAL_MODEL:
            continue
        data = _read_media_file(media.storage_path)
        if data is None:
            continue
        try:
            vector = extract_visual_vector(data)
        except ApiError:
            continue
        if current is None:
            session.add(
                ProductVisualEmbedding(
                    product_id=product_id,
                    store_id=store_id,
                    media_id=media_id,
                    model=VISUAL_MODEL,
                    dimensions=VISUAL_DIM,
                    embedding=vector,
                    updated_at=utcnow(),
                )
            )
        else:
            current.media_id = media_id
            current.store_id = store_id
            current.model = VISUAL_MODEL
            current.dimensions = VISUAL_DIM
            current.embedding = vector
            current.updated_at = utcnow()
        indexed += 1
    await session.flush()
    return indexed


async def search(
    session: AsyncSession,
    image_bytes: bytes,
    *,
    limit: int = 8,
    store_id: uuid.UUID | None = None,
) -> list[tuple[Product, float]]:
    """Match an uploaded image against published product images (in-memory upload)."""
    query = extract_visual_vector(image_bytes)
    await index_published_products(session)

    conditions = [Product.status == "published"]
    if store_id is not None:
        conditions.append(Product.store_id == store_id)
    rows = (
        await session.execute(
            select(ProductVisualEmbedding, Product)
            .join(Product, Product.id == ProductVisualEmbedding.product_id)
            .where(*conditions)
        )
    ).all()
    scored: list[tuple[Product, float]] = []
    for embedding, product in rows:
        vector = embedding.embedding
        if not isinstance(vector, list) or len(vector) != VISUAL_DIM:
            continue
        score = cosine(query, vector)
        if score > 0:
            scored.append((product, round(score, 6)))
    scored.sort(key=lambda pair: (-pair[1], pair[0].id.hex))
    return scored[:limit]


__all__ = ["extract_visual_vector", "search", "cosine", "index_published_products", "VISUAL_MODEL", "VISUAL_DIM"]
