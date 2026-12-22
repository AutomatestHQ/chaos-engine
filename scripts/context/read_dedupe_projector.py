#!/usr/bin/env python3
"""Duplicate file-read deduplication & pre-dispatch token budget projector (#1173)."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


def normalize_relpath(path: str) -> str:
    text = path.replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text


def content_sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def estimate_tokens(text: str) -> int:
    raw = len(text.encode("utf-8"))
    return 0 if raw == 0 else (raw + 3) // 4


@dataclass(frozen=True)
class ProjectionResult:
    entries: tuple[dict[str, Any], ...]
    tombstoned_count: int
    before_tokens: int
    after_tokens: int
    before_bytes: int
    after_bytes: int
    within_budget: bool
    would_exceed_limit: bool

    @property
    def saved_tokens(self) -> int:
        return self.before_tokens - self.after_tokens

    @property
    def saved_bytes(self) -> int:
        return self.before_bytes - self.after_bytes


def _is_file_read(entry: dict[str, Any]) -> bool:
    return entry.get("kind") == "file_read" or (
        entry.get("role") == "tool" and "path" in entry and "content" in entry
    )


def _payload_bytes(entries: Sequence[dict[str, Any]]) -> int:
    return len(json.dumps(list(entries), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _entries_tokens(entries: Sequence[dict[str, Any]]) -> int:
    total = 0
    for item in entries:
        content = item.get("content")
        if isinstance(content, str):
            total += estimate_tokens(content)
        else:
            total += estimate_tokens(json.dumps(item, ensure_ascii=False))
    return total


def dedupe_and_project(
    entries: Sequence[dict[str, Any]],
    *,
    max_tokens: int = 100_000,
    max_bytes: int = 1_000_000,
) -> ProjectionResult:
    """Collapse older identical (relpath, sha256) file reads to 1-line tombstones."""
    cloned = [dict(item) for item in entries]
    before_tokens = _entries_tokens(cloned)
    before_bytes = _payload_bytes(cloned)

    newest_idx: dict[tuple[str, str], int] = {}
    keys: dict[int, tuple[str, str]] = {}
    for idx, item in enumerate(cloned):
        if not _is_file_read(item):
            continue
        rel = normalize_relpath(str(item.get("path", "")))
        body = str(item.get("content", ""))
        digest = str(item.get("sha256") or content_sha256(body))
        key = (rel, digest)
        keys[idx] = key
        newest_idx[key] = idx

    tombstoned = 0
    for idx, key in keys.items():
        keep_at = newest_idx[key]
        if idx == keep_at:
            continue
        rel, digest = key
        cloned[idx]["content"] = f"[deduped-read: path={rel} sha256={digest} kept_at={keep_at}]"
        cloned[idx]["sha256"] = digest
        cloned[idx]["deduped"] = True
        tombstoned += 1

    after_tokens = _entries_tokens(cloned)
    after_bytes = _payload_bytes(cloned)
    within = after_tokens <= max_tokens and after_bytes <= max_bytes
    return ProjectionResult(
        entries=tuple(cloned),
        tombstoned_count=tombstoned,
        before_tokens=before_tokens,
        after_tokens=after_tokens,
        before_bytes=before_bytes,
        after_bytes=after_bytes,
        within_budget=within,
        would_exceed_limit=not within,
    )
