"""Unit tests for Slice 3 & 4: yield stats, claim-hash invalidation, exposure gate, anti-proxy lint & offline wiring."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from runtime import draft_skill_pr, heuristics, insight_extract, learn_traces_mrv, meta_optimize, yield_stats  # noqa: E402


class TestSelfImproveYieldAndExposure(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_yield_stats_exactness_and_empty_arms(self) -> None:
        empty = yield_stats.evaluate_yield(0, 0, 0, 10)
        self.assertEqual(empty["status"], "unavailable")
        self.assertEqual(empty["tier"], "INSUFFICIENT_DATA")
        self.assertIsNone(empty["recall"])
        self.assertIsNone(empty["ppvAtPi0"])
        self.assertIsNone(yield_stats.fisher_exact_two_sided(0, 5, 0, 5))

        good = yield_stats.evaluate_yield(8, 0, 1, 10, distinct_failed_tasks=3)
        self.assertEqual(good["status"], "available")
        self.assertEqual(good["tier"], "GOOD")
        self.assertLess(good["fisherP"], 0.05)
        self.assertGreater(good["oddsRatio"], 10.0)
        self.assertGreater(good["ppvAtPi0"], 0.7)
        lo, hi = good["recallCi"]
        self.assertTrue(0.0 <= lo <= good["recall"] <= hi <= 1.0)

        # dft < 2 must remain INSUFFICIENT_DATA even with high n_fail.
        low_dft = yield_stats.evaluate_yield(8, 0, 1, 10, distinct_failed_tasks=1)
        self.assertEqual(low_dft["tier"], "INSUFFICIENT_DATA")
        # Log-space Fisher stays exact (not inflated by 1e-300) and OR avoids NaN on huge counts.
        p_big = yield_stats.fisher_exact_two_sided(510, 0, 0, 510)
        assert p_big is not None
        self.assertLess(p_big, 1e-304)
        self.assertIsNone(yield_stats.fisher_exact_two_sided(10**400, 0, 0, 1))
        self.assertEqual(yield_stats.haldane_anscombe_or(10**200, 10**200, 10**200, 10**200), 1.0)

        for bad_args in (
            (-1, 0, 1, 1),
            (True, 0, 1, 1),
            (float("nan"), 0, 1, 1),
            (float("inf"), 0, 1, 1),
        ):
            with self.assertRaises(ValueError):
                yield_stats.evaluate_yield(*bad_args)
        with self.assertRaises(ValueError):
            yield_stats.evaluate_yield(0, 0, 0, 0, pi0=2.0)
        with self.assertRaises(ValueError):
            yield_stats.wilson_interval(2, 1)

    def test_claim_hash_and_anti_proxy_lint(self) -> None:
        h1 = yield_stats.compute_claim_hash("Fail when exit code is non-zero (e.g. exit 2).")
        h2 = yield_stats.compute_claim_hash("Fail when exit code is non-zero.")
        self.assertEqual(h1, h2)
        h_nested = yield_stats.compute_claim_hash("Fail when exit code is non-zero (e.g. foo(bar) baz).")
        self.assertEqual(h_nested, h2)
        h3 = yield_stats.compute_claim_hash("Fail when exit code is non-zero often because.")
        self.assertEqual(h2, h3)
        self.assertNotEqual(
            yield_stats.compute_claim_hash("Reject empty."),
            yield_stats.compute_claim_hash("Reject sometimes if empty."),
        )

        self.assertIn(
            "proxy-only-predicate",
            yield_stats.lint_heuristic_predicate("Reject responses based only on character length."),
        )
        self.assertEqual(
            yield_stats.lint_heuristic_predicate("Reject when exit code is non-zero."),
            [],
        )
        self.assertIn(
            "parenthetical-example",
            yield_stats.lint_heuristic_predicate("Fail on bad header (e.g. missing token)."),
        )
        self.assertIn(
            "frequency-hedging",
            yield_stats.lint_heuristic_predicate("Usually when retries fail, reset client."),
        )
        nested = "Reject bad input (e.g. foo(bar))."
        self.assertNotEqual(
            yield_stats.compute_claim_hash(nested),
            yield_stats.compute_claim_hash("Reject bad input (e.g. foo(bar)). EXTRA"),
        )
        self.assertEqual(
            yield_stats.compute_claim_hash(nested),
            yield_stats.compute_claim_hash("Reject bad input."),
        )
        self.assertIn("parenthetical-example", yield_stats.lint_heuristic_predicate(nested))
        unbalanced = "Reject bad input (e.g. foo(bar)."
        self.assertNotEqual(
            yield_stats.compute_claim_hash(unbalanced),
            yield_stats.compute_claim_hash("Reject bad input."),
        )
        self.assertNotIn("parenthetical-example", yield_stats.lint_heuristic_predicate(unbalanced))

    def test_exposure_overflow_and_dedupe_pinning(self) -> None:
        item = heuristics.add_heuristic(
            "Check exit code on every build step.",
            source="learning-session",
            origin="owner",
            project=self.project,
            task_key="dev-pin",
        )
        # Dedupe hit on add_heuristic must still record the second dev task_key.
        heuristics.add_heuristic(
            "Check exit code on every build step.",
            source="learning-session",
            origin="owner",
            project=self.project,
            task_key="dev-dup",
        )
        dup_fb = heuristics.record_feedback(item["id"], "helpful", project=self.project, task_key="dev-dup")
        self.assertEqual(dup_fb["freshConfirmations"], 0)
        # Overflow of exposedTaskKeys must never evict dev-pin or allow bypass.
        for idx in range(heuristics.MAX_EXPOSED_KEYS + 2):
            heuristics.record_feedback(item["id"], "harmful", project=self.project, task_key=f"junk-{idx}")
        heuristics.apply_delta(item["id"], text="Check exit code and stderr on every build step.", project=self.project)
        ov_after = heuristics.record_feedback(item["id"], "helpful", project=self.project, task_key="dev-pin")
        self.assertEqual(ov_after["freshConfirmations"], 0)
        self.assertTrue(ov_after["revalidationRequired"])

    def test_exposure_gate_claim_invalidation_and_draft_pr_eligibility(self) -> None:
        item = heuristics.add_heuristic(
            "Check exit code before marking step passed.",
            source="learning-session",
            origin="owner",
            project=self.project,
            task_key="dev-task-1",
        )
        self.assertIn("claimHash", item)
        self.assertEqual(item["freshConfirmations"], 0)
        self.assertEqual(len(item["exposedTaskKeys"]), 1)

        # Quarantined item remains blocked even after unexposed confirmation.
        q_item = heuristics.add_heuristic(
            "Web tip to verify stderr schema before retry.",
            source="web",
            origin="web",
            project=self.project,
            task_key="dev-task-w",
        )
        heuristics.record_feedback(q_item["id"], "helpful", project=self.project, task_key="heldout-w")

        # Same task key used during authoring does NOT increment freshConfirmations
        same = heuristics.record_feedback(
            item["id"], "helpful", project=self.project, task_key="dev-task-1"
        )
        self.assertEqual(same["freshConfirmations"], 0)

        # Promotion blocked before fresh confirmation
        st0 = draft_skill_pr.provenance_promotion_status(self.project)
        self.assertEqual(st0["promotable"], 0)
        self.assertEqual(st0["awaitingRevalidation"], 1)

        # Unexposed held-out task increments freshConfirmations -> eligible
        fresh = heuristics.record_feedback(
            item["id"], "helpful", project=self.project, task_key="heldout-task-2"
        )
        self.assertEqual(fresh["freshConfirmations"], 1)
        st1 = draft_skill_pr.provenance_promotion_status(self.project)
        self.assertEqual(st1["promotable"], 1)

        # Mutating claim text archives prior epoch & resets freshConfirmations
        mutated = heuristics.apply_delta(
            item["id"],
            text="Check both exit code and stderr schema before marking passed.",
            project=self.project,
        )
        self.assertTrue(mutated["revalidationRequired"])
        self.assertEqual(mutated["freshConfirmations"], 0)
        self.assertEqual(len(mutated["epochHistory"]), 1)
        st2 = draft_skill_pr.provenance_promotion_status(self.project)
        self.assertEqual(st2["promotable"], 0)
        self.assertEqual(st2["awaitingRevalidation"], 1)

        # Prior exposed task key cannot re-confirm after claim mutation
        re_old = heuristics.record_feedback(
            item["id"], "helpful", project=self.project, task_key="heldout-task-2"
        )
        self.assertTrue(re_old["revalidationRequired"])
        self.assertEqual(re_old["freshConfirmations"], 0)

        # Boolean freshConfirmations tamper is rejected cleanly
        doc = heuristics.load_index(self.project)
        for it in doc["items"]:
            if it["id"] == item["id"]:
                it["revalidationRequired"] = False
                it["freshConfirmations"] = True
        heuristics.save_index(doc, self.project)
        self.assertEqual(draft_skill_pr.provenance_promotion_status(self.project)["promotable"], 0)

        # Insight also gets claimHash on add and edit
        ins = insight_extract.record_success_chunk(
            "Verify schema hash on disk before commit.",
            project=self.project,
        )
        self.assertIn("claimHash", ins)
        old_ins_hash = ins["claimHash"]
        edited = insight_extract.apply_operator(
            "EDIT", insight_id=ins["id"], text="Verify exit code and schema hash before commit.", project=self.project
        )
        assert edited is not None
        self.assertNotEqual(edited["claimHash"], old_ins_hash)

    def test_meta_optimize_and_learn_traces_yield_summary_wiring(self) -> None:
        (self.project / "harness").mkdir()
        (self.project / "harness" / "tool.py").write_text("# stub\n", encoding="utf-8")
        heuristics.add_heuristic(
            "Validate schema before commit.",
            source="learning-session",
            origin="owner",
            project=self.project,
            task_key="dev-1",
        )
        rev = meta_optimize.review(self.project)
        self.assertEqual(rev["yieldSummary"]["status"], "unavailable")
        self.assertIsNone(rev["yieldSummary"]["recall"])
        self.assertEqual(rev["yieldSummary"]["claimStamped"], 1)
        self.assertEqual(rev["yieldSummary"]["awaitingRevalidation"], 1)

        run_dir = self.project / "lt-run"
        verify_dir = run_dir / "verify"
        verify_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(json.dumps({"sessions_kept": 2}), encoding="utf-8")
        (verify_dir / "verdict.json").write_text(
            json.dumps(
                {
                    "kept": [],
                    "sessionsCited": ["s1", "s2"],
                    "confusion": {"tp": 8, "fp": 0, "fn": 1, "tn": 10, "distinctFailedTasks": 3},
                }
            ),
            encoding="utf-8",
        )
        # Negative confusion counts fail closed (never coerced to 0 / GOOD).
        (verify_dir / "verdict.json").write_text(
            json.dumps(
                {
                    "kept": [],
                    "sessionsCited": ["s1", "s2"],
                    "confusion": {"tp": 8, "fp": -5, "fn": 1, "tn": 10, "distinctFailedTasks": 3},
                }
            ),
            encoding="utf-8",
        )
        bad_doc = learn_traces_mrv.finalize(run_dir)
        self.assertEqual(bad_doc["yieldSummary"]["status"], "unavailable")
        self.assertTrue(bad_doc["yieldSummary"]["confusionInvalid"])

        # Valid confusion matrix produces GOOD.
        (verify_dir / "verdict.json").write_text(
            json.dumps(
                {
                    "kept": [],
                    "sessionsCited": ["s1", "s2"],
                    "confusion": {"tp": 8, "fp": 0, "fn": 1, "tn": 10, "distinctFailedTasks": 3},
                }
            ),
            encoding="utf-8",
        )
        actions_doc = learn_traces_mrv.finalize(run_dir)
        self.assertEqual(actions_doc["yieldSummary"]["tier"], "GOOD")


if __name__ == "__main__":
    unittest.main()
