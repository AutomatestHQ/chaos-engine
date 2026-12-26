"""Skip overlay tests cleanly when an optional skill repo or private brain is absent.

Public family skills resolve from env overlay paths, then the standard cache
dir, then a sibling checkout. Private brains resolve only when their env var
is set. When the needed checkout is missing, raise SkipTest so a tree without
those clones stays green.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_HARNESS = str(ROOT / "harness")
if _HARNESS not in sys.path:
    sys.path.insert(0, _HARNESS)

from runtime import skill_overlay  # noqa: E402


def isolate_overlay_env(cache_dir: Path | None = None) -> dict[str, str | None]:
    """Point cache lookup at *cache_dir* and clear overlay env vars. Return prior values."""
    keys = (
        "CHAOS_ENGINE_SKILL_CACHE",
        "CHAOS_ENGINE_SKILL_OVERLAY_PATH",
        "SKILL_OVERLAY_PATH",
        "CHAOSCUT_BRAND_OVERLAY",
        "CHAOSCUT_BRAND_OVERLAY_PATH",
        "AUTOMATEST_BRAIN_DIR",
        "OMG_BRAIN_DIR",
    )
    previous = {key: os.environ.get(key) for key in keys}
    for key in keys:
        os.environ.pop(key, None)
    if cache_dir is not None:
        os.environ["CHAOS_ENGINE_SKILL_CACHE"] = str(cache_dir)
    return previous


def restore_overlay_env(previous: dict[str, str | None]) -> None:
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def skill_repo_or_skip(repo_id: str, repo_root: Path | None = None) -> Path:
    path = skill_overlay.resolve_skill_repo(repo_id, repo_root or ROOT, include_siblings=True)
    if path is None:
        raise unittest.SkipTest(f"optional skill repo not available: {repo_id}")
    return path
