"""Offline contract for PR wait intervals (issue 603). No network."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("watch_pr_checks_603", ROOT / "scripts" / "agents" / "watch_pr_checks.py", )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


WPC = _load()


class WaitPolicyTests(unittest.TestCase):
    def test_event_wake_sleeps_zero(self):
        seconds, mode = WPC.wait_policy(phase="in_progress", adaptive=True, static_interval=30, wake_ready=True, )
        self.assertEqual(0, seconds)
        self.assertEqual("event-wake", mode)

    def test_adaptive_bounds_respect_floor(self):
        running, mode = WPC.wait_policy(phase="in_progress", adaptive=True, static_interval=30, wake_ready=False, )
        queued, _ = WPC.wait_policy(phase="queued", adaptive=True, static_interval=30, wake_ready=False, )
        idle, _ = WPC.wait_policy(phase="idle", adaptive=True, static_interval=5, wake_ready=False, )
        self.assertEqual("adaptive", mode)
        self.assertEqual(15, running)
        self.assertEqual(30, queued)
        self.assertEqual(60, idle)
        self.assertGreaterEqual(running, WPC.RATE_LIMIT_FLOOR_SECONDS)
        self.assertLess(running, WPC.STATIC_DEFAULT_SECONDS)

    def test_static_floor_blocks_sub_15(self):
        seconds, mode = WPC.wait_policy(phase="in_progress", adaptive=False, static_interval=5, wake_ready=False, )
        self.assertEqual("static", mode)
        self.assertEqual(WPC.RATE_LIMIT_FLOOR_SECONDS, seconds)
        self.assertGreaterEqual(seconds, 15)

    def test_phase_from_buckets(self):
        self.assertEqual("queued", WPC.check_phase([{"state": "QUEUED", "bucket": "queued"}]), )
        self.assertEqual("in_progress", WPC.check_phase([{"state": "IN_PROGRESS", "bucket": "pending"}]), )
        self.assertEqual("idle", WPC.check_phase([{"state": "SUCCESS", "bucket": "pass"}]), )

    def test_wake_file_token_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wake"
            self.assertIsNone(WPC.wake_file_token(path))
            path.write_text("pending\n", encoding="utf-8")
            first = WPC.wake_file_token(path)
            path.write_text("failure\n", encoding="utf-8")
            second = WPC.wake_file_token(path)
            self.assertNotEqual(first, second)

    def test_llm_poll_forbidden_in_economy_doc(self):
        text = (ROOT / "harness" / "references" / "workflows" / "09-ci-status-economy.md").read_text(encoding="utf-8")
        self.assertIn("never by LLM poll", text)
        self.assertIn("--wake-file", text)
        self.assertIn("--adaptive", text)
        self.assertIn("15s", text)
        skill = (ROOT / "harness" / "skills" / "ci-cd" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("--wake-file", skill)
        self.assertIn("must not poll CI", skill)

    def test_main_adaptive_in_progress_sleeps_15(self):
        slept: list[int] = []

        def fake_run(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"] and "headRefOid" in cmd:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "abc"}', stderr="", )
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "IN_PROGRESS", "bucket": "pending"}]', stderr="", )
            return mock.MagicMock(returncode=1, stdout="", stderr="x")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_run):
            code = WPC.main(["--pr", "1", "--adaptive"], _sleep=slept.append, _max_polls=1, )
        self.assertEqual(1, code)
        self.assertEqual([15], slept)

    def test_after_rerun_waits_past_stale_completed_snapshot_until_rerun_settles(self):
        slept: list[int] = []
        run_calls = 0

        def fake_run(cmd, **_kwargs):
            nonlocal run_calls
            if cmd[:3] == ["gh", "pr", "view"] and "headRefOid" in cmd:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "abc123"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
            if cmd[:3] == ["gh", "run", "view"]:
                run_calls += 1
                if run_calls == 1:
                    return mock.MagicMock(returncode=0, stdout='{"status": "completed", "conclusion": "failure", "headSha": "abc123"}', stderr="")
                if run_calls == 2:
                    return mock.MagicMock(returncode=0, stdout='{"status": "queued", "conclusion": "", "headSha": "abc123"}', stderr="")
                if run_calls == 3:
                    return mock.MagicMock(returncode=0, stdout='{"status": "in_progress", "conclusion": "", "headSha": "abc123"}', stderr="")
                return mock.MagicMock(returncode=0, stdout='{"status": "completed", "conclusion": "success", "headSha": "abc123"}', stderr="")
            if cmd[:3] == ["gh", "run", "list"]:
                return mock.MagicMock(returncode=0, stdout="[]", stderr="")
            return mock.MagicMock(returncode=1, stdout="", stderr="x")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_run):
            code = WPC.main(
                ["--pr", "826", "--after-rerun", "49013160285", "--adaptive", "--digest"],
                _sleep=slept.append,
                _max_polls=6,
            )
        self.assertEqual(0, code)
        self.assertEqual(4, run_calls)
        self.assertEqual([30, 30, 15], slept)

    def test_after_rerun_failure_grace_head_sha_and_other_active_runs(self):
        # 1) Rerun transitions to failure -> immediately exits 1 even if pr checks is stale GREEN.
        def fake_fail(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha1"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
            if cmd[:3] == ["gh", "run", "view"]:
                return mock.MagicMock(returncode=0, stdout='{"status": "completed", "conclusion": "failure", "headSha": "sha1"}', stderr="")
            return mock.MagicMock(returncode=1, stdout="", stderr="")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_fail):
            self.assertEqual(1, WPC.main(["--pr", "826", "--after-rerun", "10", "--rerun-grace-seconds", "0"], _sleep=lambda _s: None, _max_polls=2))

        # 2) Unavailable run_state respects grace window (does not spin forever).
        slept_none: list[int] = []
        def fake_none(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha1"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
            if cmd[:3] == ["gh", "run", "list"]:
                return mock.MagicMock(returncode=0, stdout="[]", stderr="")
            return mock.MagicMock(returncode=1, stdout="", stderr="not found")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_none):
            self.assertEqual(0, WPC.main(["--pr", "826", "--after-rerun", "999", "--rerun-grace-seconds", "30"], _sleep=slept_none.append, _max_polls=4))
        self.assertEqual([30], slept_none)

        # 3) Even after rerun settles, another active run on headSha blocks premature GREEN; head_sha None blocks GREEN.
        list_calls = 0
        def fake_other_active(cmd, **_kwargs):
            nonlocal list_calls
            if cmd[:3] == ["gh", "pr", "view"]:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha2"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
            if cmd[:3] == ["gh", "run", "view"]:
                # Mismatched headSha from prior commit -> ignored cleanly
                return mock.MagicMock(returncode=0, stdout='{"status": "completed", "conclusion": "failure", "headSha": "oldsha"}', stderr="")
            if cmd[:3] == ["gh", "run", "list"]:
                list_calls += 1
                st = "queued" if list_calls == 1 else "completed"
                return mock.MagicMock(returncode=0, stdout=f'[{{"databaseId": 5, "status": "{st}", "conclusion": "success"}}]', stderr="")
            return mock.MagicMock(returncode=1, stdout="", stderr="")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_other_active):
            self.assertEqual(0, WPC.main(["--pr", "826", "--after-rerun", "10", "--rerun-grace-seconds", "0"], _sleep=lambda _s: None, _max_polls=3))
        self.assertEqual(2, list_calls)

        def fake_no_sha(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
            return mock.MagicMock(returncode=1, stdout="", stderr="")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_no_sha):
            self.assertEqual(1, WPC.main(["--pr", "826"], _sleep=lambda _s: None, _max_polls=1))

    def test_active_head_run_blocks_premature_green_without_flag(self):
        slept: list[int] = []
        list_calls = 0

        def fake_run(cmd, **_kwargs):
            nonlocal list_calls
            if cmd[:3] == ["gh", "pr", "view"] and "headRefOid" in cmd:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha999"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
            if cmd[:3] == ["gh", "run", "list"]:
                list_calls += 1
                if list_calls == 1:
                    return mock.MagicMock(returncode=0, stdout='[{"databaseId": 77, "status": "in_progress", "conclusion": ""}]', stderr="")
                return mock.MagicMock(returncode=0, stdout='[{"databaseId": 77, "status": "completed", "conclusion": "success"}]', stderr="")
            return mock.MagicMock(returncode=1, stdout="", stderr="x")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_run):
            code = WPC.main(["--pr", "826", "--adaptive"], _sleep=slept.append, _max_polls=4)
        self.assertEqual(0, code)
        self.assertEqual(2, list_calls)
        self.assertEqual([15], slept)

    def test_negative_rerun_grace_rejected(self):
        with self.assertRaises(ValueError):
            WPC.main(["--pr", "1", "--rerun-grace-seconds", "-1"])

    def test_terminal_failures_classify_red_and_fail_fast_or_settled_red_exit(self):
        for state in ("FAILURE", "TIMED_OUT", "ERROR", "ACTION_REQUIRED", "STALE", "CANCELLED"):
            with self.subTest(state=state):
                self.assertEqual(
                    ("RED",),
                    WPC.classify_checks([{"name": "ci", "state": state, "bucket": "fail"}]),
                )
        # registration_grace=True only keeps CANCELLED pending (#6196); FAILURE is still RED
        self.assertEqual(("RED",), WPC.classify_checks([{"name": "ci", "state": "FAILURE", "bucket": "fail"}], registration_grace=True))

        # --fail-fast exits 1 on poll 1 without sleeping even while another check is IN_PROGRESS
        slept_ff: list[int] = []
        def fake_ff(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha1"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(
                    returncode=0,
                    stdout='[{"name": "shard1", "state": "FAILURE", "bucket": "fail"}, {"name": "macos", "state": "IN_PROGRESS", "bucket": "pending"}]',
                    stderr="",
                )
            return mock.MagicMock(returncode=1, stdout="", stderr="")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_ff):
            code = WPC.main(["--pr", "832", "--fail-fast"], _sleep=slept_ff.append, _max_polls=10)
        self.assertEqual(1, code)
        self.assertEqual([], slept_ff)

        # Default (no --fail-fast): settled RED across 2 consecutive polls on the same head_sha exits 1 instead of idling 45m
        slept_settled: list[int] = []
        def fake_settled(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha1"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(
                    returncode=0,
                    stdout='[{"name": "shard1", "state": "FAILURE", "bucket": "fail"}, {"name": "shard2", "state": "SUCCESS", "bucket": "pass"}]',
                    stderr="",
                )
            if cmd[:3] == ["gh", "run", "list"]:
                return mock.MagicMock(returncode=0, stdout="[]", stderr="")
            return mock.MagicMock(returncode=1, stdout="", stderr="")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_settled):
            code2 = WPC.main(["--pr", "832", "--adaptive"], _sleep=slept_settled.append, _max_polls=20)
        self.assertEqual(1, code2)
        self.assertEqual([60], slept_settled)

    def test_fast_red_polls_exits_early_while_slower_jobs_active(self):
        slept: list[int] = []

        def fake_active_red(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha855"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return mock.MagicMock(
                    returncode=0,
                    stdout='[{"name": "unit", "state": "FAILURE", "bucket": "fail"}, {"name": "macos", "state": "IN_PROGRESS", "bucket": "pending"}]',
                    stderr="",
                )
            return mock.MagicMock(returncode=1, stdout="", stderr="")

        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_active_red), mock.patch.object(
            sys, "stderr", new_callable=lambda: __import__("io").StringIO()
        ) as err_buf:
            code = WPC.main(["--pr", "855", "--adaptive"], _sleep=slept.append, _max_polls=10)
        self.assertEqual(1, code)
        self.assertEqual([15], slept)
        self.assertIn("fast_red=true", err_buf.getvalue())

        # --fast-red-polls 0 disables early exit while slower jobs stay active.
        slept_disabled: list[int] = []
        with mock.patch.object(WPC.subprocess, "run", side_effect=fake_active_red), mock.patch.object(
            sys, "stderr", new_callable=lambda: __import__("io").StringIO()
        ) as err_buf2:
            code_disabled = WPC.main(["--pr", "855", "--fast-red-polls", "0"], _sleep=slept_disabled.append, _max_polls=3)
        self.assertEqual(1, code_disabled)
        self.assertEqual(3, len(slept_disabled))
        self.assertNotIn("fast_red=true", err_buf2.getvalue())

        with self.assertRaises(ValueError):
            WPC.main(["--pr", "855", "--fast-red-polls", "-1"])


if __name__ == "__main__":
    sys.exit(unittest.main())
