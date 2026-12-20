"""Issue 448: job-search is one skill and one abstraction check."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADDON = ROOT / "addons" / "job-search"

def test_job_search_has_one_skill_md() -> None:
    skills = sorted(path.relative_to(ADDON).as_posix() for path in ADDON.rglob("SKILL.md"))
    assert skills == ["SKILL.md"]

def test_check_abstraction_is_not_duplicated() -> None:
    checkers = sorted(path.relative_to(ADDON).as_posix() for path in ADDON.rglob("*") if path.is_file() and path.suffix == ".py" and "check_abstraction" in path.name and "__pycache__" not in path.parts)
    assert checkers == ["scripts/check_abstraction.py"]
