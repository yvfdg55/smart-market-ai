"""Offline evaluation of the local semantic search against the keyword baseline.

Run: ``python -m app.modules.ai.evaluate``
Prints precision@3 and MRR for keyword, semantic and hybrid modes on a small
fixed bilingual catalogue. No network or database is needed.
"""

from __future__ import annotations

import json
import re

from app.modules.ai.embeddings import cosine_similarity, embed_text

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)

CATALOG: list[dict[str, str]] = [
    {"id": "coffee-arabic", "text": "قهوة عربية فاخرة بن محمص طازج arabic coffee beans"},
    {"id": "coffee-turkish", "text": "قهوة تركية محمصة بن ناعم turkish coffee"},
    {"id": "tea-green", "text": "شاي أخضر عضوي أوراق طبيعية organic green tea"},
    {"id": "phone", "text": "هاتف ذكي حديث شاشة كبيرة حديث smartphone"},
    {"id": "headphones", "text": "سماعات رأس لاسلكية عزل الضوضاء wireless headphones"},
    {"id": "laptop", "text": "حاسوب محمول خفيف للعمل laptop"},
    {"id": "honey", "text": "عسل نحل طبيعي من جبال سيناء natural honey"},
    {"id": "olive-oil", "text": "زيت زيتون بكر ممتاز olive oil"},
    {"id": "backpack", "text": "حقيبة ظهر مدرسية مقاومة للماء school backpack"},
    {"id": "watch", "text": "ساعة ذكية رياضية smart watch"},
]

QUERIES: list[tuple[str, str]] = [
    ("فاخرة قهوة", "coffee-arabic"),
    ("قهوة", "coffee-arabic"),
    ("حاسوب خفيف", "laptop"),
    ("laptop", "laptop"),
    ("عسل طبيعي", "honey"),
    ("زيت زيتون", "olive-oil"),
    ("سماعات لاسلكية", "headphones"),
    ("ساعة رياضية", "watch"),
    ("حقيبة مدرسية", "backpack"),
    ("شاي عضوي", "tea-green"),
    ("coffee turkish", "coffee-turkish"),
    ("smart watch", "watch"),
]


def _tokens(value: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall(value.lower()) if len(token) >= 2}


def keyword_score(query: str, text: str) -> float:
    return 1.0 if query.strip().lower() in text.lower() else 0.0


def overlap_score(query: str, text: str) -> float:
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    return len(query_tokens & _tokens(text)) / len(query_tokens)


def rank(mode: str, query: str) -> list[str]:
    query_vector = embed_text(query)
    scored: list[tuple[float, str]] = []
    for item in CATALOG:
        semantic = cosine_similarity(query_vector, embed_text(item["text"]))
        if mode == "keyword":
            score = keyword_score(query, item["text"])
        elif mode == "semantic":
            score = semantic
        else:
            score = 0.7 * semantic + 0.3 * overlap_score(query, item["text"])
        scored.append((score, item["id"]))
    scored.sort(reverse=True)
    return [item_id for score, item_id in scored if score > 0] or [item_id for _, item_id in scored]


def evaluate(mode: str) -> dict[str, float]:
    hits = 0
    reciprocal = 0.0
    for query, expected in QUERIES:
        ranked = rank(mode, query)
        top = ranked[:3]
        if expected in top:
            hits += 1
        if expected in ranked:
            reciprocal += 1.0 / (ranked.index(expected) + 1)
    return {
        "precision_at_3": round(hits / len(QUERIES), 3),
        "mrr": round(reciprocal / len(QUERIES), 3),
    }


def main() -> None:
    report = {mode: evaluate(mode) for mode in ("keyword", "semantic", "hybrid")}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
