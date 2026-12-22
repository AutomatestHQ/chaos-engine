"""#1203 Wave-6A RSI tests: EvoDAG Pareto, STOP tamper, oscillation, HDA 3-way, ADIAS/BadEvolve, DAG fault."""
from __future__ import annotations
import hashlib, json, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harness"))
from runtime import heuristics as hr, insight_extract as ie, prompt_evolve as pe, self_modify as sm

class Wave6RsiTests(unittest.TestCase):
    def test_evodag_pareto_tombstone_and_gate_tamper(self) -> None:
        with self.assertRaises(sm.GateTamperError):
            sm.verify_eval_manifest_immutable(["scripts/check_budgets.py"])
        with self.assertRaises(sm.GateTamperError):
            sm.verify_eval_manifest_immutable(["a.py"], expected_sha256="1", current_sha256="2")
        front = sm.compute_pareto_front([
            {"id": "a", "holdout_pass_rate": 0.9, "mean_tokens": 100, "l2_delta_bytes": 0},
            {"id": "b", "holdout_pass_rate": 0.8, "mean_tokens": 120, "l2_delta_bytes": 10},
        ])
        self.assertEqual([x["id"] for x in front], ["a"])
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            n = sm.record_evodag_node({"content_sha256": "dead", "holdout_pass_rate": 0.9, "mean_tokens": 100, "l2_delta_bytes": 0}, project=p)
            sm.tombstone_digest(n["content_sha256"], project=p)
            with self.assertRaises(ValueError):
                sm.record_evodag_node({"content_sha256": "dead", "holdout_pass_rate": 0.9}, project=p)
            ev = p / "events.jsonl"
            row = {"prev_sha256": "", "step": 1}
            row["sha256"] = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
            ev.write_text(json.dumps(row) + "\n", encoding="utf-8")
            self.assertTrue(sm.verify_events_jsonl_resume(ev))

    def test_hda_3way_and_autosaddler_matrix(self) -> None:
        base = {"search": {"pass_rate": 0.5, "mean_tokens": 100}, "selection": {"pass_rate": 0.5, "mean_tokens": 100}, "holdout": {"pass_rate": 0.5, "mean_tokens": 100}}
        inflated = {"search": {"pass_rate": 0.8, "mean_tokens": 200}, "selection": {"pass_rate": 0.8, "mean_tokens": 200}, "holdout": {"pass_rate": 0.51, "mean_tokens": 200}}
        self.assertFalse(pe.evaluate_hda_3way(base, inflated)["ok"])
        good = {"search": {"pass_rate": 0.7, "mean_tokens": 95}, "selection": {"pass_rate": 0.7, "mean_tokens": 95}, "holdout": {"pass_rate": 0.65, "mean_tokens": 95}}
        self.assertTrue(pe.evaluate_hda_3way(base, good)["ok"])
        self.assertFalse(pe.autosaddler_diff_matrix({"t0": True, "t1": False}, {"t0": False, "t1": True}, tier0_ids={"t0"})["ok"])

    def test_adias_badevolve_and_fault_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            r1 = ie.update_adias_issue("i1", "sig", session_id="s1", prompt_hash="p1", raw_trace_slice_ptr={"session_id": "s1", "byte_offset": 0, "byte_len": 120}, project=p)
            self.assertFalse(r1["promotion_allowed"])
            r2 = ie.update_adias_issue("i1", "sig", session_id="s2", prompt_hash="p2", project=p)
            self.assertTrue(r2["promotion_allowed"])
            r3 = ie.update_adias_issue("i2", "sig2", taint_level="external_web_tainted", session_id="s1", prompt_hash="p1", project=p)
            self.assertTrue(r3["quarantined"] and not r3["promotion_allowed"])
        self.assertEqual(hr.attribute_execution_fault({"expected_skill_loaded": False}), "router")
        self.assertEqual(hr.attribute_execution_fault({"retrieval_stale": True}), "retriever")
        self.assertEqual(hr.attribute_execution_fault({}), "skill_body")
        self.assertEqual(hr.classify_promotion_target("enforce regex SPDX header"), "deterministic_script")

if __name__ == "__main__":
    unittest.main()
