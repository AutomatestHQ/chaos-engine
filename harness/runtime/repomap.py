"""Stdlib Personalized PageRank RepoMap. JSON SQLite cache. No pickle."""
from __future__ import annotations
import hashlib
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
def _git_head(root: Path) -> str:
    g = root / ".git"
    try:
        if g.is_file():
            g = (root / g.read_text(encoding="utf-8").split(":", 1)[1].strip()).resolve()
        head = (g / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head
        ref = head[4:].strip()
        common = (g / (g / "commondir").read_text(encoding="utf-8").strip()).resolve() if (g / "commondir").is_file() else g
        for base in (g, common):
            if (base / ref).is_file():
                return (base / ref).read_text(encoding="utf-8").strip()
        packed = common / "packed-refs"
        lines = packed.read_text(encoding="utf-8").splitlines() if packed.is_file() else []
        return next((ln.split()[0] for ln in lines if ln.endswith(" " + ref)), ref)
    except (OSError, IndexError):
        return ""
def _cache(root: Path) -> sqlite3.Connection:
    db = root / ".chaos-engine-state" / "repomap-tags.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE IF NOT EXISTS tags_v2 (rel TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, sha256 TEXT, tags_json TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
    head = _git_head(root)
    row = conn.execute("SELECT v FROM meta WHERE k='head'").fetchone()
    if row is None or row[0] != head:
        conn.execute("DELETE FROM tags_v2")
        conn.execute("INSERT OR REPLACE INTO meta(k, v) VALUES ('head', ?)", (head,))
    return conn
def collect_tags(root: Path) -> dict[str, dict]:
    """Cache hit needs equal st_mtime_ns, size and sha256; git HEAD change drops all rows."""
    root = Path(root)
    conn = _cache(root)
    found: dict[str, dict] = {}
    try:
        for path in _walk(root):
            rel = str(path.relative_to(root)).replace("\\", "/")
            st = path.stat()
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            row = conn.execute("SELECT mtime_ns, size, sha256, tags_json FROM tags_v2 WHERE rel=?", (rel,)).fetchone()
            if row and (int(row[0]), int(row[1]), row[2]) == (int(st.st_mtime_ns), int(st.st_size), sha):
                found[rel] = json.loads(row[3])
                continue
            tags = _tags(path)
            conn.execute("INSERT OR REPLACE INTO tags_v2(rel, mtime_ns, size, sha256, tags_json) VALUES (?,?,?,?,?)", (rel, int(st.st_mtime_ns), int(st.st_size), sha, json.dumps(tags)))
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
