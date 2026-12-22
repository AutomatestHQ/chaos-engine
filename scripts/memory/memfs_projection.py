"""Bounded markdown memory blocks with identical max_chars on write and sync."""
from __future__ import annotations
import hashlib
from pathlib import Path

class MemfsError(ValueError):
    pass

def write_block(path: Path, block_id: str, body: str, max_chars: int, valid_from: str) -> dict:
    if len(body) > max_chars:
        raise MemfsError(f"max_chars {max_chars} exceeded")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    text = (
        f"---\nblock_id: {block_id}\nmax_chars: {max_chars}\nsha256: {digest}\n"
        f"valid_from: {valid_from}\nsuperseded_at:\n---\n{body}"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return {"block_id": block_id, "sha256": digest, "max_chars": max_chars}

def sync_block(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    head, body = text.split("---\n", 2)[1:]
    meta = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    max_chars = int(meta["max_chars"])
    if len(body) > max_chars:
        raise MemfsError("git sync max_chars mismatch")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    if digest != meta["sha256"]:
        raise MemfsError("sha256 mismatch")
    return meta
