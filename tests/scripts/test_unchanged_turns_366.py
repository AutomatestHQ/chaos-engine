"""Two unchanged implement turns stop. Check-only turns do not count."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402

def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

TURNS = load("ce_unchanged_turns_366", runtime_root(ROOT) / "unchanged_turns.py")

def _touch(root: Path, name: str, text: str) -> str:
    path = root / name
    path.write_text(text, encoding="utf-8")
    fingerprint = TURNS.fingerprint(root)
    assert fingerprint
    return fingerprint

def test_fingerprint_ignores_caches_and_git_metadata(tmp_path: Path) -> None:
    before = _touch(tmp_path, "src.py", "print(1)\n")
    git = tmp_path / ".git" / "objects"
    git.mkdir(parents=True)
    (git / "ab").write_text("blob", encoding="utf-8")
    cache = tmp_path / "__pycache__"
    cache.mkdir()
    (cache / "src.pyc").write_bytes(b"\x00\x01")
    (tmp_path / ".pytest_cache" / "v").mkdir(parents=True)
    (tmp_path / ".pytest_cache" / "v" / "note").write_text("x", encoding="utf-8")
    assert TURNS.fingerprint(tmp_path) == before
    _touch(tmp_path, "src.py", "print(2)\n")
    assert TURNS.fingerprint(tmp_path) != before

def test_edit_then_two_unchanged_turns_stop(tmp_path: Path) -> None:
    first = _touch(tmp_path, "src.py", "one\n")
    second = _touch(tmp_path, "src.py", "two\n")
    state: dict = {}
    TURNS.check_turn(state, task_type="implement", delegate="writer-a", before=first, after=second, completed=True)
    TURNS.check_turn(state, task_type="implement", delegate="writer-a", before=second, after=second, completed=True)
    with pytest.raises(TURNS.UnchangedTurnsError) as caught:
        TURNS.check_turn(state, task_type="fix", delegate="writer-a", before=second, after=second, completed=True, )
    message = str(caught.value)
    assert "writer-a" in message
    assert "2" in message
    assert "recovery" in message.casefold()

def test_alternating_edits_do_not_stop(tmp_path: Path) -> None:
    state: dict = {}
    current = _touch(tmp_path, "src.py", "v1\n")
    sequence = ("v2\n", "v2\n", "v3\n", "v3\n")
    for text in sequence:
        nxt = _touch(tmp_path, "src.py", text)
        TURNS.check_turn(state, task_type="implement", delegate="writer-a", before=current, after=nxt, completed=True)
        current = nxt

def test_check_and_conversation_turns_do_not_count(tmp_path: Path) -> None:
    fingerprint = _touch(tmp_path, "src.py", "same\n")
    state: dict = {}
    for task_type in ("check", "conversation"):
        TURNS.check_turn(state, task_type=task_type, delegate="writer-a", before=fingerprint, after=fingerprint, completed=True, )
        TURNS.check_turn(state, task_type=task_type, delegate="writer-a", before=fingerprint, after=fingerprint, completed=True, )
    assert state.get("streak", 0) == 0
    TURNS.check_turn(state, task_type="implement", delegate="writer-a", before=fingerprint, after=fingerprint, completed=True)
    TURNS.check_turn(state, task_type="check", delegate="writer-a", before=fingerprint, after=fingerprint, completed=True)
    with pytest.raises(TURNS.UnchangedTurnsError):
        TURNS.check_turn(state, task_type="implement", delegate="writer-a", before=fingerprint, after=fingerprint, completed=True, )

def test_unreadable_fingerprint_resets_the_baseline() -> None:
    state = {"streak": 1}
    TURNS.check_turn(state, task_type="implement", delegate="writer-a", before=None, after="abc", completed=True)
    assert state["streak"] == 1
    TURNS.check_turn(state, task_type="fix", delegate="writer-a", before="", after="", completed=True)
    assert state["streak"] == 1
    TURNS.check_turn(state, task_type="implement", delegate="writer-a", before="abc", after="def", completed=True)
    assert state["streak"] == 0
    TURNS.check_turn(state, task_type="implement", delegate="writer-a", before="abc", after="abc", completed=True)
    assert state["streak"] == 1

def test_an_incomplete_turn_does_not_count() -> None:
    state: dict = {}
    TURNS.check_turn(state, task_type="implement", delegate="writer-a", before="abc", after="abc", completed=False)
    TURNS.check_turn(state, task_type="implement", delegate="writer-a", before="abc", after="abc", completed=False)
    assert state.get("streak", 0) == 0

def test_same_brief_retry_escalates_after_three_misses() -> None:
    assert TURNS.same_brief_retry(["miss"]) is None
    assert TURNS.same_brief_retry(["miss", "close"]) is None
    assert TURNS.same_brief_retry(["broken", "miss"]) is None
    assert TURNS.same_brief_retry(["miss", "miss"]) == "same-brief-retry"
    assert TURNS.same_brief_retry(["miss", "close", "close"]) == "same-brief-retry"
    assert TURNS.same_brief_retry(["close", "miss", "miss", "miss"]) == "escalate"

def test_this_module_does_not_add_a_pdca_cap() -> None:
    source = (runtime_root(ROOT) / "unchanged_turns.py").read_text(encoding="utf-8")
    assert "PDCA" not in source or "does not change the PDCA cap" in source
    assert "guard" not in source
