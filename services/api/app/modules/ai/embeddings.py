"""Local, deterministic text embeddings for semantic search.

The default embedder is a hashing bag-of-features model: word tokens and
character trigrams are hashed into a fixed 384-dimension vector and L2
normalised. It is fully offline, needs no model weights, is byte-for-byte
deterministic across processes, and handles Arabic and English the same way.

A stronger local model (sentence-transformers) can be plugged in through
``SMA_EMBEDDING_MODEL_PATH`` once its weights are placed on disk; nothing is
downloaded at runtime.
"""

from __future__ import annotations

import hashlib
import re

EMBEDDING_DIM = 384
MODEL_NAME = "hash-ngram-384-v1"

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _features(text: str) -> list[tuple[str, float]]:
    lowered = text.lower()
    features: list[tuple[str, float]] = []
    for token in _WORD_RE.findall(lowered):
        features.append((f"w:{token}", 1.0))
        padded = f"<{token}>"
        if len(padded) >= 4:
            for index in range(len(padded) - 2):
                features.append((f"c:{padded[index : index + 3]}", 0.5))
    return features


def embed_text(text: str) -> list[float]:
    """Return a unit-length embedding for the text (zeros when no features)."""
    vector = [0.0] * EMBEDDING_DIM
    for feature, weight in _features(text):
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=16).digest()
        index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign * weight
    norm = sum(value * value for value in vector) ** 0.5
    if norm == 0:
        return vector
    return [value / norm for value in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        raise ValueError("embedding dimensions differ")
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm_left = sum(a * a for a in left) ** 0.5
    norm_right = sum(b * b for b in right) ** 0.5
    if norm_left == 0 or norm_right == 0:
        return 0.0
    return dot / (norm_left * norm_right)
