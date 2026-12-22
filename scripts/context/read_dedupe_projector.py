#!/usr/bin/env python3
"""Duplicate file-read deduplication & pre-dispatch token budget projector (#1173)."""
from __future__ import annotations

import ast
import hashlib
import json
import re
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


def fold_recursive_stack_trace(text: str) -> str:
    """Pre-cache reducer collapsing repeated stack-trace frames into <frame xK>."""
    lines = str(text or "").splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        j = i + 1
        while j < len(lines) and lines[j] == lines[i]:
            j += 1
        if j - i >= 2 and lines[i].lstrip().casefold().startswith(("file ", "at ", "traceback")):
            out.append(f"{lines[i]} <frame x{j - i}>")
        else:
            out.extend(lines[i:j])
        i = j
    return "\n".join(out)


def fold_passing_test_stdout(text: str) -> str:
    """Pre-cache reducer summarizing noisy passing test output."""
    lines = str(text or "").splitlines()
    if any(tok in str(text).casefold() for tok in ("failed", "error:", "exception:", "assertionerror", "fail:")):
        return fold_recursive_stack_trace(text)
    passed = [ln for ln in lines if re.search(r"\b(?:passed|ok)\b", ln, re.I)]
    return f"[passing-test-summary lines={len(lines)}] {passed[-1]}" if len(lines) > 20 and passed else str(text)


def ast_repo_map_skeletonize(source: str, budget_tokens: int, *, task_identifiers: Sequence[str] = ()) -> str:
    """Pure-stdlib AstRepoMap skeletonizer + LongCodeZip 0/1 Knapsack block selector."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source[: max(0, budget_tokens * 4)]
    lines = source.splitlines()
    goal = {str(t).casefold() for t in task_identifiers}
    blocks: list[tuple[int, int, str, int, int]] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            s, e = int(node.lineno), int(getattr(node, "end_lineno", node.lineno))
            full = "\n".join(lines[s - 1:e])
            sig = f"{lines[s - 1]}\n    \u22ee"
            toks = set(re.findall(r"[a-z0-9_]+", full.casefold()))
            val = 10 + 50 * len(toks & goal) + (5 if node.name.casefold() in goal else 0)
            blocks.append((s, e, full, max(1, estimate_tokens(full) - estimate_tokens(sig)), val))
    skel_cost = sum(estimate_tokens(f"{lines[s - 1]}\n    \u22ee") for s, _e, _f, _c, _v in blocks)
    cap = max(0, int(budget_tokens) - skel_cost)
    if cap <= 0 or not blocks:
        return "\n".join(f"{lines[s - 1]}\n    \u22ee" for s, _e, _f, _c, _v in blocks) or source
    cap = min(cap, sum(b[3] for b in blocks))
    if len(blocks) * cap > 200_000:
        ranked = sorted(range(len(blocks)), key=lambda i: blocks[i][4] / max(blocks[i][3], 1), reverse=True)
        chosen: set[int] = set()
        used = 0
        for i in ranked:
            if used + blocks[i][3] <= cap:
                chosen.add(i)
                used += blocks[i][3]
    else:
        dp = [0] * (cap + 1)
        pick: list[list[bool]] = [[False] * (cap + 1) for _ in blocks]
        for i, (_s, _e, _f, cost, val) in enumerate(blocks):
            for w in range(cap, cost - 1, -1):
                if dp[w - cost] + val > dp[w]:
                    dp[w] = dp[w - cost] + val
                    pick[i][w] = True
        chosen = set()
        w = cap
        for i in range(len(blocks) - 1, -1, -1):
            if pick[i][w]:
                chosen.add(i)
                w -= blocks[i][3]
    out = [blocks[i][2] if i in chosen else f"{lines[blocks[i][0] - 1]}\n    \u22ee" for i in range(len(blocks))]
    return "\n\n".join(out)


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
