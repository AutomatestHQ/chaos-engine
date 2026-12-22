"""#1205 Wave-6C TCE tests: prefix linter, cache breakpoints, model switch theorem, M=10 spill, knapsack & ledger."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "harness")]
from runtime import context_rot as cr, handoff_receipt as hr
from scripts.context import compaction_call_sanitizer as ccs, read_dedupe_projector as rdp
from scripts.orchestration import prompt_prefix_builder as ppb, tool_output_spill as tos, usage_budget_ledger as ubl

class Wave6TceTests(unittest.TestCase):
    def test_prefix_determinism_breakpoints_and_switch_theorem(self) -> None:
        self.assertIn("iso_timestamp", ppb.lint_prefix_determinism("now=2026-12-22T10:00:00Z"))
        self.assertEqual(ppb.canonical_tools_json([{"name": "z", "b": 1, "a": 2}, {"name": "a"}]), '[{"name":"a"},{"a":2,"b":1,"name":"z"}]')
        bp = ppb.lint_cache_breakpoints([{"text": "x" * 100, "cache_control": True}] * 5, model_family="haiku")
        self.assertFalse(bp["ok"])
        self.assertIn("too_many_breakpoints", bp["errors"])
        self.assertFalse(ppb.evaluate_warm_prefix_switch(10000, 5)["allow_switch"])
        self.assertTrue(ppb.evaluate_warm_prefix_switch(10000, 15)["allow_switch"])
        self.assertFalse(ppb.evaluate_warm_prefix_switch(10000, 15, summary_output_ratio=0.15)["allow_switch"])

    def test_mark_sweep_m10_and_dtoc_rehydrate(self) -> None:
        long = "\n".join(f"line-{i}-" + "x" * 80 for i in range(40))
        with tempfile.TemporaryDirectory() as t:
            r = tos.mark_and_sweep_turns([{"turn": 1, "output": long, "exit_code": 1}, {"turn": 20, "output": "ok"}], Path(t), current_turn=20)
            self.assertTrue(r["swept"])
            dig = r["turns"][0]["sha256"]
            self.assertIn("line-0-", r["turns"][0]["pointer"])
            self.assertIn("line-39-", r["turns"][0]["pointer"])
            self.assertIn("line-10-", tos.rehydrate_spill(Path(t), dig, start_line=11, max_lines=2))
            r_imm = tos.mark_and_sweep_turns([{"turn": 15, "output": long}], Path(t), current_turn=20)
            self.assertFalse(r_imm["swept"])

    def test_knapsack_reducers_ledger_and_fold(self) -> None:
        src = "def target_fn():\n    x = 1\n    y = 2\n    return x + y\n\ndef other_fn():\n    z = 3\n    w = 4\n    return z + w\n"
        sk = rdp.ast_repo_map_skeletonize(src, budget_tokens=45, task_identifiers=("target_fn",))
        self.assertIn("def target_fn()", sk)
        self.assertIn("<frame x3>", rdp.fold_recursive_stack_trace("File a.py\nFile a.py\nFile a.py"))
        self.assertTrue(ccs.should_trigger_early_compaction(75, 100))
        leg = ccs.RulesReleasesReceiptsLedger()
        leg.add_rule("no force push")
        with self.assertRaises(ccs.CompactionOrderViolationError):
            leg.add_release("ship", released_by_role="subagent")
        leg.add_release("ship", released_by_role="user")
        _, dup1 = leg.record_receipt("edit", {"p": "a.py"})
        _, dup2 = leg.record_receipt("edit", {"p": "a.py"})
        self.assertEqual((dup1, dup2), (False, True))
        self.assertIn("rulesReleasesReceipts", hr.attach_ledger({"task": "t"}, leg.to_dict()))
        st: list[dict] = []
        self.assertFalse(cr.branch_focus(st, "fix", edit_test_oscillating=True)["active"])
        self.assertTrue(cr.branch_focus(st, "fix")["active"])
        self.assertTrue(cr.complete_focus(st, "done")["popped"])
        led = ubl.UsageBudgetLedger(ubl.UsageLimits(total_tokens_limit=10000))
        led.record_usage(ubl.ModelResponseRecord(agent_id="r", input_tokens=100, cached_input_tokens=80, output_tokens=5, verified_file_edits=2))
        self.assertEqual(led.efficiency_metrics()["cache_hit_ratio"], 0.8)

if __name__ == "__main__":
    unittest.main()
