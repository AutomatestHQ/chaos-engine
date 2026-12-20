"""Issue 545: read budget, memory card, consultant decision, dead references."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402

CONTEXT_BUDGET = runtime_root(ROOT) / "context_budget.py"
DEAD_REFERENCE = ROOT / "scripts" / "ci" / "dead_reference.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"

def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

class Issue545OrchestratorBudgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.budget = _load(CONTEXT_BUDGET, "ce_issue_545_budget")

    def test_product_read_warns_at_25_denies_at_50_and_exempts_retrieve(self) -> None:
        session = "issue-545-budget"
        self.budget.product_read_state_path(session).unlink(missing_ok=True)
        read = {"file_path": "harness/runtime/context_budget.py"}
        for _ in range(24):
            self.budget.product_read_post_note(session, "Read", read, execution_mode="orchestrated")
        warned = self.budget.product_read_post_note(session, "Grep", {"pattern": "budget"}, execution_mode="orchestrated")
        self.assertIn("25", warned)
        self.assertIn("dispatch a scoped writer or consultant", warned.casefold())
        early = self.budget.product_read_block_reason(session, "Read", read, execution_mode="orchestrated")
        self.assertIsNone(early)
        for _ in range(24):
            self.budget.product_read_post_note(session, "Grep", {"pattern": "budget"}, execution_mode="orchestrated")
        denied = self.budget.product_read_block_reason(session, "Read", read, execution_mode="orchestrated")
        self.assertIsNotNone(denied)
        self.assertIn("50", denied or "")
        self.assertIsNone(self.budget.product_read_block_reason(session, "Read", read, execution_mode="single"))
        retrieve = {"command": "python3 harness/tool.py retrieve --store graphify", }
        self.assertIsNone(self.budget.product_read_block_reason(session, "Shell", retrieve, execution_mode="orchestrated"))
        self.assertEqual("", self.budget.product_read_post_note(session, "Shell", retrieve, execution_mode="orchestrated"), )
        self.budget.product_read_post_note(session, "Task", {"prompt": "writer"}, execution_mode="orchestrated")
        self.assertIsNone(self.budget.product_read_block_reason(session, "Read", read, execution_mode="orchestrated"))

    def test_session_memory_card_lists_at_most_five_titles(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            topics = Path(temporary) / ".memory" / "topics"
            topics.mkdir(parents=True)
            for index in range(1, 9):
                (topics / f"{index:02d}-topic.md").write_text(f"# Topic {index}\nbody that must stay off the card\n", encoding="utf-8", )
            card = self.budget.session_memory_card(Path(temporary))
        self.assertLessEqual(int(card["listed"]), 5)
        self.assertEqual(5, len(card["titles"]))
        self.assertIn("Topic 1", card["text"])
        self.assertIn("Topic 5", card["text"])
        self.assertNotIn("Topic 6", card["text"])
        self.assertNotIn("body that must stay off the card", card["text"])

    def test_consultant_decision_rejects_a_decision_that_omits_covering_tests(self) -> None:
        omitted = self.budget.consultant_decision_rejection("treat a prior install as core_install_py only")
        self.assertIsNotNone(omitted)
        self.assertIn("omitted covering tests", omitted or "")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tests = root / "tests" / "scripts"
            tests.mkdir(parents=True)
            covering = tests / "test_chaos_engine_bootstrap.py"
            covering.write_text("def test_rollback():\n    return 1\n", encoding="utf-8")
            named = ("Decision: narrow the prior-install check.\n" "Covering tests: tests/scripts/test_chaos_engine_bootstrap.py\n" "Expected: rollback still fails when only core_install_py is present.\n")
            self.assertIsNone(self.budget.consultant_decision_rejection(named, root))
            missing = named.replace("tests/scripts/test_chaos_engine_bootstrap.py", "tests/scripts/test_missing_rollback.py", )
            rejected = self.budget.consultant_decision_rejection(missing, root)
        self.assertIsNotNone(rejected)
        self.assertIn("missing covering test", rejected or "")

    def test_dead_reference_check_fails_until_the_path_exists(self) -> None:
        workflow = CI.read_text(encoding="utf-8")
        self.assertIn("scripts/ci/dead_reference.py", workflow)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            skill = root / "harness" / "skills" / "demo"
            skill.mkdir(parents=True)
            skill_file = skill / "SKILL.md"
            skill_file.write_text("See [consult first](references/consult-first.md).\n", encoding="utf-8", )
            failed = subprocess.run([sys.executable, str(DEAD_REFERENCE), str(root)], capture_output=True, text=True, check=False, )
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("references/consult-first.md", failed.stderr)
            target = skill / "references" / "consult-first.md"
            target.parent.mkdir(parents=True)
            target.write_text("# Consult first\n", encoding="utf-8")
            passed = subprocess.run([sys.executable, str(DEAD_REFERENCE), str(root)], capture_output=True, text=True, check=False, )
        self.assertEqual(0, passed.returncode, passed.stderr)

if __name__ == "__main__":
    unittest.main()
