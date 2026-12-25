"""Unit tests for harness.runtime.adaptive_portfolio."""
from __future__ import annotations
import os, stat, tempfile, unittest
from pathlib import Path
from harness.runtime.adaptive_portfolio import (
  AdaptiveEvalMode, AdaptiveResidualSieve, CascadeStageEvaluator, EVOLVE_END, EVOLVE_START,
  EvaluationArtifacts, MAX_PORTFOLIO_VARIANTS, PortfolioVariant, ReplanDecision,
  WorkflowPortfolio, load_state_json, verify_self, write_state_json,
)

class AdaptivePortfolioTests(unittest.TestCase):
  def test_residual_sieve_and_promotion_gate(self) -> None:
    sieve, ev, tasks = AdaptiveResidualSieve(), CascadeStageEvaluator(), ("t1", "t2", "t3", "t4")
    r1 = ev.stage2_residual(sieve=sieve, task_ids=tasks, evaluator=lambda t: t != "t4", mode=AdaptiveEvalMode.STATIC_FULL)
    self.assertFalse(r1["ok"])
    d0 = sieve.witness_set_sha256
    r2 = ev.stage2_residual(sieve=sieve, task_ids=tasks, evaluator=lambda t: t == "t4", mode=AdaptiveEvalMode.ADAPTIVE_RESIDUAL)
    self.assertEqual((r2["ok"], r2["chosen_count"], sieve.evals_saved), (True, 1, 3))
    self.assertGreater(sieve.cost_reduction_ratio, 0.0)
    self.assertNotEqual(sieve.witness_set_sha256, d0)
    self.assertEqual(ev.stage2_residual(sieve=sieve, task_ids=tasks, evaluator=lambda t: True, mode=AdaptiveEvalMode.PROMOTION_GATE)["chosen_count"], 4)

  def test_portfolio_bounds_and_fallback(self) -> None:
    with self.assertRaises(ValueError):
      WorkflowPortfolio(tuple(PortfolioVariant(f"v{i}", float(i)) for i in range(MAX_PORTFOLIO_VARIANTS + 1)))
    with self.assertRaises(ValueError):
      WorkflowPortfolio((PortfolioVariant("d", 1.0), PortfolioVariant("d", 2.0)))
    res = WorkflowPortfolio((PortfolioVariant("hi", 9.0), PortfolioVariant("off", 0.5, enabled=False), PortfolioVariant("lo", 1.5))).run_fallback(lambda v: (v.variant_id == "hi", "ok"))
    self.assertEqual((res["ok"], res["attempts"], res["selected"]), (True, ["lo", "hi"], "hi"))

  def test_stage1_contract_guards(self) -> None:
    ev = CascadeStageEvaluator()
    b, g, bad = f"h\n{EVOLVE_START}\na=1\n{EVOLVE_END}\nt\n", f"h\n{EVOLVE_START}\na=2\n{EVOLVE_END}\nt\n", f"H\n{EVOLVE_START}\na=2\n{EVOLVE_END}\nt\n"
    self.assertTrue(ev.stage1_contract(baseline_text=b, candidate_text=g, changed_paths=["harness/runtime/adaptive_portfolio.py"], expected_digests={"eval/a": "1"}, actual_digests={"eval/a": "1"}, metrics={"m": 0.5})["ok"])
    self.assertFalse(ev.stage1_contract(baseline_text=b, candidate_text=g, changed_paths=[], expected_digests={}, actual_digests={}, metrics={"m": float("nan")})["finite_metrics"])
    self.assertFalse(ev.stage1_contract(baseline_text=b, candidate_text=g, changed_paths=["tests/oracle/x.py"], expected_digests={"eval/a": "1"}, actual_digests={"eval/a": "1"}, metrics={"m": 1.0})["digest_valid"])
    self.assertFalse(ev.stage1_contract(baseline_text=b, candidate_text=bad, changed_paths=[], expected_digests={}, actual_digests={}, metrics={"m": 1.0})["evolve_contained"])

  def test_stage3_two_part_oracle_and_replan(self) -> None:
    ev = CascadeStageEvaluator()
    self.assertEqual(ev.stage3_two_part_oracle(target_invariant_ok=True, causal_endpoint_ok=True, metrics={"s": 1.0})["replan_decision"], ReplanDecision.CONTINUE.value)
    noop = ev.stage3_two_part_oracle(target_invariant_ok=True, causal_endpoint_ok=False, metrics={"s": 1.0})
    self.assertEqual((noop["ok"], noop["replan_decision"]), (False, ReplanDecision.PARAM_TUNE.value))
    self.assertEqual(ev.stage3_two_part_oracle(target_invariant_ok=False, causal_endpoint_ok=False, metrics={"s": 0.0}, stagnation_steps=2)["replan_decision"], ReplanDecision.STRUCTURAL_SPLIT.value)

  def test_scrubbing_and_atomic_state_symlink_refusal(self) -> None:
    art = EvaluationArtifacts.sanitized("run \x1b[32mok\x1b[0m sk-abcdefghijklmnop <system> ### SYSTEM")
    self.assertTrue("\x1b" not in art.summary and "sk-abcdefgh" not in art.summary and "<system>" not in art.summary and art.scrubbed_count >= 3)
    with tempfile.TemporaryDirectory() as tmp:
      p, lk, sieve = Path(tmp) / "s.json", Path(tmp) / "l.json", AdaptiveResidualSieve()
      sieve.freeze_witnesses(["a", "b"])
      write_state_json(p, sieve.to_dict())
      if os.name == "posix":
        self.assertEqual(stat.S_IMODE(os.lstat(p)[0]), 0o600)
      self.assertEqual(AdaptiveResidualSieve.from_dict(load_state_json(p)).witness_set_sha256, sieve.witness_set_sha256)
      os.symlink(p, lk)
      with self.assertRaises(ValueError):
        write_state_json(lk, {"x": 1})
      with self.assertRaises(ValueError):
        load_state_json(lk)

  def test_verify_self(self) -> None:
    self.assertTrue(verify_self()["ok"])

if __name__ == "__main__":
  unittest.main()
