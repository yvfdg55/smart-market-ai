"""Offline evaluation of collaborative filtering and recommendation blending.

Run: ``python -m app.modules.ai.evaluate_cf``
Builds a deterministic synthetic basket dataset over the fixed bilingual
catalogue, holds out one item per customer, and reports hit@1, hit@3 and MRR
for four strategies: popular baseline, content, collaborative, hybrid.
"""

from __future__ import annotations

import json
import random

from app.modules.ai.embeddings import cosine_similarity, embed_text
from app.modules.ai.evaluate import CATALOG

TEXTS = {item["id"]: item["text"] for item in CATALOG}
EMBEDDINGS = {item_id: embed_text(text) for item_id, text in TEXTS.items()}

CLUSTERS = {
    "drinks": ["coffee-arabic", "coffee-turkish", "tea-green"],
    "electronics": ["phone", "headphones", "laptop", "watch", "backpack"],
    "pantry": ["honey", "olive-oil", "tea-green", "coffee-turkish"],
}


def _synthetic_users(seed: int = 42, users: int = 36) -> list[tuple[list[str], str]]:
    rng = random.Random(seed)
    cluster_names = list(CLUSTERS)
    dataset: list[tuple[list[str], str]] = []
    for index in range(users):
        cluster = CLUSTERS[cluster_names[index % len(cluster_names)]]
        size = rng.randint(3, min(4, len(cluster)))
        basket = rng.sample(cluster, size)
        if rng.random() < 0.35:
            extra = rng.choice([item["id"] for item in CATALOG if item["id"] not in basket])
            basket.append(extra)
        held_out = basket[-1]
        dataset.append((basket[:-1], held_out))
    return dataset


def _cooccurrence(baskets: list[set[str]]) -> dict[tuple[str, str], float]:
    pairs: dict[tuple[str, str], float] = {}
    popularity: dict[str, int] = {}
    for basket in baskets:
        for item in basket:
            popularity[item] = popularity.get(item, 0) + 1
    for left, right in [(a, b) for a in TEXTS for b in TEXTS if a != b]:
        co = sum(1 for basket in baskets if left in basket and right in basket)
        if co:
            pairs[(left, right)] = co / ((population(popularity, left) * population(popularity, right)) ** 0.5)
    return pairs


def population(popularity: dict[str, int], item: str) -> int:
    return max(1, popularity.get(item, 1))


def _rank(strategy: str, signals: list[str], pairs: dict[tuple[str, str], float], pop: dict[str, int]) -> list[str]:
    signals_set = set(signals)
    candidates = [item["id"] for item in CATALOG if item["id"] not in signals_set]
    if strategy == "popular":
        scored = [(float(pop.get(candidate, 0)), candidate) for candidate in candidates]
    else:
        profile = [0.0] * len(next(iter(EMBEDDINGS.values())))
        for signal in signals:
            for index, value in enumerate(EMBEDDINGS[signal]):
                profile[index] += value
        norm = sum(value * value for value in profile) ** 0.5 or 1.0
        profile = [value / norm for value in profile]
        content_scores = {
            candidate: cosine_similarity(profile, EMBEDDINGS[candidate]) for candidate in candidates
        }
        collab_scores = {
            candidate: sum(pairs.get((signal, candidate), 0.0) for signal in signals)
            for candidate in candidates
        }
        peak_content = max(content_scores.values()) or 1.0
        peak_collab = max(collab_scores.values()) or 1.0
        if strategy == "content":
            scored = [(content_scores[c], c) for c in candidates]
        elif strategy == "collaborative":
            scored = [(collab_scores[c], c) for c in candidates]
        else:
            scored = [
                (
                    0.2 * content_scores[c] / peak_content + 0.8 * collab_scores[c] / peak_collab,
                    c,
                )
                for c in candidates
            ]
    scored.sort(reverse=True)
    return [item for _, item in scored]


def evaluate(strategy: str, dataset: list[tuple[list[str], str]]) -> dict[str, float]:
    hits1 = hits3 = 0
    reciprocal = 0.0
    baskets = [set(signals) for signals, _ in dataset]
    pairs = _cooccurrence(baskets)
    pop: dict[str, int] = {}
    for basket in baskets:
        for item in basket:
            pop[item] = pop.get(item, 0) + 1
    for signals, held_out in dataset:
        ranked = _rank(strategy, signals, pairs, pop)
        if ranked and ranked[0] == held_out:
            hits1 += 1
        if held_out in ranked[:3]:
            hits3 += 1
        if held_out in ranked:
            reciprocal += 1.0 / (ranked.index(held_out) + 1)
    total = len(dataset)
    return {
        "hit_at_1": round(hits1 / total, 3),
        "hit_at_3": round(hits3 / total, 3),
        "mrr": round(reciprocal / total, 3),
    }


def main() -> None:
    dataset = _synthetic_users()
    report = {
        strategy: evaluate(strategy, dataset)
        for strategy in ("popular", "content", "collaborative", "hybrid")
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
