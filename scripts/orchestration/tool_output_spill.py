"""Lossless spill of historical tool outputs longer than 2000 chars."""
from __future__ import annotations
import hashlib
from pathlib import Path
from scripts.safe_fs import write_private

LIMIT = 2000
PREVIEW = 160

def spill(turns: list[dict], scratch: Path, current_turn: int) -> list[dict]:
    out = []
    scratch.mkdir(parents=True, exist_ok=True)
    for item in turns:
        text = str(item.get("output") or "")
        age = current_turn - int(item.get("turn") or 0)
        if len(text) > LIMIT and age >= 2:
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            ref = write_private(scratch / f"{digest}.txt", text, [scratch])
            out.append({
                "turn": item.get("turn"),
                "preview_head_160": text[:PREVIEW],
                "total_bytes": len(text.encode("utf-8")),
                "sha256": digest,
                "local_artifact_ref": str(ref),
            })
        else:
            out.append(dict(item))
    return out
