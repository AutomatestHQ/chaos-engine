"""Reciprocal rank fusion of BM25, cosine, and graph ranks with recency."""
from __future__ import annotations

def rrf(rank_lists: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    for ranks in rank_lists:
        for i, key in enumerate(ranks, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + i)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))

def retrieve(bm25: list[str], cosine: list[str], graph: list[str], recency: dict[str, float] | None = None) -> list[str]:
    fused = rrf([bm25, cosine, graph])
    recency = recency or {}
    ranked = sorted(fused, key=lambda kv: (-(kv[1] * (1.0 + recency.get(kv[0], 0.0))), kv[0]))
    return [k for k, _ in ranked]
