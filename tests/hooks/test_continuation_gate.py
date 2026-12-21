"""Unit tests for hooks/continuation_gate.py (Issue #495 REQ-2..REQ-5)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

# Prefer harness/hooks when present, else repo hooks/.
_ROOT = Path(__file__).resolve().parents[2]
_HOOKS = _ROOT / "harness" / "hooks"
if not _HOOKS.is_dir():
    _HOOKS = _ROOT / "hooks"
sys.path.insert(0, str(_HOOKS))
import continuation_gate as cg  # noqa: E402

class ContinuationGateTest(unittest.TestCase):
    def test_decision_function_covers_all_req5_ac1_cases(self) -> None:
        # 1. No active ledger -> allow stop
        self.assertFalse(cg.evaluate_continuation(ledger_active=False)["continue_loop"])
        # 2. Foreign session ledger -> allow stop
        r_foreign = cg.evaluate_continuation(ledger_active=True, session_matches=False, open_items=[{"id": "I1"}])
        self.assertFalse(r_foreign["continue_loop"])
        self.assertEqual("foreign_session_ledger", r_foreign["reason"])
        # 3. All done -> allow stop
        r_done = cg.evaluate_continuation(ledger_active=True, open_items=[])
        self.assertFalse(r_done["continue_loop"])
        self.assertEqual("all_items_closed", r_done["reason"])
        # 4. Open items -> block stop (exit 2) with resume text + fixed suffix
        r_open = cg.evaluate_continuation(ledger_active=True, open_items=[{"id": "I2"}], resume_text="Resume at: implement I2", )
        self.assertTrue(r_open["continue_loop"])
        self.assertEqual(2, r_open["exit_code"])
        self.assertIn("Resume at: implement I2", r_open["prompt"])
        self.assertIn("Do the `Resume at:` action, then checkpoint.", r_open["prompt"])
        # 5. Iteration cap -> allow stop
        r_cap = cg.evaluate_continuation(ledger_active=True, open_items=[{"id": "I2"}], iterations_used=25, max_iterations=25)
        self.assertFalse(r_cap["continue_loop"])
        self.assertEqual("max_iterations_reached", r_cap["reason"])
        # 6. Stall breaker (2 consecutive zero-progress iterations) -> blocked: stalled
        r_stall = cg.evaluate_continuation(ledger_active=True, open_items=[{"id": "I2"}], stalled_iterations=2)
        self.assertFalse(r_stall["continue_loop"])
        self.assertEqual("blocked: stalled", r_stall["reason"])
        # 7. Repeated failing Check hash (3x) -> allow stop
        r_rep = cg.evaluate_continuation(ledger_active=True, open_items=[{"id": "I2"}], same_fail_hash_count=3)
        self.assertFalse(r_rep["continue_loop"])
        self.assertEqual("blocked: repeated_failure", r_rep["reason"])
        # 8. User abort -> allow stop
        r_abort = cg.evaluate_continuation(ledger_active=True, open_items=[{"id": "I2"}], user_aborted=True)
        self.assertFalse(r_abort["continue_loop"])
        self.assertEqual("user_aborted", r_abort["reason"])
        # 9. Compaction pending -> never re-trigger during compaction
        r_cmp = cg.evaluate_continuation(ledger_active=True, open_items=[{"id": "I2"}], compaction_pending=True)
        self.assertFalse(r_cmp["continue_loop"])
        self.assertEqual("compaction_pending", r_cmp["reason"])

    def test_split_depth_cap_prevents_infinite_splitting(self) -> None:
        self.assertEqual("split I1", cg.next_action_after_failures("I1", failed_checks=2, split_depth=0))
        self.assertIn("blocked: needs-orchestrator", cg.next_action_after_failures("I1.1", failed_checks=2, split_depth=1))

    def test_working_tree_fingerprint_invalidates_on_uncommitted_edit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f = root / "mod.py"
            f.write_text("x = 1\n", encoding="utf-8")
            fp1 = cg.working_tree_fingerprint(root, ["mod.py"])
            f.write_text("x = 2\n", encoding="utf-8")
            fp2 = cg.working_tree_fingerprint(root, ["mod.py"])
            self.assertNotEqual(fp1, fp2)

    def test_scratchpad_stays_within_60_lines_and_overflows_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tasks_dir = Path(td)
            many_decisions = [f"Decision {i}" for i in range(80)]
            scratch, decisions = cg.write_scratchpad_atomic(
                tasks_dir,
                "task-495",
                goal="Deliver REQ-1..REQ-6",
                current_item="I2",
                decisions=many_decisions,
                files_touched=["runtime/task_ledger.py"],
                last_check_tail=["Ran 6 tests in 0.01s", "OK"],
                next_action="wire Stop hook",
            )
            scratch_lines = scratch.read_text(encoding="utf-8").splitlines()
            self.assertLessEqual(len(scratch_lines), cg.SCRATCHPAD_MAX_LINES)
            self.assertTrue(decisions.is_file())
            self.assertIn("Decision 0", decisions.read_text(encoding="utf-8"))

    def test_run_check_command_handles_missing_binary_and_timeout(self) -> None:
        import subprocess
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            res = cg.run_check_command(root, "definitely-missing-ce-binary-xyz --version", [])
            self.assertEqual(127, res["returncode"])
            self.assertTrue(res["fail_hash"])
            self.assertTrue(any("failed to launch" in line for line in res["tail"]))
            with mock.patch.object(cg, "_run_configured_shell_check", side_effect=subprocess.TimeoutExpired("x", 1)):
                timed = cg.run_check_command(root, "sleep 10", [], timeout=1)
            self.assertEqual(124, timed["returncode"])
            self.assertTrue(any("timed out" in line for line in timed["tail"]))

if __name__ == "__main__":
    unittest.main()