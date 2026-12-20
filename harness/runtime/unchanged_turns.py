#!/usr/bin/env python3
"""Stop two consecutive unchanged implement or fix turns.

Check-only and conversation turns do not count. This module does not add a cap.
"""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
_IGNORED_DIRS = {".git", "__pycache__", ".pytest_cache"}
_COUNTED = {"implement", "fix"}
_RANK = {"broken": 0, "miss": 1, "close": 2, "match": 3}
class UnchangedTurnsError(RuntimeError):
    """Two completed implement or fix turns left the tree fingerprint unchanged."""
def fingerprint(root: Path) -> str:
    """Path-plus-sha256 walk. Skips caches and git metadata."""
    base = Path(root)
    digest = hashlib.sha256()
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [name for name in dirnames if name not in _IGNORED_DIRS]
        for name in filenames:
            files.append(Path(dirpath) / name)
    for path in sorted(files):
        rel = path.relative_to(base).as_posix().encode("utf-8")
        digest.update(rel)
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()
def check_turn(
    state: dict,
    *,
    task_type: str,
    delegate: str,
    before: str | None,
    after: str | None,
    completed: bool,
) -> None:
    """Record one turn. Raise when two counted turns share a fingerprint."""
    if not completed or task_type not in _COUNTED:
        return
    if not before or not after:
        return
    if before != after:
        state["streak"] = 0
        return
    streak = int(state.get("streak") or 0) + 1
    state["streak"] = streak
    if streak >= 2:
        raise UnchangedTurnsError(
            f"{delegate} made {streak} unchanged turns. "
            "Recovery: change the tree or the brief before the next turn."
        )
def same_brief_retry(ranks: list[str]) -> str | None:
    """Report a retry that does not improve verdict rank.

    Rank order is broken < miss < close < match. Three retries with no rank
    improvement return escalate.
    """
    stagnant = 0
    for previous, current in zip(ranks, ranks[1:]):
        if _RANK[current] <= _RANK[previous]:
            stagnant += 1
    if stagnant >= 3:
        return "escalate"
    if stagnant >= 1:
        return "same-brief-retry"
    return None
