"""Worker entry stays small, and a micro-worker brief must name it."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, skills_root, tool_entry  # noqa: E402

WORKER_ENTRY_MAX_BYTES = 900

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

GATE = _load("ce_worker_entry_gate", hooks_root(ROOT) / "delegation_gate.py")
LINT = _load("ce_worker_ce_entry", skills_root(ROOT) / "local-agency" / "scripts" / "worker_ce_entry.py", )

def _entry(*args: str) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    root = Path(tempfile.mkdtemp())
    env["HOME"] = str(root)
    env["USERPROFILE"] = str(root)
    return subprocess.run([sys.executable, str(tool_entry(ROOT)), "entry", *args], cwd=ROOT, env=env, capture_output=True, check=False, )

class WorkerEntryCommandTest(unittest.TestCase):
    def test_worker_flag_prints_the_contract(self) -> None:
        for args in (("--worker",), ("--role", "worker")):
            with self.subTest(args=args):
                completed = _entry(*args)
                self.assertEqual(0, completed.returncode, completed.stderr.decode("utf-8", "replace"))
                stdout = completed.stdout
                self.assertLessEqual(len(stdout), WORKER_ENTRY_MAX_BYTES)
                text = stdout.decode("utf-8")
                self.assertIn("ChaosEngine Worker Entry", text)
                self.assertNotIn("## Truth", text)
                folded = text.casefold()
                self.assertNotIn("retrospective", folded)
                self.assertNotIn("pull request", folded)

    def test_lint_accepts_worker_and_full_entry(self) -> None:
        self.assertEqual(LINT.lint_brief("ce_load: required\nRun tool.py entry --worker\n"), [])
        self.assertEqual(LINT.lint_brief("ce_load: required\nRun tool.py entry\n"), [])
        self.assertEqual(LINT.lint_brief("ce_load: required\nRun tool.py entry --full\n"), [])
        self.assertEqual(LINT.lint_brief("ce_load: required\nRun tool.py entry --role worker\n"), [])
        self.assertTrue(LINT.lint_brief("Run tool.py entry --worker\n"))
        self.assertTrue(LINT.lint_brief("ce_load: required\n"))

    def test_micro_worker_brief_without_worker_entry_is_refused(self) -> None:
        prompt = "\n".join(
            [
                "You are a micro-worker.",
                "goal: fix the parser",
                "file scope: harness/tool.py",
                "preserve: reviewers keep the full entry",
                "acceptance: the gate refuses a missing worker entry",
                "test command: python3 -m pytest -q tests/scripts/test_subagent_worker_entry.py",
                "stop: stop after the verify command",
                "Implement the worker entry.",
                "ce_load: required",
                "Before editing, run: python3 .chaos-engine/tool.py entry",
                GATE.ESSENTIAL_SUBAGENT_PILLARS,
            ]
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            self._paid(root)
            reason = GATE.writer_block("Task", {"subagent_type": "worker", "prompt": prompt}, (), root, now=1_000.0, )
            self.assertIn("entry --worker", reason or "")
            self.assertIn("ce_load: required", reason or "")
            allowed = GATE.writer_block("Task", {"subagent_type": "worker", "prompt": prompt + "\nBefore editing, run: python3 .chaos-engine/tool.py entry --worker\n", }, (), root, now=1_000.0, )
            self.assertIsNone(allowed)

    def test_reviewer_keeps_the_full_entry(self) -> None:
        prompt = "\n".join(
            [
                "You are a reviewer.",
                "goal: review the diff",
                "file scope: harness/tool.py",
                "preserve: existing denies stay",
                "acceptance: no product change",
                "test command: python3 -m pytest -q tests/scripts/test_ce_entry_coverage.py",
                "stop: stop after the review",
                "Run tool.py entry --full",
                "Implement nothing.",
                GATE.ESSENTIAL_SUBAGENT_PILLARS,
            ]
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            self._paid(root)
            reason = GATE.writer_block("Task", {"subagent_type": "chaos-engine-reviewer", "prompt": prompt}, (), root, now=1_000.0, )
            self.assertIsNone(reason)

    def _paid(self, root: Path) -> None:
        payload = {
            "rung": "paid",
            "effort": "low",
            "free": "unreachable-declined",
            "why": "host writer",
            "mechanical": False,
            "escalated": False,
            "prior": "",
            "tier": "cheapest",
            "brief_ok": True,
            "brief": "",
            "root": root.resolve().as_posix(),
            "recorded_at": 1_000.0,
        }
        path = GATE.receipt_path(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")

if __name__ == "__main__":
    unittest.main()
