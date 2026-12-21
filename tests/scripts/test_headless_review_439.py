"""Headless review is a blocking wait. Interactive review stays background."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, references_root, runtime_root  # noqa: E402
ensure_import_path(ROOT)

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

HEADLESS = _load("ce_headless_review_439", runtime_root(ROOT) / "headless_review.py")
PRE_DONE = _load("ce_pre_done_439", runtime_root(ROOT) / "pre_done_review.py")

class HeadlessReviewTest(unittest.TestCase):
    def test_headless_wait_matches_the_tier_budget(self) -> None:
        env = {"CHAOS_ENGINE_HEADLESS": "1"}
        expected = {"small": 300, "normal": 600, "high-risk": 1200}
        for tier, seconds in expected.items():
            with self.subTest(tier=tier):
                step = HEADLESS.review_step(tier, env=env)
                self.assertEqual("blocking", step["mode"])
                self.assertEqual(seconds, step["timeout"])
                self.assertEqual("get_command_or_subagent_output", step["wait"])

    def test_without_headless_the_review_stays_background(self) -> None:
        for tier in ("small", "normal", "high-risk"):
            with self.subTest(tier=tier):
                step = HEADLESS.review_step(tier, env={})
                self.assertEqual("background", step["mode"])
                self.assertIsNone(step["timeout"])

    def test_grok_prompt_flag_is_headless(self) -> None:
        step = HEADLESS.review_step("small", env={}, argv=["grok", "-p", "build me a calculator"])
        self.assertEqual("blocking", step["mode"])
        self.assertEqual(300, step["timeout"])

    def test_running_reviewer_denies_turn_end_and_names_the_wait(self) -> None:
        findings = PRE_DONE.mechanical_problems({"proof_required": False, "harness_reviewer": {"harness_started": True, "status": "running", "tier": "normal", }, })
        self.assertTrue(any("get_command_or_subagent_output" in item for item in findings))
        self.assertTrue(any("600" in item for item in findings))

    def test_over_budget_is_timed_out_and_not_passed(self) -> None:
        stopped = HEADLESS.stop_if_over_budget({"tier": "small", "status": "running", "harness_started": True}, 301, )
        self.assertEqual("timed-out", stopped["verdict"])
        self.assertEqual("stopped", stopped["status"])
        kept = HEADLESS.stop_if_over_budget({"tier": "small", "status": "running", "harness_started": True}, 300, )
        self.assertNotEqual("timed-out", kept.get("verdict"))
        findings = PRE_DONE.mechanical_problems({"proof_required": False, "harness_reviewer": stopped})
        self.assertTrue(any("timed-out" in item and "not passed" in item for item in findings))

    def test_delivery_cycle_names_the_wait_flag_and_the_budget_plus_60_rule(self) -> None:
        text = (references_root(ROOT) / "delivery-cycle.md").read_text(encoding="utf-8")
        self.assertIn("--background-wait-timeout", text)
        self.assertIn("reviewer budget + 60 seconds is less than `--background-wait-timeout`", text)

if __name__ == "__main__":
    unittest.main()
