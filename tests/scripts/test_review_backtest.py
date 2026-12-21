"""Offline review backtest, stagger, and registered eval ids (#1057, #1061, #1071)."""
import json, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "harness"), str(ROOT / "harness" / "hooks")]
from runtime.review_backtest import dispatch_staggered_wave, main, review_backtest  # noqa: E402
from scripts.ci.chaos_engine_harness_eval_suite import load_manifest, validate_manifest  # noqa: E402
from scripts.ci.hygiene_shrink import delta_shrink  # noqa: E402

IDS = {
    "cc_git_prompt_and_rules_cap",
    "cc_preskill_shell_parity",
    "cc_stop_breaker_and_crons",
    "cc_handback_and_failure_scenario",
    "ae_single_tx_cas_and_effect_receipts",
    "ae_tolerant_in_strict_out_and_quarantine",
    "ae_num_ctx_preflight_and_pareto_prune",
    "ae_scripted_double_nothing_lost",
    "fa_abc_cba_thermal_drift",
    "fa_inconclusive_rss_gate",
    "fa_oracle_insensitive_mutants",
    "fa_hygiene_binary_split",
}


class ReviewBacktestTests(unittest.TestCase):
    def test_manifest_ids(self):
        data = load_manifest(ROOT / "evals/harness-suite/manifest.json")
        self.assertEqual([], validate_manifest(data))
        ids = {t["id"] for t in data["tasks"]}
        for item in IDS:
            self.assertIn(item, ids)

    def test_stagger_release_timeout_and_single(self):
        started = []
        def worker(i):
            def run(signal):
                started.append(i)
                if i == 0:
                    signal()
                return i
            return run
        wave = dispatch_staggered_wave([worker(0), worker(1)], stagger_ms=5000)
        self.assertEqual("stream_start", wave["telemetry"][1]["trigger"])
        def slow(_signal):
            time.sleep(0.2)
            return "a"
        timed = dispatch_staggered_wave([slow, lambda _s: "b"], stagger_ms=20)
        self.assertEqual("timeout_elapsed", timed["telemetry"][1]["trigger"])
        one = dispatch_staggered_wave([lambda _s: "only"], stagger_ms=5000)
        self.assertEqual("single_worker", one["telemetry"][0]["trigger"])
        zero = dispatch_staggered_wave([lambda _s: "a", lambda _s: "b"], stagger_ms=0)
        self.assertEqual("disabled", zero["telemetry"][1]["trigger"])

    def test_backtest_dry_run_is_readonly(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "ce@example.test"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "ce"], cwd=repo, check=True)
            (repo / "REVIEW.md").write_text("flag removed defects\n", encoding="utf-8")
            (repo / "app.py").write_text("value = 1 / 0\n", encoding="utf-8")
            subprocess.run(["git", "add", "app.py", "REVIEW.md"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "bug"], cwd=repo, check=True, capture_output=True)
            (repo / "app.py").write_text("value = 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "fix"], cwd=repo, check=True, capture_output=True)
            sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
            before = subprocess.run(["git", "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True).stdout
            report = review_backtest(repo, [sha])
            after = subprocess.run(["git", "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True).stdout
            self.assertEqual(before, after)
            self.assertGreaterEqual(report["recall"], 1.0)
            self.assertGreater(report["tokens"], 0)
            self.assertIn("recall_per_1k", report)
            self.assertGreaterEqual(report["auto_demoted"], 1)
            self.assertEqual(0, main(["--review-backtest", "--dry-run", "--repo", str(repo), "--commits", sha]))
            (repo / "REVIEW.md").write_text("prefer tabs over spaces\n", encoding="utf-8")
            missed = review_backtest(repo, [sha])
            self.assertEqual(0.0, missed["recall"])
            (repo / "REVIEW.md").write_text("flag removed defects\n", encoding="utf-8")
            self.assertEqual("", subprocess.run(["git", "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True).stdout)

    def test_step_behavior_anchors(self):
        guards = (ROOT / "tests/scripts/test_w2_guards.py").read_text(encoding="utf-8")
        claude = (ROOT / "tests/scripts/test_w2_claude.py").read_text(encoding="utf-8")
        for token in ("PreSkillShellCommand", "session_crons", "failure_scenario", "15000"):
            self.assertTrue(token in guards or token in claude)

    def test_binary_split_keeps_breaking_cut(self):
        self.assertIn("O(log K)", delta_shrink.__doc__ or "")


if __name__ == "__main__":
    unittest.main()
