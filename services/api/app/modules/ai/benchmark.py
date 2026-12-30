"""Offline throughput/latency benchmark for the local embedder and ranking path.

Run: ``python -m app.modules.ai.benchmark``
Builds a synthetic 2,000-product catalogue and measures embedding throughput
and in-process cosine ranking latency (the SQLite/test scoring path; on
PostgreSQL the same scores come from the pgvector HNSW index).
"""

from __future__ import annotations

import json
import random
import statistics
import time

from app.modules.ai.embeddings import EMBEDDING_DIM, embed_text

ADJECTIVES = ["فاخر", "طازج", "عضوي", "خفيف", "متين", "ذكي", "حديث", "طبيعي", "مقاوم", "ممتاز"]
NOUNS = [
    "قهوة",
    "شاي",
    "عسل",
    "زيت زيتون",
    "هاتف",
    "سماعات",
    "حاسوب محمول",
    "ساعة ذكية",
    "حقيبة ظهر",
    "زجاجة ماء",
]
EN_NOUNS = [
    "coffee",
    "tea",
    "honey",
    "olive oil",
    "phone",
    "headphones",
    "laptop",
    "smart watch",
    "backpack",
    "water bottle",
]
EN_ADJ = ["premium", "fresh", "organic", "light", "durable", "smart", "modern", "natural"]


def _catalog(size: int = 2000) -> list[str]:
    rng = random.Random(7)
    texts: list[str] = []
    for index in range(size):
        noun = NOUNS[index % len(NOUNS)]
        en_noun = EN_NOUNS[index % len(EN_NOUNS)]
        adj = rng.choice(ADJECTIVES)
        en_adj = rng.choice(EN_ADJ)
        texts.append(
            f"{noun} {adj} {noun} {adj} إصدار {index % 97} {en_adj} {en_noun} model {index}"
        )
    return texts


def main() -> None:
    texts = _catalog()
    queries = [f"{rng_noun} {rng_adj}" for rng_noun in NOUNS for rng_adj in ADJECTIVES[:5]]

    started = time.perf_counter()
    vectors = [embed_text(text) for text in texts]
    embed_seconds = time.perf_counter() - started

    query_vectors = [embed_text(query) for query in queries]
    latencies_ms: list[float] = []
    for query_vector in query_vectors:
        begin = time.perf_counter()
        scored = sorted(
            (
                (sum(a * b for a, b in zip(query_vector, vector, strict=True)), index)
                for index, vector in enumerate(vectors)
            ),
            reverse=True,
        )
        _ = scored[:10]
        latencies_ms.append((time.perf_counter() - begin) * 1000)

    latencies_ms.sort()
    p50 = statistics.median(latencies_ms)
    p95 = latencies_ms[int(len(latencies_ms) * 0.95) - 1]
    report = {
        "products": len(texts),
        "embedding_dim": EMBEDDING_DIM,
        "embed_total_seconds": round(embed_seconds, 3),
        "embed_texts_per_second": round(len(texts) / embed_seconds, 1),
        "queries": len(queries),
        "ranking_p50_ms": round(p50, 2),
        "ranking_p95_ms": round(p95, 2),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
