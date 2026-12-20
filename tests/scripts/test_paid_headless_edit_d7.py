"""Paid brief_ok receipt authorizes a headless host direct edit."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import execution_workflows_corpus, hooks_root, references_root  # noqa: E402
DENIAL = "delegation ladder: a direct host edit needs rung=direct."
SENTENCE = ("After a delivery merges, remove this repository's other worktrees and " "leave one checkout fast-forwarded to origin/main, then refresh Graphify and MemPalace.")
BRIEF = "\n".join(
    [
        "goal: fix the parser",
        "file scope: rules/operation_boundary.py",
        "behavior to preserve: true force pushes stay refused",
        "acceptance checks: the new tests fail before the fix",
        "test command: python3 -m pytest -q tests/scripts/test_delete_guard_parser_and_marker_251.py",
        "stop conditions: stop if another production file is required",
    ]
)

def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

GATE = load("ce_paid_headless_edit_d7", hooks_root(ROOT) / "delegation_gate.py")

def _brief(root: Path) -> str:
    path = root / "brief.md"
    path.write_text(BRIEF, encoding="utf-8")
    return path.as_posix()

def _receipt(root: Path, **overrides: object) -> dict:
    payload = {
        "rung": "free",
        "effort": "high",
        "free": "selected",
        "why": "smartest reachable free model",
        "mechanical": False,
        "escalated": False,
        "prior": "",
        "tier": "cheapest",
        "brief_ok": True,
        "brief": "",
        "root": root.resolve().as_posix(),
        "recorded_at": 1_000.0,
    }
    payload.update(overrides)
    path = GATE.receipt_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload

def _root(temporary: str) -> Path:
    root = Path(temporary)
    (root / "skills" / "chaos-engine").mkdir(parents=True)
    (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
    GATE.set_execution_mode(root, "orchestrated")
    return root

def _direct(root: Path):
    return GATE.writer_block("edit_file", {"path": "hooks/guard.py"}, (), root, now=1_000.0, is_subagent=False, )

class PaidHeadlessEditD7Test(unittest.TestCase):
    def test_paid_brief_ok_authorizes_headless_direct_edit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = _root(temporary)
            brief = _brief(root)
            _receipt(root, rung="paid", free="too-complex", effort="low", brief=brief, brief_ok=True)
            result = _direct(root)
            self.assertIsNone(result)
            self.assertNotIn(DENIAL, result or "")

    def test_free_receipt_still_denies_headless_direct_edit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = _root(temporary)
            brief = _brief(root)
            _receipt(root, rung="free", free="selected", effort="high", brief=brief, brief_ok=True)
            result = _direct(root)
            self.assertIn(DENIAL, result or "")

    def test_missing_receipt_still_denies_headless_direct_edit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = _root(temporary)
            result = _direct(root)
            self.assertIn(DENIAL, result or "")

    def test_paid_brief_not_ok_still_denies_headless_direct_edit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = _root(temporary)
            brief = _brief(root)
            _receipt(root, rung="paid", free="too-complex", effort="low", brief=brief, brief_ok=False)
            result = _direct(root)
            self.assertIn(DENIAL, result or "")

    def test_cleanup_at_close_keeps_one_checkout_on_origin_main(self) -> None:
        text = execution_workflows_corpus(ROOT)
        self.assertIn(SENTENCE, text)
