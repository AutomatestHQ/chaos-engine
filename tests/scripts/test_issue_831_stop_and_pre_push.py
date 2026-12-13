"""#831: Antigravity PLANNER_RESPONSE Stop close, non-filing finalizer, adopter pre-push."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, runtime_root  # noqa: E402


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


CLOSE = (
    "What happened: shipped PR.\n"
    "Why it happened: AfterAgent omitted text.\n"
    "Continue doing: use transcript_full.\n"
    "Stop doing: Stop loop.\n"
    "Start doing: safe CLI close.\n"
    "Next action: merge.\n\n"
    "## Enhancements\n"
    "- shipped: https://github.com/ShaftHQ/SHAFT_ENGINE/pull/8364\n"
    "- awaiting approval: Stop hook fix.\n"
    "  | Field | Value |\n"
    "  | --- | --- |\n"
    "  | Date | 2026-12-13 |\n"
    "  | Tip SHA | cdb0975f |\n"
    "  | PR/issue URLs | https://github.com/ShaftHQ/SHAFT_ENGINE/pull/8364 |\n"
    "  | CI run/job URLs | https://github.com/ShaftHQ/SHAFT_ENGINE/actions/runs/1 |\n"
    "  | Representative log excerpt | Terminal reflection required. |\n"
    "  | Checkpoint | s831 |\n"
)


class Issue831Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.kernel = _load(hooks_root(ROOT) / "kernel.py", "ce_kernel_831")
        cls.guard = _load(hooks_root(ROOT) / "guard.py", "ce_guard_831")
        cls.refl = _load(hooks_root(ROOT) / "reflection.py", "ce_refl_831")
        cls.user_layer = _load(runtime_root(ROOT) / "user_layer.py", "ce_ul_831")
        cls.learn = _load(runtime_root(ROOT) / "learning_session.py", "ce_ls_831")
        cls.git_hooks = _load(runtime_root(ROOT) / "git_hooks.py", "ce_gh_831")
        cls.tool_mod = _load(ROOT / "harness" / "tool.py", "ce_tool_831")

    def test_transcript_planner_response_prefers_full_and_skips_generic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            short = d / "TRANSCRIPT.JSONL"
            full = d / "transcript_full.jsonl"
            short.write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "source": "MODEL", "content": "truncated"}) + "\n",
                encoding="utf-8",
            )
            full.write_text(
                "\n".join([
                    json.dumps({"type": "PLANNER_RESPONSE", "source": "MODEL", "content": CLOSE}),
                    json.dumps({"type": "GENERIC", "source": "MODEL", "exit_code": 0, "content": "ignored"}),
                ]) + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "gemini"}, clear=False):
                norm = self.kernel.normalize_hook_input({
                    "hookEventName": "AfterAgent",
                    "session_id": "s1",
                    "transcriptPath": str(short),
                    "cwd": str(ROOT),
                })
            self.assertEqual("Stop", norm["hook_event_name"])
            self.assertEqual(CLOSE.strip(), norm["last_assistant_message"])
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "antigravity"}, clear=False):
                norm2 = self.kernel.normalize_hook_input({
                    "hookEventName": "AfterAgent",
                    "session_id": "s2",
                    "lastAssistantMessage": "inline note",
                    "transcriptPath": str(short),
                    "cwd": str(ROOT),
                })
            self.assertEqual("Stop", norm2["hook_event_name"])
            self.assertNotIn("last_assistant_message", norm2)

    def test_gemini_user_layer_binds_after_agent_to_stop(self) -> None:
        doc = json.loads(self.user_layer._hook_document(Path("/tmp/launch.py"), "gemini"))
        cmds = json.dumps(doc["hooks"]["AfterAgent"])
        self.assertIn("gemini Stop --layer user", cmds)
        self.assertNotIn("gemini SubagentStop --layer user", cmds)

    def test_agy_over_1h_compliant_close_allows_without_stop_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp) / "transcript.jsonl"
            tp.write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "source": "MODEL", "content": CLOSE}) + "\n",
                encoding="utf-8",
            )
            env = {**os.environ, "TMPDIR": tmp, "TEMP": tmp}
            sid = "agy-1h-831"
            old_iso = (datetime.now(UTC) - timedelta(seconds=4000)).isoformat()
            with mock.patch.dict(os.environ, env, clear=False):
                lp = self.refl.ledger_path(sid)
                lp.parent.mkdir(parents=True, exist_ok=True)
                lp.write_text(
                    "\n".join([
                        json.dumps({"schemaVersion": 1, "kind": "session-start", "sessionId": sid, "observedAt": old_iso, "estimated": False}),
                        json.dumps({"schemaVersion": 1, "kind": "task-activity", "sessionId": sid, "observedAt": old_iso, "activity": "delivery-complete"}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                self.assertGreater(self.refl.session_elapsed_seconds(sid) or 0.0, 3600.0)

            def run_g(payload: dict, host: str):
                return subprocess.run(
                    [sys.executable, str(hooks_root(ROOT) / "guard.py")],
                    input=json.dumps(payload),
                    text=True,
                    capture_output=True,
                    env={**env, "CHAOS_ENGINE_HOST": host},
                    cwd=str(ROOT),
                    check=False,
                )

            r1 = run_g({"hookEventName": "AfterAgent", "session_id": sid, "transcriptPath": str(tp), "stopHookActive": False, "cwd": str(ROOT)}, "gemini")
            r2 = run_g({"hookEventName": "AfterAgent", "session_id": sid, "transcriptPath": str(tp), "stopHookActive": True, "cwd": str(ROOT)}, "gemini")
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            self.assertEqual(0, r2.returncode, r2.stdout + r2.stderr)
            self.assertNotIn("Terminal reflection required", r1.stdout)
            self.assertNotIn("Terminal reflection required", r2.stdout)

            bad_tp = Path(tmp) / "bad.jsonl"
            bad_tp.write_text(json.dumps({"type": "PLANNER_RESPONSE", "source": "MODEL", "content": "Done."}) + "\n", encoding="utf-8")
            run_g({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "gh pr merge 9 --merge"}, "session_id": "bad831", "cwd": str(ROOT)}, "gemini")
            bad = run_g({"hookEventName": "AfterAgent", "session_id": "bad831", "transcriptPath": str(bad_tp), "stopHookActive": False, "cwd": str(ROOT)}, "gemini")
            self.assertEqual(2, bad.returncode)
            self.assertIn("Learning Session:", bad.stdout)

            run_g({"hook_event_name": "PostToolUse", "tool_name": "PowerShell", "tool_input": {"command": "gh pr merge 8366 --merge"}, "session_id": "bad831-agy", "cwd": str(ROOT)}, "antigravity")
            bad_agy = run_g({"hookEventName": "AfterAgent", "session_id": "bad831-agy", "transcriptPath": str(bad_tp), "stopHookActive": False, "cwd": str(ROOT)}, "antigravity")
            self.assertEqual(0, bad_agy.returncode)
            self.assertEqual("continue", json.loads(bad_agy.stdout).get("decision"))
            ok_agy = run_g({"hookEventName": "AfterAgent", "session_id": "bad831-agy", "transcriptPath": str(tp), "stopHookActive": True, "cwd": str(ROOT)}, "antigravity")
            self.assertEqual({}, json.loads(ok_agy.stdout or "{}"))

    def test_cli_finalizer_never_auto_runs_gh_issue_create_without_consent(self) -> None:
        note = (
            "what happened: bug\n"
            "enhancement: fix transcript parser\n"
            "proof: https://github.com/ShaftHQ/SHAFT_ENGINE/pull/1\n"
            "surface: hook\n"
            "## Enhancements\nnothing actionable\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p, prev = Path(tmp), Path.cwd()
            calls: list[list[str]] = []

            def fake_gh(argv, **_kwargs):
                calls.append(list(argv))
                return mock.MagicMock(returncode=0, stdout="", stderr="")

            try:
                os.chdir(tmp)
                with mock.patch.dict(os.environ, {"CHAOS_ENGINE_LEARNING_CONSENT": str(p / "c.json"), "HOME": tmp}, clear=False), mock.patch.object(self.learn, "_default_gh", side_effect=fake_gh):
                    self.assertEqual(0, self.learn.main(["finalize", "--session-id", "c1", "--note", note, "--silent"]))
                    self.assertEqual([], calls)
                    (p / "c.json").write_text(json.dumps({"decision": "allow"}), encoding="utf-8")
                    self.assertEqual(0, self.learn.main(["finalize", "--session-id", "c2", "--note", note, "--apply-upstream", "--no-create", "--silent"]))
                    self.assertEqual([], calls)
            finally:
                os.chdir(prev)
        self.assertEqual("learning_session.py", self.tool_mod.SCRIPT_TOOLS["learning-session"])
        self.assertIn("learning-session", self.tool_mod.tool_help_text())

    def test_adopter_pre_push_coverage_and_closing_keywords(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            subprocess.run(["git", "init", "-b", "main", str(p)], check=True, capture_output=True)
            self.assertFalse(self.git_hooks.evaluate_adopter_pre_push(p)["configured"])
            cov_xml = "\n".join([
                "<coverage>",
                "<lines>",
                '<line number="1" hits="2" condition-coverage="100% (2/2)"/>',
                '<line number="2" hits="1" condition-coverage="50% (1/2)"/>',
                '<line number="3" hits="0" condition-coverage="0% (0/2)"/>',
                "</lines>",
                "</coverage>",
            ])
            (p / "cov.xml").write_text(cov_xml, encoding="utf-8")
            xpct, xcnt = self.git_hooks.branch_aware_patch_coverage(p / "cov.xml")
            self.assertEqual(33.33, xpct)
            self.assertEqual({"hits": 1, "partials": 1, "misses": 1}, xcnt)

            (p / "cov.json").write_text(json.dumps({"hits": 8, "partials": 1, "misses": 1}), encoding="utf-8")
            pct, cnt = self.git_hooks.branch_aware_patch_coverage(p / "cov.json")
            self.assertEqual(80.0, pct)
            self.assertEqual({"hits": 8, "partials": 1, "misses": 1}, cnt)
            (p / "pr.md").write_text("## Summary\nCloses #10\n", encoding="utf-8")
            (p / "cat.txt").write_text("TODO_FORBIDDEN\n", encoding="utf-8")
            (p / ".chaos-engine").mkdir()
            (p / ".chaos-engine" / "pre-push.json").write_text(json.dumps({
                "coverage": {"enabled": True, "report": "cov.json", "strict": True, "base_percent": 95.0},
                "closing_keywords": {"enabled": True, "pr_body_file": "pr.md", "forbidden_issues": [10], "required_sections": ["## Summary", "## Scope"]},
                "quality_preflight": {"enabled": True, "token_checks": [{"path": "cat.txt", "forbidden_tokens": ["TODO_FORBIDDEN"], "required_tokens": ["CATALOG_OK"]}]},
            }), encoding="utf-8")
            bad = self.git_hooks.evaluate_adopter_pre_push(p)
            self.assertFalse(bad["ok"])
            self.assertTrue(any("patch-coverage:" in r for r in bad["reasons"]))
            self.assertTrue(any("coverage-ratchet:" in r for r in bad["reasons"]))
            self.assertIn("forbidden-closing-keyword:#10", bad["reasons"])
            self.assertIn("missing-pr-section:## Scope", bad["reasons"])
            self.assertIn("forbidden-token:cat.txt:TODO_FORBIDDEN", bad["reasons"])
            self.assertIn("missing-token:cat.txt:CATALOG_OK", bad["reasons"])
            self.assertEqual(1, self.git_hooks.main(["--adopter-pre-push", str(p)]))
            self.assertIn("adopter-pre-push=configured", self.git_hooks.doctor_line(p))
            self.assertIn("adopter pre-push contract failed", self.guard._overlay_push_block(("git push origin feat",), p))

            self.assertIn("missing-closing-keyword", self.git_hooks.validate_pr_closing_keywords("no issue ref"))
            (p / "cov.json").write_text(json.dumps({"hits": 19, "partials": 1, "misses": 0}), encoding="utf-8")
            (p / "pr.md").write_text("## Summary\n## Scope\nCloses: owner/repo#831\n", encoding="utf-8")
            (p / "cat.txt").write_text("CATALOG_OK\n", encoding="utf-8")
            self.assertEqual(0, self.git_hooks.main(["--adopter-pre-push", str(p)]))
            self.assertEqual("", self.guard._overlay_push_block(("git push origin feat",), p))

    def test_adopter_pre_push_fails_closed_on_malformed_list_and_dict_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / ".chaos-engine").mkdir()
            (p / "pr.md").write_text("Closes #1\n", encoding="utf-8")
            (p / "cat.txt").write_text("OK\n", encoding="utf-8")

            bad_cases = [
                ("invalid-pre-push-config:token_checks", {"quality_preflight": {"enabled": True, "token_checks": 123}}),
                ("invalid-pre-push-config:token_checks", {"quality_preflight": {"enabled": True, "token_checks": "cat.txt"}}),
                ("invalid-pre-push-config:token_checks-entry", {"quality_preflight": {"enabled": True, "token_checks": ["not-a-dict"]}}),
                (
                    "invalid-pre-push-config:forbidden_tokens",
                    {"quality_preflight": {"enabled": True, "token_checks": [{"path": "cat.txt", "forbidden_tokens": 99}]}},
                ),
                (
                    "invalid-pre-push-config:required_tokens",
                    {"quality_preflight": {"enabled": True, "token_checks": [{"path": "cat.txt", "required_tokens": "OK"}]}},
                ),
                (
                    "invalid-pre-push-config:forbidden_issues",
                    {"closing_keywords": {"enabled": True, "pr_body_file": "pr.md", "forbidden_issues": 10}},
                ),
                (
                    "invalid-pre-push-config:required_sections",
                    {"closing_keywords": {"enabled": True, "pr_body_file": "pr.md", "required_sections": "## Summary"}},
                ),
            ]
            for expected_reason, payload in bad_cases:
                with self.subTest(expected_reason=expected_reason, payload=payload):
                    (p / ".chaos-engine" / "pre-push.json").write_text(json.dumps(payload), encoding="utf-8")
                    res = self.git_hooks.evaluate_adopter_pre_push(p)
                    self.assertFalse(res["ok"])
                    self.assertIn(expected_reason, res["reasons"])
                    self.assertEqual(1, self.git_hooks.main(["--adopter-pre-push", str(p)]))


if __name__ == "__main__":
    unittest.main()
