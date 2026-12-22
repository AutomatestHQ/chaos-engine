"""Adaptive query-class router, weighted RRF, MMR, CRAG disk-staleness gate & SPDX reranker firewall."""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path
from typing import Any

_WEIGHTS = {
    "SYMBOL_EXACT": (0.55, 0.30, 0.15),
    "BLAST_RADIUS": (0.25, 0.55, 0.20),
    "CONCEPTUAL_WHY": (0.20, 0.30, 0.50),
}
_BLOCKED_RERANKERS = re.compile(r"jina[-_/\s]?reranker", re.I)

def _safe_contained_file(root: Path, rel: str) -> Path | None:
    raw = str(rel or "")
    if not raw or "\\" in raw or raw.startswith("/") or "\x00" in raw:
        return None
    parts = Path(raw).parts
    if any(p in ("", ".", "..") for p in parts):
        return None
    base = Path(root).resolve()
    cur = base
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            return None
    resolved = cur.resolve()
    if not resolved.is_relative_to(base) or not resolved.is_file():
        return None
    return resolved

def rrf(rank_lists: list[list[str]], k: int = 60, weights: tuple[float, ...] | None = None) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    ws = weights if weights and len(weights) == len(rank_lists) else tuple(1.0 for _ in rank_lists)
    for w, ranks in zip(ws, rank_lists):
        for i, key in enumerate(ranks, start=1):
            scores[key] = scores.get(key, 0.0) + w / (k + i)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))

def classify_query(query: str) -> str:
    q = str(query or "")
    ql = q.casefold()
    if any(tok in ql for tok in ("caller", "affected", "impact", "depends", "who calls", "tunnel")):
        return "BLAST_RADIUS"
    if "::" in q or "/" in q or re.search(r"\.(?:py|java|ts|js|go|rs)\b|[a-z]+_[a-z]+|[a-z][A-Z]", q):
        return "SYMBOL_EXACT"
    return "CONCEPTUAL_WHY"

def mmr_select(items: list[dict[str, Any]], *, top_k: int = 5, lam: float = 0.70) -> list[dict[str, Any]]:
    toks = [set(re.findall(r"[a-z0-9_]+", str(it.get("text", it.get("id", ""))).casefold())) for it in items]
    chosen: list[int] = []
    pool = list(range(len(items)))
    while pool and len(chosen) < top_k:
        best_i, best_s = pool[0], -1e9
        for i in pool:
            rel = float(items[i].get("score", 0.0))
            sim = max(((len(toks[i] & toks[j]) / max(len(toks[i] | toks[j]), 1)) for j in chosen), default=0.0)
            sc = lam * rel - (1.0 - lam) * sim
            if sc > best_s:
                best_s, best_i = sc, i
        chosen.append(best_i)
        pool.remove(best_i)
    return [items[i] for i in chosen]

def crag_verify_chunks(root: Path, chunks: list[dict[str, Any]], *, min_confidence: float = 0.0) -> dict[str, Any]:
    verified, stale = [], []
    for ch in chunks:
        rel = str(ch.get("repo_relpath") or "")
        fp = _safe_contained_file(root, rel)
        if fp is None:
            stale.append({**ch, "crag_status": "Incorrect"})
            continue
        lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
        s, e = int(ch.get("start_line", 1)), int(ch.get("end_line", len(lines)))
        if s < 1 or e < s or e > len(lines):
            stale.append({**ch, "crag_status": "Ambiguous"})
            continue
        digest = hashlib.sha256("\n".join(lines[s - 1:e]).encode("utf-8")).hexdigest()
        want = str(ch.get("chunk_sha256") or "")
        if not want or digest != want:
            stale.append({**ch, "crag_status": "Ambiguous", "disk_sha256": digest})
            continue
        if float(ch.get("score", 1.0)) >= min_confidence:
            verified.append({**ch, "crag_status": "Correct"})
    if not verified:
        return {"status": "ABSTAIN_NO_VERIFIED_ANCHOR", "verified": [], "stale": stale}
    return {"status": "OK", "verified": verified, "stale": stale}

def validate_reranker_backend(model_id: str, *, spdx: str = "") -> None:
    if _BLOCKED_RERANKERS.search(str(model_id or "")) or re.search(r"cc-by-nc|non-?commercial|agpl|gpl", str(spdx or ""), re.I):
        raise ValueError(f"blocked non-commercial reranker: {model_id}")

def log_brain_utility(path: Path, query_id: str, query_class: str, returned: list[str], edited: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"query_id": query_id, "query_class": query_class, "returned": returned, "edited": edited}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")

def tune_rrf_weights(path: Path, query_class: str) -> tuple[float, float, float]:
    base = list(_WEIGHTS.get(query_class, _WEIGHTS["CONCEPTUAL_WHY"]))
    if not path.is_file():
        return (base[0], base[1], base[2])
    hits = total = 0
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        row = json.loads(ln)
        if row.get("query_class") == query_class:
            total += 1
            if set(row.get("returned") or ()) & set(row.get("edited") or ()):
                hits += 1
    if total and hits / total < 0.5:
        base[1] = min(0.65, base[1] + 0.05)
        s = sum(base)
        base = [round(x / s, 4) for x in base]
    return (base[0], base[1], base[2])

def retrieve(bm25: list[str], cosine: list[str], graph: list[str], recency: dict[str, float] | None = None, *, query: str = "") -> list[str]:
    weights = _WEIGHTS[classify_query(query)] if query else None
    fused = rrf([bm25, cosine, graph], weights=weights)
    recency = recency or {}
    ranked = sorted(fused, key=lambda kv: (-(kv[1] * (1.0 + recency.get(kv[0], 0.0))), kv[0]))
    return [k for k, _ in ranked]
