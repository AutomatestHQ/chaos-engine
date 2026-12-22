"""Incremental file-delta indexer with orphan retirement and 4xx circuit break."""
from __future__ import annotations
import hashlib, json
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

def sync(root: Path, store: GraphStore, extractor_ver: str = "1") -> dict:
    root = Path(root)
    seen = {}
    skipped = updated = retired = 0
    for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = path.relative_to(root).as_posix()
        if ".git" in Path(rel).parts:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        seen[rel] = digest
        row = store.db.execute("SELECT content_sha256, extractor_ver FROM source_lineage WHERE source_relpath=?", (rel,)).fetchone()
        if row and row[0] == digest and row[1] == extractor_ver:
            skipped += 1
            continue
        if row:
            store.expire_subject(rel)
        keys = [f"{rel}#0"]
        store.db.execute(
            "INSERT INTO source_lineage(source_relpath,content_sha256,extractor_ver,target_row_keys_json,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(source_relpath) DO UPDATE SET content_sha256=excluded.content_sha256, extractor_ver=excluded.extractor_ver, "
            "target_row_keys_json=excluded.target_row_keys_json, updated_at=excluded.updated_at",
            (rel, digest, extractor_ver, json.dumps(keys), _now()),
        )
        store.add_edge(rel, "content", digest, _now())
        updated += 1
    existing = [r[0] for r in store.db.execute("SELECT source_relpath FROM source_lineage")]
    for rel in existing:
        if rel not in seen:
            store.expire_subject(rel)
            store.db.execute("DELETE FROM source_lineage WHERE source_relpath=?", (rel,))
            retired += 1
    store.db.commit()
    return {"skipped": skipped, "updated": updated, "retired": retired}
