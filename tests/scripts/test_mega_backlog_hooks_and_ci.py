"""Regression tests for mega backlog delivery (#859, #863, #864, #865, #867, #868)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


DG = _load("ce_dg_mega_test", HARNESS / "hooks" / "delegation_gate.py")
from hooks import guard as GUARD
CG = _load("ce_cg_mega_test", HARNESS / "hooks" / "continuation_gate.py")
LEDGER = _load("ce_ledger_mega_test", HARNESS / "runtime" / "task_ledger.py")
THIN = _load("ce_thin_mega_test", ROOT / "scripts" / "ci" / "check_thin_router.py")
HYG = _load("ce_hyg_mega_test", ROOT / "scripts" / "ci" / "check_repo_hygiene.py")
EVAL_SUITE = _load("ce_eval_suite_mega_test", ROOT / "scripts" / "ci" / "chaos_engine_harness_eval_suite.py")


class MegaBacklogHooksAndCITests(unittest.TestCase):
    def _git_repo(self, path: Path, branch: str = "ChaosEngine/demo-branch") -> Path:
        path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True)
        subprocess.run(["git", "-C", str(path), "config", "user.email", "t@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], check=True)
        (path / "README.md").write_text("# demo\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(path), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(path), "commit", "-qm", "init"], check=True)
        return path

    def test_859_research_exemption_noun_phrases_and_tool_delegation_cli(self) -> None:
        research_payload = {
            "TypeName": "research",
            "Role": "Backlog Researcher",
            "Prompt": f"Inspect reproduction/fix details and `update-check` behavior across runtime modules.\n\n{DG.ESSENTIAL_SUBAGENT_PILLARS}",
        }
        self.assertIsNone(DG.classify("invoke_subagent", research_payload, ()))
        self.assertIsNone(DG.writer_block("invoke_subagent", research_payload, (), ROOT, now=1_000.0))

        adv_research = {
            "TypeName": "research",
            "Role": "Adversarial PR Reviewer",
            "Prompt": "Conduct adversarial review and inspect reproduction/fix details for update-check.",
        }
        self.assertEqual("review", DG.classify("invoke_subagent", adv_research, ()))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            brief = root / ".chaos-engine-state" / "brief.md"
            brief.parent.mkdir(parents=True)
            brief.write_text("# Goal\nDemo\n## File scope\na.py\n## Preserve\nok\n## Acceptance\npass\n## Test command\npytest\n## Stop\ndone\n", encoding="utf-8")
            denied = DG.writer_block("spawn_subagent", {"subagent_type": "implementer", "prompt": "Implement the product file a.py."}, (), root, now=1_000.0) or ""
            self.assertIn("python3 .chaos-engine/tool.py delegation record", denied)
            self.assertNotIn(".chaos-engine/hooks/delegation_gate.py", denied)

            proc = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "delegation", "record", "--root", str(root), "--rung", "direct", "--free", "not-applicable", "--effort", "low", "--brief", str(brief), "--why", "test"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertTrue((root / ".chaos-engine-state" / "delegation-receipt.json").is_file())

    def test_863_pr_body_block_follows_cd_into_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wt = self._git_repo(Path(td) / "wt", branch="ChaosEngine/feature-worktree")
            main_repo = self._git_repo(Path(td) / "main-repo", branch="main")
            valid_body = (
                "<!-- chaos-engine:agentic -->\n\n"
                "## Plan\n- Step 1\n\n"
                "## Scope\n- `harness/`\n\n"
                "retrieve: graphify used\n\n"
                "## Riskiest assumption\nChecked by `tests/scripts/test_mega_backlog_hooks_and_ci.py`.\n"
            )
            cmd = f"cd {wt} && gh pr create --title 'feat: demo' --body '{valid_body}'"
            (wt / "pr-body-good.md").write_text(valid_body, encoding="utf-8")
            (wt / "pr-body-bad.md").write_text("No sections here.\n", encoding="utf-8")
            prev = Path.cwd()
            os.chdir(main_repo)
            try:
                self.assertEqual("", GUARD._pr_body_block((cmd,)))
                self.assertEqual("", GUARD._pr_body_block((f"cd {wt} && gh pr create --title 'feat: demo' --body-file pr-body-good.md",)))
                self.assertNotEqual("", GUARD._pr_body_block((f"cd {wt} && gh pr create --title 'feat: demo' --body-file pr-body-bad.md",)))
            finally:
                os.chdir(prev)

    def test_864_stale_head_stop_bypass_and_checkpoint_dismiss(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = self._git_repo(root / "repo", branch="main")
            old_head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            (repo / "next.txt").write_text("x\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "next.txt"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "second"], check=True)
            tasks_dir = root / "tasks"
            upaths = _load("ce_up_mega_test", HARNESS / "runtime" / "user_paths.py")
            env = {k: v for k, v in os.environ.items() if k not in (*upaths.SESSION_ID_ENV_KEYS, "CHAOS_ENGINE_RESOLVED_IDENTITY")}
            env["CHAOS_ENGINE_TASKS_DIR"] = str(tasks_dir)
            with mock.patch.dict(os.environ, env, clear=True):
                LEDGER.record("stale-task", "pr", workdir=str(repo), head=old_head)
                LEDGER.record_item("stale-task", "I1", status="todo", files=["a.py"], goal="g", check="pytest", workdir=str(repo))
                self.assertEqual("stale_ledger", CG.evaluate_task_stop(LEDGER, repo, session_id="", task_name="stale-task", require_session_match=True, record_progress=False)["reason"])
                self.assertTrue(LEDGER.has_items_for_workdir(repo))

                rc = subprocess.run([sys.executable, str(HARNESS / "tool.py"), "checkpoint", "stale-task", "--dismiss"], env=env, capture_output=True, text=True, check=False)
                self.assertEqual(0, rc.returncode, rc.stderr)
                self.assertEqual([], LEDGER.unfinished(repo))
                self.assertFalse(LEDGER.has_items_for_workdir(repo))
                self.assertEqual("", LEDGER.stop_cause(LEDGER.entries("stale-task")))

    def test_865_867_868_shift_left_checks(self) -> None:
        self.assertEqual([], THIN.check_skill_router_pins(ROOT))
        self.assertEqual([], HYG.direct_session_env_reads(ROOT))
        self.assertEqual([], HYG.install_ps1_bom_failures(ROOT))
        with tempfile.TemporaryDirectory() as td:
            fx = Path(td)
            (fx / "harness" / "skills" / "chaos-engine").mkdir(parents=True)
            (fx / "harness" / "skills" / "chaos-engine" / "SKILL.md").write_text("# empty\n", encoding="utf-8")
            self.assertGreater(len(THIN.check_skill_router_pins(fx)), 0)

            (fx / "harness" / "runtime").mkdir(parents=True)
            (fx / "harness" / "runtime" / "bad_cli.py").write_text('import os\nx = os.environ.get("CHAOS_ENGINE_SESSION_ID", "")\n', encoding="utf-8")
            self.assertEqual(1, len(HYG.direct_session_env_reads(fx)))

            (fx / "install.ps1").write_bytes(b"\xef\xbb\xbfWrite-Host 'hi'\n")
            self.assertEqual(1, len(HYG.install_ps1_bom_failures(fx)))

    def test_eval_suite_json_prints_failure_tails_to_stderr(self) -> None:
        manifest = {
            "schema_version": 1,
            "package": "chaos-engine",
            "thresholds": {
                "pass_at_k": 1.0,
                "default_k": 1,
                "min_tasks": 1,
                "min_capability": 1,
                "min_regression": 0,
            },
            "tasks": [
                {
                    "id": "cap-fake",
                    "set": "capability",
                    "area": "hooks",
                    "k": 1,
                    "runner": "unittest",
                    "module": "tests.scripts.fake_module",
                }
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            manifest_path = Path(td) / "manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with (
                mock.patch.object(EVAL_SUITE, "_run_unittest", return_value=(False, "AssertionError: boom")),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                rc = EVAL_SUITE.main(["--manifest", str(manifest_path), "--json", "--jobs", "1"])
        self.assertEqual(1, rc)
        parsed = json.loads(stdout.getvalue())
        self.assertFalse(parsed["passed"])
        self.assertNotIn("tail", parsed["results"][0]["attempts"][0])
        self.assertIn("[FAIL] cap-fake attempt 1:", stderr.getvalue())
        self.assertIn("AssertionError: boom", stderr.getvalue())

    def test_update_check_skips_unpinned_fetch_under_unittest_or_skip_env(self) -> None:
        lifecycle = _load("ce_lc_mega_test", HARNESS / "hooks" / "lifecycle.py")
        clean = {
            k: v
            for k, v in os.environ.items()
            if k not in ("PYTEST_CURRENT_TEST", "CHAOS_ENGINE_RELEASE_VERSION", "CHAOS_ENGINE_RELEASE_FEED", "CHAOS_ENGINE_SKIP_UPDATE_CHECK")
        }
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, clean, clear=True):
            proj = Path(td)
            self.assertEqual("", lifecycle._note_session_start_update(session_id="s-unittest", hook_event="SessionStart", project=proj))
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_SKIP_UPDATE_CHECK": "1"}, clear=False):
                self.assertEqual("", lifecycle._note_session_start_update(session_id="s-skip", hook_event="SessionStart", project=proj))
                with mock.patch.dict(os.environ, {"CHAOS_ENGINE_RELEASE_VERSION": "9.9.9"}, clear=False):
                    self.assertIn("9.9.9", lifecycle._note_session_start_update(session_id="s-pinned", hook_event="SessionStart", project=proj))


if __name__ == "__main__":
    unittest.main()
