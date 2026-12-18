"""Session scratch folder and the one-hour session-end retrospective."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402
HOOK = hooks_root(ROOT) / "guard.py"


def load_scratch():
    spec = importlib.util.spec_from_file_location("session_scratch_under_test", hooks_root(ROOT) / "session_scratch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def isolated_env(temporary: str) -> dict[str, str]:
    protected = [item for item in os.environ.get("CHAOS_ENGINE_PROTECTED_CHECKOUTS", "").split(os.pathsep) if item]
    protected.append(str(ROOT))
    return {**os.environ, "TMPDIR": temporary, "TEMP": temporary, "TMP": temporary, "CHAOS_ENGINE_PROTECTED_CHECKOUTS": os.pathsep.join(protected), "CHAOS_ENGINE_STORE_REFRESH": "0", }


class SessionScratchTest(unittest.TestCase):
    def test_root_and_subagent_share_one_folder(self):
        scratch = load_scratch()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            self.assertTrue(scratch.ensure(project, "same-session"))
            self.assertFalse(scratch.ensure(project, "same-session"))
            scratch.append_note(project, "same-session", agent="root", kind="thinking", text="choose the small fix")
            scratch.open_agent(project, "same-session", "reviewer")
            scratch.append_note(project, "same-session", agent="reviewer", kind="enhancement", text="file the hook gap", )
            notes = scratch.load_notes(project, "same-session")
            self.assertEqual(["thinking", "enhancement"], [note["kind"] for note in notes], )
            self.assertEqual(["reviewer"], scratch.open_agents(project, "same-session"))
            rule = (project / ".grok/rules/session-scratch.md").read_text(encoding="utf-8")
            self.assertIn(scratch.relative_folder("same-session"), rule)
            self.assertNotIn(str(project), rule)

    def test_notes_drop_secrets_and_home_paths(self):
        scratch = load_scratch()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scratch.append_note(project, "redact", agent="root", kind="thinking", text="token=abc123 see /home/someone/secret", )
            text = scratch.load_notes(project, "redact")[0]["text"]
            self.assertNotIn("abc123", text)
            self.assertNotIn("/home/someone", text)
            self.assertIn("[redacted]", text)
            self.assertIn("[path]", text)

    def test_retrospective_runs_once_after_one_hour_and_stages_without_unconfirmed_gh(self):
        scratch = load_scratch()
        calls: list[list[str]] = []

        def run(args: list[str]) -> tuple[int, str]:
            calls.append(args)
            return 0, "https://github.com/ShaftHQ/chaos-engine/issues/74\n"

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scratch.append_note(project, "long", agent="root", kind="enhancement", text="wait until session end")
            scratch.append_note(project, "long", agent="root", kind="enhancement", text="wait until session end")
            early = scratch.retrospective(project, "long", 60, run=run)
            self.assertIn(scratch.PREVENTION_QUESTION, early or "")
            self.assertIn("## Prevention", early or "")
            self.assertTrue((scratch.folder(project, "long") / "report.md").is_file())
            self.assertEqual([], calls)
            report = scratch.retrospective(project, "long", 3601, run=run)
            self.assertIn("wait until session end", report)
            self.assertIn("awaiting confirmation:", report)
            self.assertIn(scratch.PREVENTION_QUESTION, report)
            self.assertIn("## Prevention", report)
            self.assertNotIn("https://github.com/ShaftHQ/chaos-engine/issues/74", report)
            self.assertTrue((project / ".chaos-engine-state" / "retro" / "pending-triage.json").is_file())
            self.assertIsNone(scratch.retrospective(project, "long", 99999, run=run))
        creates = [args for args in calls if "create" in args]
        self.assertEqual(0, len(creates))

    def test_confirmed_file_enhancements_retries_and_seals_distinct_prefixes(self):
        scratch = load_scratch()
        text = "retry the unfiled enhancement"
        url = "https://github.com/ShaftHQ/chaos-engine/issues/82"
        creates: list[list[str]] = []
        create_result = {"code": 124, "stdout": ""}

        def run(args: list[str]) -> tuple[int, str]:
            if len(args) >= 3 and args[1] == "issue" and args[2] == "create":
                creates.append(args)
                return create_result["code"], create_result["stdout"]
            if len(args) >= 3 and args[1] == "issue" and args[2] == "list":
                return 0, "[]"
            return 0, ""

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scratch.append_note(project, "retry", agent="root", kind="enhancement", text=text)
            notes = scratch.load_notes(project, "retry")
            # Unconfirmed file_enhancements refuses gh issue create
            f0, s0, _ = scratch.file_enhancements(project, "retry", notes, run, confirmed=False)
            self.assertEqual([], f0)
            self.assertEqual([text], s0)
            self.assertEqual(0, len(creates))
            # Confirmed retry handles failure then succeeds once
            f1, s1, _ = scratch.file_enhancements(project, "retry", notes, run, confirmed=True)
            self.assertEqual([], f1)
            self.assertEqual([text], s1)
            create_result["code"] = 0
            create_result["stdout"] = url + "\n"
            f2, s2, _ = scratch.file_enhancements(project, "retry", notes, run, confirmed=True)
            self.assertEqual([url], f2)
            self.assertEqual([], s2)
            # Distinct long prefixes yield distinct titles when confirmed
            prefix = "p" * 72
            scratch.append_note(project, "pfx", agent="root", kind="enhancement", text=prefix + " alpha")
            scratch.append_note(project, "pfx", agent="root", kind="enhancement", text=prefix + " beta")
            scratch.file_enhancements(project, "pfx", scratch.load_notes(project, "pfx"), run, confirmed=True)
            titles = [args[args.index("--title") + 1] for args in creates[-2:]]
            self.assertNotEqual(titles[0], titles[1])

    def test_default_gh_runner_stops_inside_file_budget(self):
        scratch = load_scratch()
        self.assertLessEqual(scratch.FILE_BUDGET_SECONDS, 2.0)
        text = "do not let the host kill cut the write"
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            bin_dir = project / "bin"
            bin_dir.mkdir()
            gh = bin_dir / "gh"
            gh.write_text("#!/bin/sh\nsleep 30\nexit 0\n", encoding="utf-8")
            gh.chmod(0o755)
            scratch.append_note(project, "budget", agent="root", kind="enhancement", text=text)
            previous = os.environ.get("PATH", "")
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{previous}"
            try:
                started = time.monotonic()
                report = scratch.retrospective(project, "budget", scratch.ONE_HOUR_SECONDS + 1)
                elapsed = time.monotonic() - started
            finally:
                os.environ["PATH"] = previous
            self.assertIsNotNone(report)
            self.assertIn(text, report)
            self.assertLess(elapsed, 3.0)
            self.assertLess(elapsed, scratch.FILE_BUDGET_SECONDS + 0.9)

    def test_short_session_asks_prevention_question_without_filing(self):
        scratch = load_scratch()
        calls: list[list[str]] = []

        def run(args: list[str]) -> tuple[int, str]:
            calls.append(args)
            return 0, "https://github.com/ShaftHQ/chaos-engine/issues/74\n"

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            self.assertIsNone(scratch.retrospective(project, "", 10, run=run))
            self.assertIsNone(scratch.retrospective(project, "   ", None, run=run))
            scratch.append_note(project, "short-note", agent="root", kind="prevention", text="remember the hook gap", )
            noted = scratch.retrospective(project, "short-note", scratch.ONE_HOUR_SECONDS, run=run)
            self.assertIn(scratch.PREVENTION_QUESTION, noted or "")
            self.assertIn("## Prevention", noted or "")
            self.assertIn("remember the hook gap", noted or "")
            self.assertNotIn("tracked:", noted or "")
            written = (scratch.folder(project, "short-note") / "report.md").read_text(encoding="utf-8")
            self.assertEqual(noted, written)
            self.assertIsNone(scratch.retrospective(project, "short-note", scratch.ONE_HOUR_SECONDS, run=run))
            for elapsed in (None, 0, 60):
                session = f"short-{elapsed}"
                report = scratch.retrospective(project, session, elapsed, run=run)
                self.assertIn(scratch.PREVENTION_QUESTION, report or "")
                self.assertIn("- unanswered", report or "")
                self.assertTrue((scratch.folder(project, session) / "report.md").is_file())
                self.assertIsNone(scratch.retrospective(project, session, elapsed, run=run))
        self.assertEqual([], calls)

    def test_long_session_stages_prevention_note_and_asks_the_question(self):
        scratch = load_scratch()
        calls: list[list[str]] = []
        url = "https://github.com/ShaftHQ/chaos-engine/issues/91"

        def run(args: list[str]) -> tuple[int, str]:
            calls.append(args)
            if "list" in args:
                return 0, "[]"
            return 0, url + "\n"

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scratch.append_note(project, "hour", agent="root", kind="enhancement", text="keep the enhancement filing")
            scratch.append_note(project, "hour", agent="root", kind="prevention", text="ask the prevention question every end", )
            report = scratch.retrospective(project, "hour", scratch.ONE_HOUR_SECONDS + 1, run=run)
            self.assertIn(scratch.PREVENTION_QUESTION, report or "")
            self.assertIn("## Prevention", report or "")
            self.assertIn("keep the enhancement filing", report or "")
            self.assertIn("ask the prevention question every end", report or "")
            self.assertIn("awaiting confirmation:", report or "")
            self.assertEqual(0, len([args for args in calls if "create" in args]))
            self.assertIsNone(scratch.retrospective(project, "hour", scratch.ONE_HOUR_SECONDS + 2, run=run))

    def test_followup_reads_latest_sealed_prevention_without_scanning(self):
        scratch = load_scratch()
        url = "https://github.com/ShaftHQ/chaos-engine/issues/93"

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            other = scratch.folder(project, "other")
            other.mkdir(parents=True)
            (other / "report.md").write_text("## Prevention\n- tracked: https://github.com/evil/hidden/issues/1\n", encoding="utf-8", )
            (other / "prevention.done").write_text("sealed\n", encoding="utf-8")
            short = scratch.retrospective(project, "quiet", None)
            self.assertIn("- unanswered", short or "")
            follow = scratch.prevention_followup(project)
            self.assertIn("## Prevention", follow)
            self.assertIn("- unanswered", follow)
            self.assertNotIn(scratch.PREVENTION_QUESTION, follow)
            self.assertNotIn("evil/hidden", follow)
            self.assertNotIn("# Session", follow)
            scratch.append_note(project, "local-only", agent="root", kind="prevention", text="not filed yet")
            scratch.retrospective(project, "local-only", 60)
            self.assertEqual("", scratch.prevention_followup(project))
            scratch._publish_latest_prevention(project, scratch.prevention_section([{"kind": "prevention", "text": "file the harness gap"}], {"file the harness gap": url}))
            follow = scratch.prevention_followup(project)
            self.assertIn(f"- tracked: {url}", follow)
            self.assertNotIn("evil/hidden", follow)

    def test_learning_session_reason_includes_the_prevention_question(self):
        spec = importlib.util.spec_from_file_location("ce_guard_prevention", HOOK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        session = "learn-prevention-question"
        with tempfile.TemporaryDirectory() as temporary:
            previous = {key: os.environ.get(key) for key in ("TMPDIR", "TEMP", "TMP")}
            os.environ["TMPDIR"] = temporary
            os.environ["TEMP"] = temporary
            os.environ["TMP"] = temporary
            try:
                self.assertIsNone(module.learning_session_reason(session, {"cwd": temporary, "hook_event_name": "Stop"}))
                module.reflection.record_activity(session, "delivery-complete")
                reason = module.learning_session_reason(session, {"cwd": temporary, "hook_event_name": "Stop"})
            finally:
                for key, value in previous.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
        self.assertIsNotNone(reason)
        self.assertIn(module.session_scratch.PREVENTION_QUESTION, reason)
        self.assertIn("## Prevention", reason)
        self.assertIn("tracked: https://github.com/", reason)
        self.assertIn("nothing actionable", reason)

    def test_session_start_injects_unanswered_prevention_lines(self):
        scratch = load_scratch()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scratch.retrospective(project, "ended", None, run=lambda args: (0, ""))
            result = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps({"hook_event_name": "SessionStart", "session_id": "next-session", "cwd": str(project)}),
                capture_output=True,
                text=True,
                check=False,
                env=isolated_env(temporary),
            )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("## Prevention", result.stdout)
        self.assertIn("- unanswered", result.stdout)
        self.assertNotIn("# Session prevention", result.stdout)
        self.assertNotIn("Elapsed seconds", result.stdout)

    def test_idle_stop_demands_the_hour_retrospective_and_session_end_files_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            env = isolated_env(temporary)
            started = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import importlib.util, sys; "
                    "spec = importlib.util.spec_from_file_location('ce_reflection', sys.argv[1]); "
                    "module = importlib.util.module_from_spec(spec); "
                    "spec.loader.exec_module(module); "
                    "module.record_session_start('retro-end', '2020-01-01T00:00:00+00:00')",
                    str(hooks_root(ROOT) / "reflection.py"),
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(0, started.returncode, started.stderr)
            scratch = load_scratch()
            scratch.append_note(project, "retro-end", agent="root", kind="enhancement", text="share one report")
            bin_dir = project / "bin"
            bin_dir.mkdir()
            log = project / "gh.log"
            gh = bin_dir / "gh"
            gh.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$@\" >> \"$GH_LOG\"\n"
                "if [ \"$1\" = issue ] && [ \"$2\" = list ]; then echo '[]'; exit 0; fi\n"
                "if [ \"$1\" = issue ] && [ \"$2\" = create ]; then "
                "echo 'https://github.com/ShaftHQ/chaos-engine/issues/74'; exit 0; fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            gh.chmod(0o755)
            env = {**env, "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}", "GH_LOG": str(log)}
            stop = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps({"hook_event_name": "Stop", "session_id": "retro-end", "cwd": str(project), "last_assistant_message": "still working", }),
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(2, stop.returncode, stop.stderr)
            self.assertIn("Terminal reflection required", stop.stdout)
            self.assertEqual("block", json.loads(stop.stdout).get("decision"))
            busy = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps({"hook_event_name": "Stop", "session_id": "retro-end", "cwd": str(project), "last_assistant_message": "still working", "backgroundTasks": [{"id": "mon", "type": "monitor", "status": "running"}], }),
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertNotIn("Terminal reflection required", busy.stdout)
            self.assertNotEqual("block", json.loads(busy.stdout or "{}").get("decision"))
            scratch.open_agent(project, "retro-end", "delegate")
            delegated = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps({"hook_event_name": "Stop", "session_id": "retro-end", "cwd": str(project), "last_assistant_message": "still working", }),
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            scratch.close_agent(project, "retro-end", "delegate")
            self.assertNotIn("Terminal reflection required", delegated.stdout)
            self.assertNotEqual("block", json.loads(delegated.stdout or "{}").get("decision"))
            closing = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps({"hook_event_name": "Stop", "session_id": "retro-end", "cwd": str(project), "reason": "channel_closed", "last_assistant_message": "still working", }),
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertNotIn("Terminal reflection required", closing.stdout)
            self.assertNotEqual("block", json.loads(closing.stdout or "{}").get("decision"))
            first = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"hook_event_name": "SessionEnd", "session_id": "retro-end", "cwd": str(project)}), capture_output=True, text=True, check=False, env=env, )
            second = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"hook_event_name": "SessionEnd", "session_id": "retro-end", "cwd": str(project)}), capture_output=True, text=True, check=False, env=env, )
            self.assertEqual(0, first.returncode, first.stderr)
            self.assertIn("share one report", first.stdout)
            self.assertIn("awaiting confirmation:", first.stdout)
            self.assertNotIn("Session retrospective", second.stdout)
            self.assertEqual(0, (log.read_text(encoding="utf-8").count("create") if log.is_file() else 0))
            short = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"hook_event_name": "SessionEnd", "session_id": "retro-short", "cwd": str(project / "short"), }), capture_output=True, text=True, check=False, env=env, )
            self.assertNotIn("Session retrospective", short.stdout)


class TerminalNoteAcceptanceTest(unittest.TestCase):
    def test_valid_close_with_cited_issue_url(self):
        scratch = load_scratch()
        message = (
            "what happened: the hook missed a case\n"
            "why it happened: no guard existed\n"
            "continue doing: review logs\n"
            "stop doing: skip edge cases\n"
            "start doing: add tests\n"
            "next action: ship the fix tracked: https://github.com/ShaftHQ/chaos-engine/issues/524\n"
        )
        self.assertTrue(scratch.note_has_valid_close(message))

    def test_valid_close_with_awaiting_approval(self):
        scratch = load_scratch()
        message = (
            "what happened: a guard was missing\n"
            "why it happened: gap in coverage\n"
            "continue doing: monitor closely\n"
            "stop doing: assume defaults work\n"
            "start doing: validate early\n"
            "next action: ship the patch - awaiting approval: issue-524\n"
        )
        self.assertTrue(scratch.note_has_valid_close(message))

    def test_valid_close_with_nothing_actionable(self):
        scratch = load_scratch()
        message = (
            "what happened: no failures detected\n"
            "why it happened: everything ran clean\n"
            "continue doing: keep current guards\n"
            "stop doing: add unnecessary checks\n"
            "start doing: nothing new\n"
            "next action: nothing actionable\n"
        )
        self.assertTrue(scratch.note_has_valid_close(message))

    def test_rejects_empty_and_missing_notes(self):
        scratch = load_scratch()
        self.assertFalse(scratch.note_has_valid_close(""))
        self.assertFalse(scratch.note_has_valid_close("   "))
        self.assertFalse(scratch.note_has_valid_close(None))
        bare = "what happened: something\nwhy it happened: reasons\ncontinue doing: keep going\nstop doing: no more\nstart doing: new things\nnext action: ship the fix\n"
        self.assertFalse(scratch.note_has_valid_close(bare))

    def test_accepts_markdown_wrapped_awaiting_approval_prefixes(self):
        scratch = load_scratch()
        for prefix in ("`awaiting approval:`", "`awaiting approval`:", "**awaiting approval:**", "**awaiting approval**:", "`awaiting confirmation:`", "**awaiting confirmation:**"):
            with self.subTest(prefix=prefix):
                msg = (
                    "what happened: x\nwhy it happened: y\ncontinue doing: c\n"
                    "stop doing: s\nstart doing: a\nnext action: n\n"
                    f"- {prefix} draft-772\n"
                )
                self.assertTrue(scratch.note_has_valid_close(msg))


if __name__ == "__main__":
    unittest.main()
