"""Stdlib Personalized PageRank RepoMap. JSON SQLite cache. No pickle."""
from __future__ import annotations
import json
import math
import os
import re
import sqlite3
import time
from pathlib import Path
DEF_RE = re.compile(r"^\s*(?:def|class|function|fn|func)\s+([A-Za-z_][A-Za-z0-9_]*)")
REF_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]{2,})\b")
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".chaos-engine-state"}
PARSE_BUDGET_S = 0.25
def _ignored(rel: str, patterns: list[str]) -> bool:
    name = rel.replace("\\", "/")
    for pat in patterns:
        p = pat.strip()
        if not p or p.startswith("#"):
            continue
        if p.endswith("/") and (name.startswith(p) or f"/{p}" in f"/{name}/"):
            return True
        if p.rstrip("/") == name or name.endswith("/" + p.rstrip("/")):
            return True
    return False
def _gitignore(root: Path) -> list[str]:
    path = root / ".gitignore"
    if not path.is_file():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()
def _walk(root: Path) -> list[Path]:
    patterns = _gitignore(root)
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not _ignored(str(Path(dirpath, d).relative_to(root)), patterns)]
        for name in filenames:
            path = Path(dirpath) / name
            rel = str(path.relative_to(root))
            if _ignored(rel, patterns):
                continue
            if path.suffix.lower() in {".py", ".js", ".ts", ".go", ".rs", ".java", ".md"}:
                out.append(path)
    return out
def _tags(path: Path) -> dict:
    start = time.monotonic()
    text = path.read_text(encoding="utf-8", errors="replace")
    if time.monotonic() - start > PARSE_BUDGET_S:
        return {"defs": [], "refs": []}
    defs = [m.group(1) for line in text.splitlines() if (m := DEF_RE.match(line))]
    refs = REF_RE.findall(text)
    return {"defs": defs, "refs": refs}
def _cache(root: Path) -> sqlite3.Connection:
    db = root / ".chaos-engine-state" / "repomap-tags.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE IF NOT EXISTS tags (rel TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, tags_json TEXT)")
    return conn
def collect_tags(root: Path) -> dict[str, dict]:
    root = Path(root)
    conn = _cache(root)
    found: dict[str, dict] = {}
    try:
        for path in _walk(root):
            rel = str(path.relative_to(root)).replace("\\", "/")
            st = path.stat()
            row = conn.execute("SELECT mtime_ns, size, tags_json FROM tags WHERE rel=?", (rel,)).fetchone()
            if row and int(row[0]) == int(st.st_mtime_ns) and int(row[1]) == int(st.st_size):
                found[rel] = json.loads(row[2])
                continue
            tags = _tags(path)
            conn.execute("INSERT OR REPLACE INTO tags(rel, mtime_ns, size, tags_json) VALUES (?,?,?,?)", (rel, int(st.st_mtime_ns), int(st.st_size), json.dumps(tags)))
            found[rel] = tags
        conn.commit()
    finally:
        conn.close()
    return found
def pagerank(tags: dict[str, dict], *, active: set[str] | None = None, mentioned: set[str] | None = None, iters: int = 15) -> dict[str, float]:
    files = list(tags)
    if not files:
        return {}
    definers: dict[str, list[str]] = {}
    for rel, info in tags.items():
        for name in info.get("defs") or []:
            definers.setdefault(name, []).append(rel)
    edges: dict[str, dict[str, float]] = {f: {} for f in files}
    active = active or set()
    mentioned = mentioned or set()
    for src, info in tags.items():
        counts: dict[str, int] = {}
        for ref in info.get("refs") or []:
            counts[ref] = counts.get(ref, 0) + 1
        for name, nrefs in counts.items():
            dests = definers.get(name) or []
            if not dests:
                continue
            mul = math.sqrt(nrefs)
            if name.startswith("_") or len(dests) > 5:
                mul *= 0.1
            if src in active:
                mul *= 50
            if name in mentioned and len(name) >= 8:
                mul *= 10
            for dst in dests:
                if dst == src:
                    continue
                edges[src][dst] = edges[src].get(dst, 0.0) + mul
    n = float(len(files))
    rank = {f: 1.0 / n for f in files}
    damp = 0.85
    for _ in range(iters):
        nxt = {f: (1.0 - damp) / n for f in files}
        for src, dests in edges.items():
            total = sum(dests.values()) or 1.0
            for dst, w in dests.items():
                nxt[dst] += damp * rank[src] * (w / total)
        rank = nxt
    return rank
def render_map(root: Path, *, max_map_tokens: int = 1024, active: set[str] | None = None) -> str:
    tags = collect_tags(Path(root))
    rank = pagerank(tags, active=active)
    ordered = sorted(rank, key=lambda k: (-rank[k], k))
    budget = max(1, int(max_map_tokens))
    if not active:
        budget *= 2
    lines: list[str] = []
    used = 0
    for rel in ordered:
        defs = tags.get(rel, {}).get("defs") or []
        line = rel + (": " + ", ".join(defs[:8]) if defs else "")
        cost = max(1, len(line.split()))
        if used + cost > budget and lines:
            break
        lines.append(line)
        used += cost
    return "\n".join(lines)
def fits_budget(text: str, max_map_tokens: int, *, tol: float = 0.15) -> bool:
    used = max(1, len(text.split()))
    cap = max(1, int(max_map_tokens))
    return used <= int(cap * (1.0 + tol) + 8)
