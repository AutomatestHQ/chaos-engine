"""Incremental file-delta indexer with Contextual cAST chunking, orphan retirement & 4xx circuit break."""
from __future__ import annotations
import ast, hashlib, json, re
from datetime import datetime, timezone
from pathlib import Path
from runtime.bitemporal_graph import GraphStore

RETRYABLE = {408, 429, 500, 502, 503, 504}
NONRETRY = {400, 401, 403, 404, 422}

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def should_retry(status: int) -> bool:
    if status in NONRETRY:
        return False
    return status in RETRYABLE

def _pack_spans(relpath: str, wing: str, room: str, lines: list[str], spans: list[tuple[str, int, int]], max_chars: int) -> list[dict]:
    chunks: list[dict] = []
    cur_start = cur_end = 0
    cur_scopes: list[str] = []
    cur_body: list[str] = []
    def flush() -> None:
        if not cur_body:
            return
        body = "\n".join(cur_body)
        hdr = f"[{relpath}::{wing}/{room}::{'+'.join(cur_scopes[:3])}] [status:active]"
        chunks.append({"repo_relpath": relpath, "start_line": cur_start, "end_line": cur_end, "header": hdr, "text": f"{hdr}\n{body}", "chunk_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest()})
    for scope, s, e in spans:
        piece = "\n".join(lines[s - 1:e])
        if cur_body and sum(len(x) + 1 for x in cur_body) + len(piece) > max_chars:
            flush()
            cur_body, cur_scopes = [], []
        if not cur_body:
            cur_start = s
        cur_end = e
        cur_scopes.append(scope)
        cur_body.append(piece)
    flush()
    return chunks

def cast_chunk_file(relpath: str, text: str, *, wing: str = "repo", room: str = "core", max_chunk_chars: int = 1800) -> list[dict]:
    """Zero-LLM deterministic Contextual cAST split-then-merge chunker (0 overlap)."""
    lines = text.splitlines()
    if not lines:
        return []
    spans: list[tuple[str, int, int]] = []
    ext = Path(relpath).suffix.casefold()
    if ext == ".py":
        try:
            tree = ast.parse(text)
            defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
            if defs and int(defs[0].lineno) > 1:
                spans.append(("preamble", 1, int(defs[0].lineno) - 1))
            for node in defs:
                spans.append((node.name, int(node.lineno), int(getattr(node, "end_lineno", node.lineno))))
        except SyntaxError:
            spans = []
    elif ext in {".md", ".mdx"}:
        heads = [(i + 1, re.sub(r"^#+\s*", "", ln).strip()[:40]) for i, ln in enumerate(lines) if re.match(r"^#{1,3}\s+\S", ln)]
        for idx, (s, title) in enumerate(heads):
            e = heads[idx + 1][0] - 1 if idx + 1 < len(heads) else len(lines)
            spans.append((title, s, max(s, e)))
    elif ext in {".java", ".ts", ".tsx", ".js", ".go", ".rs"}:
        decls = [(i + 1, m.group(1)) for i, ln in enumerate(lines) if (m := re.search(r"\b(?:class|interface|enum|record|function|func|fn|def)\s+([A-Za-z_]\w*)", ln))]
        for idx, (s, name) in enumerate(decls):
            e = decls[idx + 1][0] - 1 if idx + 1 < len(decls) else len(lines)
            spans.append((name, s, max(s, e)))
    if not spans:
        spans = [("module", 1, len(lines))]
    return _pack_spans(relpath, wing, room, lines, spans, max_chunk_chars)

def _contained_file(root: Path, rel: str) -> Path | None:
    if not rel or "\\" in rel or rel.startswith("/") or "\x00" in rel:
        return None
    parts = Path(rel).parts
    if any(p in ("", ".", "..") for p in parts):
        return None
    base = root.resolve()
    cur = base
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            return None
    res = cur.resolve()
    return res if res.is_relative_to(base) and res.is_file() else None

def sync_paths(root: Path, store: GraphStore, relpaths: list[str], extractor_ver: str = "1") -> dict:
    """Fast single-path/subset incremental delta sync with cAST chunk lineage & containment."""
    root = Path(root)
    skipped = updated = retired = 0
    for rel in relpaths:
        path = _contained_file(root, rel)
        if path is None:
            if store.db.execute("SELECT 1 FROM source_lineage WHERE source_relpath=?", (rel,)).fetchone():
                store.expire_subject(rel)
                store.db.execute("DELETE FROM source_lineage WHERE source_relpath=?", (rel,))
                retired += 1
            continue
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        row = store.db.execute("SELECT content_sha256, extractor_ver FROM source_lineage WHERE source_relpath=?", (rel,)).fetchone()
        if row and row[0] == digest and row[1] == extractor_ver:
            skipped += 1
            continue
        if row:
            store.expire_subject(rel)
        chunks = cast_chunk_file(rel, raw.decode("utf-8", errors="replace"))
        keys = [f"{rel}#{i}" for i in range(len(chunks) or 1)]
        store.db.execute(
            "INSERT INTO source_lineage(source_relpath,content_sha256,extractor_ver,target_row_keys_json,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(source_relpath) DO UPDATE SET content_sha256=excluded.content_sha256, extractor_ver=excluded.extractor_ver, "
            "target_row_keys_json=excluded.target_row_keys_json, updated_at=excluded.updated_at",
            (rel, digest, extractor_ver, json.dumps(keys), _now()),
        )
        store.add_edge(rel, "content", digest, _now())
        updated += 1
    store.db.commit()
    return {"skipped": skipped, "updated": updated, "retired": retired}

def sync(root: Path, store: GraphStore, extractor_ver: str = "1") -> dict:
    root = Path(root)
    rels = [p.relative_to(root).as_posix() for p in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()) if ".git" not in p.relative_to(root).parts]
    res = sync_paths(root, store, rels, extractor_ver=extractor_ver)
    seen = set(rels)
    retired = res["retired"]
    for (rel,) in store.db.execute("SELECT source_relpath FROM source_lineage").fetchall():
        if rel not in seen:
            store.expire_subject(rel)
            store.db.execute("DELETE FROM source_lineage WHERE source_relpath=?", (rel,))
            retired += 1
    store.db.commit()
    res["retired"] = retired
    return res
