"""Issue 426: a block is not a product failure, and an uninspected refusal names what it found.

D4, D6, and D8 already hold on this tree (no writer `--max-turns`, the version and
env-unavailable tests pass, and the launch paragraph has one home). D2's token-economy
reds and D3's injected task_start gap are gone on this base. This file covers the
behaviors that still wasted a turn.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import unittest
from contextlib import redirect_stdout
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, skills_root  # noqa: E402
GUARD_PATH = hooks_root(ROOT) / "guard.py"
REFLECTION_PATH = hooks_root(ROOT) / "reflection.py"
SKILL = skills_root(ROOT) / "chaos-engine" / "SKILL.md"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DeliveryWaste426(unittest.TestCase):
    def setUp(self) -> None:
        self.ledger_root = Path("/tmp") / "ce-426-ledger" / self.id().replace(".", "_")
        shutil.rmtree(self.ledger_root, ignore_errors=True)
        self.ledger_root.mkdir(parents=True)
        os.environ["TMPDIR"] = str(self.ledger_root)
        self.guard = _load("guard_426", GUARD_PATH)
        self.reflection = _load("reflection_426", REFLECTION_PATH)
        self.guard.reflection = self.reflection
        self.session = "session-426"

    def _record(self, command: str, stderr: str, observation: str) -> str:
        event = {
            "hook_event_name": "PostToolUseFailure",
            "tool_name": "Bash",
            "session_id": self.session,
            "tool_use_id": observation,
            "tool_input": {"command": command},
            "tool_response": {"exit_code": 128, "stderr": stderr, "status": "failed"},
        }
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.guard._record_failed_result(event, "PostToolUseFailure", (command,), "Bash", self.session)
        return buffer.getvalue()

    def test_block_is_not_a_product_failure(self) -> None:
        network = ("fatal: unable to access 'https://github.com/ShaftHQ/chaos-engine.git/': " "Failed to connect to github.com port 443 after 132755 ms")
        upstream = "fatal: branch 'ChaosEngine/413-j-state' has no upstream information"
        denial = "ChaosEngine rejected destructive broad scope. branch=uninspected fragment=python3 launch.py"
        before = self.reflection.attempted_failure_count(self.session)
        notes = [self._record("git fetch", network, "net"), self._record("git push", upstream, "up"), self._record("python3 launch.py", denial, "deny"), ]
        self.assertEqual(before, self.reflection.attempted_failure_count(self.session))
        self.assertIsNone(self.reflection.pending_checkpoint(self.session))
        for note in notes:
            self.assertNotIn("third-fix", note)
            payload = json.loads(note.strip().splitlines()[-1])
            reason = payload["additionalContext"]
            self.assertEqual(1, len(reason.splitlines()))
            self.assertNotIn("\n", reason)
        classes = [item.get("failureClass") for item in self.reflection.entries(self.session) if item.get("kind") == "task-failure"]
        self.assertEqual(["blocked", "blocked", "blocked"], classes)
        failure_class, tool = self.guard.classify_result_failure({"exit_code": 1, "stderr": "AssertionError: 1 != 2"}, ("pytest tests/scripts/test_delivery_waste_426.py",), )
        self.assertEqual("tool-failure", failure_class)
        self.assertIsNone(tool)
        product = self._record("pytest tests/scripts/test_delivery_waste_426.py", "AssertionError: 1 != 2", "prod")
        self.assertEqual(1, self.reflection.attempted_failure_count(self.session))
        self.assertNotIn("third-fix", product)
        self.assertIsNone(self.reflection.pending_checkpoint(self.session))

    def test_uninspected_refusal_names_the_destructive_text(self) -> None:
        folder = Path("/tmp/ce426-launch")
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        script = folder / "launch.py"
        script.write_text("import subprocess\ncmd = ['echo', 'ok']\nsubprocess.run(cmd)\nnote = 'rm -rf /'\n", encoding="utf-8", )
        command = f"python3 {script}"
        inspected, found = self.guard._inspect_command_text((command,), folder)
        reason = self.guard._destructive_scope_reason(inspected, folder, False, found=found)
        self.assertIn("branch=uninspected", reason)
        self.assertIn("rm -rf /", reason)
        self.assertIn(str(script), reason)
        safe = folder / "safe.py"
        safe.write_text("import subprocess\nsubprocess.run(['echo', 'ok'])\n", encoding="utf-8")
        safe_command = f"python3 {safe}"
        safe_inspected, safe_found = self.guard._inspect_command_text((safe_command,), folder)
        self.assertEqual("", self.guard._destructive_scope_reason(safe_inspected, folder, False, found=safe_found), )

    def test_read_only_review_is_not_a_stall(self) -> None:
        skill = SKILL.read_text(encoding="utf-8")
        self.assertEqual(1, skill.count("no product-file change"))
        self.assertEqual(1, skill.count("delegate-log progress"))
        decisions = (SKILL.parent.parent.parent / "references" / "preserved-decisions.md").read_text(encoding="utf-8")
        self.assertIn("a read-only review that is still producing a report is not a stall", decisions, )
        self.assertIn("Reading, when reading is the work, is progress", decisions)
        self.assertIn("An exited process with no report is a stall", decisions)
        self.assertIn("Do not set --max-turns", decisions)


if __name__ == "__main__":
    unittest.main()
