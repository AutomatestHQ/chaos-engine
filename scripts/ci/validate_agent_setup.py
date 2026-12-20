#!/usr/bin/env python3
"""Unique-sentence check for the lean implement texts."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
import sys

_REPO = Path(__file__).resolve().parents[2]
_HARNESS = _REPO / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
from runtime.repo_layout import harness_root  # noqa: E402

RETIRED_LEAN_SENTENCES = frozenset({
    "- One blocking CI wait per push; retry at most once.",
    "Stop and report.",
    "- An in-tree copy is not a resolved upstream adapter, even when its unit test passes.",
})

_LEAN_PATHS = (
    "identity.md",
    "skills/chaos-engine/SKILL.md",
    "references/delegate-card.md",
    "references/parallel-streams.md",
    # Decisions cut from the always-loaded bundle stay sentences here.
    # This file is not linked, so its historical relative links are not a route.
    "references/preserved-decisions.md",
    # Same sentences when a markdown link would not resolve from references/.
    "references/preserved-decisions.txt",
)


def _sentences(text: str) -> list[str]:
    flat = " ".join(text.split())
    parts = re.split(r"(?<=[.!?])\s+", flat)
    return [part.strip() for part in parts if part.strip()]


def unique_sentence_loss(before: dict[str, str], after: dict[str, str]) -> list[tuple[str, str]]:
    """Sentences that had a single home and are absent after the edit."""
    surviving: set[str] = set()
    for text in after.values():
        surviving.update(_sentences(text))
    losses: list[tuple[str, str]] = []
    for path, text in before.items():
        for sentence in _sentences(text):
            if sentence in RETIRED_LEAN_SENTENCES or sentence in surviving:
                continue
            losses.append((path, sentence))
    return losses


def _file_at(root: Path, rev: str, relative: str) -> str | None:
    show = subprocess.run(
        ["git", "-C", str(root), "show", f"{rev}:{relative}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if show.returncode != 0:
        return None
    return show.stdout


