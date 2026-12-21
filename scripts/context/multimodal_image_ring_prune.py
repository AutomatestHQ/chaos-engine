#!/usr/bin/env python3
"""Sliding K=2 screenshot ring-buffer compaction (#1172)."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

PRUNE_IMAGES_AT = 6
KEEP_RECENT_IMAGES = 2


@dataclass(frozen=True)
class PruneResult:
    steps: tuple[dict[str, Any], ...]
    total_images_seen: int
    kept_images: int
    pruned_images: int
    tombstones: tuple[str, ...]
    bytes_before: int
    bytes_after: int


def _canonical_host(url: str) -> str:
    if not url:
        return "unknown"
    parsed = urlsplit(url.strip())
    return (parsed.hostname or "unknown").lower()


def _image_sha256(payload: str) -> str:
    raw: bytes
    try:
        raw = base64.b64decode(payload.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError):
        raw = payload.encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _serialized_bytes(steps: Sequence[dict[str, Any]]) -> int:
    return len(json.dumps(list(steps), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _image_slot(step: dict[str, Any]) -> tuple[str, str] | None:
    for key in ("image_base64", "screenshot_base64", "image_data"):
        val = step.get(key)
        if isinstance(val, str) and val:
            return key, val
    return None


def prune_image_ring(
    steps: Sequence[dict[str, Any]],
    *,
    prune_at: int = PRUNE_IMAGES_AT,
    keep_recent: int = KEEP_RECENT_IMAGES,
) -> PruneResult:
    """When visual frames > prune_at, replace older base64 payloads beyond newest keep_recent."""
    cloned = [copy.deepcopy(dict(s)) for s in steps]
    before = _serialized_bytes(cloned)
    visual_indices = [idx for idx, s in enumerate(cloned) if _image_slot(s) is not None]
    total = len(visual_indices)
    if total <= prune_at or keep_recent < 0:
        return PruneResult(tuple(cloned), total, total, 0, (), before, before)

    keep_set = set(visual_indices[-keep_recent:] if keep_recent > 0 else [])
    tombstones: list[str] = []
    for idx in visual_indices:
        if idx in keep_set:
            continue
        step = cloned[idx]
        slot = _image_slot(step)
        if slot is None:
            continue
        key, payload = slot
        host = _canonical_host(str(step.get("url") or ""))
        ax_nodes = int(step.get("ax_nodes") or len(step.get("ax_tree") or ()))
        digest = _image_sha256(payload)
        tombstone = f"[compacted-visual: sha256={digest}, url={host}, ax_nodes={ax_nodes}]"
        step[key] = None
        step["visual_tombstone"] = tombstone
        step["compacted_visual"] = True
        tombstones.append(tombstone)

    after = _serialized_bytes(cloned)
    kept = len(keep_set)
    return PruneResult(tuple(cloned), total, kept, len(tombstones), tuple(tombstones), before, after)
