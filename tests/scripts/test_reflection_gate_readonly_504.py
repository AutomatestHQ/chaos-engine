"""Issue 504/508: verify _skip_git_global_options fix, branch flags, guard_parts/02.py condition, and reflection gate."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, runtime_root  # noqa: E402
GUARD_PATH = hooks_root(ROOT) / "guard.py"
REFLECTION_PATH = hooks_root(ROOT) / "reflection.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestReflectionGateReadonly504(unittest.TestCase):
    def setUp(self) -> None:
        self._saved_tmpdir = os.environ.get("TMPDIR")
        self.ledger_root = Path("/tmp") / "ce-504-ledger" / self.id().replace(".", "_")
        shutil.rmtree(self.ledger_root, ignore_errors=True)
        self.ledger_root.mkdir(parents=True)
        os.environ["TMPDIR"] = str(self.ledger_root)
        tempfile.tempdir = None
        self.guard = _load("guard_504", GUARD_PATH)
        self.reflection = _load("reflection_504", REFLECTION_PATH)
        self.guard.reflection = self.reflection
        self.sid = f"test-504-{os.getpid()}"
        self.td = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.td.cleanup()
        try:
            self.reflection.ledger_path(self.sid).unlink(missing_ok=True)
        except Exception:
            pass
        shutil.rmtree(self.ledger_root, ignore_errors=True)
        if self._saved_tmpdir is not None:
            os.environ["TMPDIR"] = self._saved_tmpdir
        else:
            os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None

    def _trigger_third_fix(self) -> None:
        for target in ("t1", "t2", "t3"):
            self.reflection.record_failure(self.sid, phase="tool-outcome", target=target, failure_class="tool-failure", attempted=True, )
        self.assertIsNotNone(self.reflection.pending_checkpoint(self.sid))

    # ── read_only_diagnostic_command ──────────────────────────────────

    def test_read_only_git_log(self) -> None:
        self.assertTrue(self.guard.read_only_diagnostic_command("git -C /tmp/repo log -n 5"))

    def test_read_only_git_status(self) -> None:
        self.assertTrue(self.guard.read_only_diagnostic_command("git status"))

    def test_read_only_git_cat_file(self) -> None:
        self.assertTrue(self.guard.read_only_diagnostic_command("git cat-file -e HEAD:README.md"))

    def test_read_only_git_merge_base(self) -> None:
        self.assertTrue(self.guard.read_only_diagnostic_command("git merge-base --is-ancestor origin/main HEAD"))

    def test_read_only_chained_fetch_rev_parse_merge_base(self) -> None:
        cmd = "git fetch origin main && git rev-parse origin/main && git merge-base --is-ancestor origin/main HEAD"
        self.assertTrue(self.guard.read_only_diagnostic_command(cmd))

    def test_read_only_git_log_grep(self) -> None:
        self.assertTrue(self.guard.read_only_diagnostic_command("git log --grep='rm cp fix' -n 1"))

    # ── branch flags ──────────────────────────────────────────────────

    def test_branch_delete_is_not_read_only(self) -> None:
        self.assertFalse(self.guard.read_only_diagnostic_command("git branch -D feat"))

    def test_branch_show_current_is_read_only(self) -> None:
        self.assertTrue(self.guard.read_only_diagnostic_command("git branch --show-current"))

    # ── mutation_command ──────────────────────────────────────────────

    def test_mutation_git_commit(self) -> None:
        self.assertTrue(self.guard.mutation_command("git commit -m fix"))

    def test_read_only_commands_are_not_mutation(self) -> None:
        for cmd in ("git -C /tmp/repo log -n 5", "git status", "git cat-file -e HEAD:README.md", ):
            self.assertFalse(self.guard.mutation_command(cmd))

    # ── _command_guard_state ─────────────────────────────────────────

    def test_guard_state_read_only_returns_empty_reason(self) -> None:
        self._trigger_third_fix()
        for cmd in (
            "git -C /tmp/repo log -n 5",
            "git status",
            "git cat-file -e HEAD:README.md",
            "git merge-base --is-ancestor origin/main HEAD",
            "git fetch origin main && git rev-parse origin/main && git merge-base --is-ancestor origin/main HEAD",
            "git log --grep='rm cp fix' -n 1",
        ):
            event = {"cwd": self.td.name}
            receipt, mutation, reason = self.guard._command_guard_state(event, "PreToolUse", (cmd,), "Bash", {}, "", "", self.sid)
            self.assertEqual("", reason, f"Expected empty reason for: {cmd}")

    def test_guard_state_mutation_returns_reflection_required(self) -> None:
        self._trigger_third_fix()
        event = {"cwd": self.td.name}
        receipt, mutation, reason = self.guard._command_guard_state(event, "PreToolUse", ("git commit -m fix",), "Bash", {}, "", "", self.sid)
        self.assertIn("Reflection required", reason)

    # ── _record_failed_result ────────────────────────────────────────

    def test_record_failed_result_marks_attempted_false_on_read_only(self) -> None:
        response = {"exit_code": 1, "stderr": "network error"}
        event = {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "session_id": self.sid, "tool_use_id": "obs-1", "tool_input": {"command": "git fetch origin main"}, "tool_response": response, }
        buffer = StringIO()
        with redirect_stdout(buffer):
            result = self.guard._record_failed_result(event, "PostToolUseFailure", ("git fetch origin main",), "Bash", self.sid)
        entries_list = self.reflection.entries(self.sid)
        latest = entries_list[-1]
        self.assertFalse(latest.get("attempted"))

    # ── reflection record_failure + pending_checkpoint ────────────────

    def test_three_failures_trigger_checkpoint_third_fix(self) -> None:
        for i, target in enumerate(["t1", "t2", "t3"], 1):
            self.reflection.record_failure(self.sid, phase="tool-outcome", target=target, failure_class="tool-failure", attempted=True, )
        checkpoint = self.reflection.pending_checkpoint(self.sid)
        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint["trigger"], "third-fix")

    def test_killed_monitor_and_hook_deny_do_not_count_toward_third_fix(self) -> None:
        """Issue 543: a killed monitor and a hook deny are not fix attempts."""
        for index in range(3):
            self.reflection.record_failure(self.sid, phase="tool-outcome", target=f"kill-{index}", failure_class="interrupted", attempted=True, command=f"python3 ce-watch-{index}.py", )
            self.reflection.record_failure(self.sid, phase="tool-outcome", target=f"deny-{index}", failure_class="hook-deny", attempted=True, command="hook deny delegation_gate.py record", )
        self.reflection.append_entry(
            self.sid,
            {
                "schemaVersion": 1,
                "kind": "task-failure",
                "failureId": "failure-already-interrupted",
                "fingerprint": "interrupted-fingerprint",
                "attempted": True,
                "failureClass": "interrupted",
                "phase": "tool-outcome",
                "target": "legacy-kill",
                "platform": "linux",
                "invariant": "command-outcome",
                "head": "unknown",
            },
        )
        self.assertEqual(0, self.reflection.attempted_failure_count(self.sid))
        self.assertIsNone(self.reflection.pending_checkpoint(self.sid))

    def test_session_diagnostics_stay_under_third_fix(self) -> None:
        """12:00-12:28 shape: one real regression, diagnostics do not deny."""
        rows = [
            ("python3 -m pytest tests/scripts/test_rollback.py", "real", "tool-failure"),
            ("git checkout origin/main && python3 -m pytest tests/scripts/test_rollback.py", "base-1", "tool-failure", ),
            ("python3 -m pytest tests/scripts/test_rollback.py baseline", "base-2", "tool-failure", ),
            ("python3 -m pytest tests/scripts/test_rollback.py baseline", "base-3", "tool-failure", ),
            ("gh pr checks 165", "checks", "tool-failure"),
            ("python3 ce-watch-526.py", "watch", "interrupted"),
            ("hook deny", "deny", "hook-deny"),
        ]
        for command, target, failure_class in rows:
            self.reflection.record_failure(self.sid, phase="tool-outcome", target=target, failure_class=failure_class, attempted=True, command=command, )
        self.assertLess(self.reflection.attempted_failure_count(self.sid), 3)
        self.assertIsNone(self.reflection.pending_checkpoint(self.sid))

    def test_deny_message_lists_counted_commands(self) -> None:
        commands = ["python3 -m pytest tests/a.py", "python3 -m pytest tests/b.py", "python3 -m pytest tests/c.py", ]
        for command, target in zip(commands, ("t1", "t2", "t3"), strict=True):
            self.reflection.record_failure(self.sid, phase="tool-outcome", target=target, failure_class="tool-failure", attempted=True, command=command, )
        checkpoint = self.reflection.pending_checkpoint(self.sid)
        self.assertIsNotNone(checkpoint)
        self.assertEqual("third-fix", checkpoint["trigger"])
        text = self.reflection.recovery_message("reflection.py", self.sid, checkpoint)
        self.assertIn("Counted commands:", text)
        for command in commands:
            self.assertIn(command.split()[-1], text)

    # ── ChaosEngine authorship blocking (issue 521/524) ──────────────

    def test_chaosengine_name_blocked_when_origin_unset(self) -> None:
        """ChaosEngine authorship must fail when origin URL is empty."""
        mod = _load("commit_identity_524", runtime_root(ROOT) / "commit_identity.py")
        failures = mod.pre_commit_identity_failures(name="ChaosEngine", email="chaosengine@mail.grokbot.com", remote_url="", )
        self.assertEqual(len(failures), 1)
        self.assertIn("unset", failures[0])
        self.assertIn("ChaosEngine authorship blocked", failures[0])

    def test_chaosengine_name_blocked_when_origin_unrecognized(self) -> None:
        """ChaosEngine authorship must fail for an unknown origin."""
        mod = _load("commit_identity_524", runtime_root(ROOT) / "commit_identity.py")
        failures = mod.pre_commit_identity_failures(name="ChaosEngine", email="chaosengine@mail.grokbot.com", remote_url="https://github.com/other/repo.git", )
        self.assertEqual(len(failures), 1)
        self.assertIn("ChaosEngine authorship blocked", failures[0])

    def test_non_chaosengine_identity_allowed_when_origin_unset(self) -> None:
        """Non-ChaosEngine identities must be allowed when origin is unset."""
        mod = _load("commit_identity_524", runtime_root(ROOT) / "commit_identity.py")
        failures = mod.pre_commit_identity_failures(name="Developer", email="dev@example.com", remote_url="", )
        self.assertEqual(failures, [])


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(["git", "-C", str(repo), *args], check=False, capture_output=True, text=True, )
    if check and completed.returncode != 0:
        raise AssertionError(completed.stderr or completed.stdout)
    return completed


def _init_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init")
    _git(path, "config", "user.email", "issue544@example.com")
    _git(path, "config", "user.name", "Issue 544")
    _git(path, "config", "commit.gpgsign", "false")


def _make_writable(path: Path) -> None:
    if not path.exists():
        return
    for root, dirs, files in os.walk(path):
        current = Path(root)
        current.chmod(current.stat().st_mode | stat.S_IWRITE | stat.S_IEXEC)
        for name in dirs + files:
            item = current / name
            item.chmod(item.stat().st_mode | stat.S_IWRITE)


class TestIssue544Closeout(TestReflectionGateReadonly504):
    """Issue 544 close-out loop. Temporary directories only."""

    def test_session_start_names_overlay_gap_and_doctor_lists_hook_files(self) -> None:
        repo = Path(self.td.name) / "overlay-repo"
        _init_repo(repo)
        hooks = repo / "harness" / "hooks"
        hooks.mkdir(parents=True)
        (hooks / "same_hook.py").write_text("same\n", encoding="utf-8")
        (hooks / "drifted_hook.py").write_text("old\n", encoding="utf-8")
        _git(repo, "add", "harness/hooks/same_hook.py", "harness/hooks/drifted_hook.py")
        _git(repo, "commit", "-m", "old hooks")
        old = _git(repo, "rev-parse", "HEAD").stdout.strip()
        installed = repo / ".chaos-engine" / "hooks"
        installed.mkdir(parents=True)
        (installed / "same_hook.py").write_text("same\n", encoding="utf-8")
        (installed / "drifted_hook.py").write_text("old\n", encoding="utf-8")
        (repo / ".chaos-engine-hosts.json").write_text(json.dumps({"coreCommit": old}), encoding="utf-8")
        (hooks / "drifted_hook.py").write_text("new\n", encoding="utf-8")
        _git(repo, "add", "harness/hooks/drifted_hook.py")
        _git(repo, "commit", "-m", "new hooks")
        origin = _git(repo, "rev-parse", "HEAD").stdout.strip()
        _git(repo, "update-ref", "refs/remotes/origin/main", origin)
        listed = self.reflection.doctor_overlay_hook_files(repo)
        self.assertTrue(any(item.endswith("drifted_hook.py") for item in listed))
        self.assertFalse(any(item.endswith("same_hook.py") for item in listed))
        buffer = StringIO()
        with redirect_stdout(buffer):
            code = self.guard._session_start_output({"hook_event_name": "SessionStart", "cwd": str(repo), "session_id": self.sid, }, "SessionStart", self.sid, None, )
        self.assertEqual(0, code)
        context = json.loads(buffer.getvalue())["additionalContext"]
        self.assertIn("1 commits behind", context)
        self.assertIn(old, context)
        self.assertIn(origin, context)

    def test_delivery_merge_cleanup_restores_stream_worktree_count(self) -> None:
        repo = Path(self.td.name) / "wt-repo"
        _init_repo(repo)
        (repo / "keep.txt").write_text("keep\n", encoding="utf-8")
        _git(repo, "add", "keep.txt")
        _git(repo, "commit", "-m", "init")
        pre = Path(self.td.name) / "pre-existing"
        _git(repo, "worktree", "add", "--detach", str(pre), "HEAD")
        scratch = _load("scratch_544", hooks_root(ROOT) / "session_scratch.py")
        before = scratch.stream_worktree_count(repo)
        session = Path(self.td.name) / "session-stream"
        _git(repo, "worktree", "add", "--detach", str(session), "HEAD")
        self.assertEqual(before + 1, scratch.stream_worktree_count(repo))
        after = scratch.delivery_merge_cleanup(repo, [session])
        self.assertEqual(before, after)
        self.assertFalse(session.exists())
        self.assertTrue(pre.exists())
        self.assertTrue((repo / "keep.txt").is_file())

    def test_one_turn_emits_one_stop_block(self) -> None:
        project = Path(self.td.name) / "one-block"
        project.mkdir()
        self.reflection.record_session_start(self.sid, "2020-01-01T00:00:00+00:00")
        self.reflection.record_activity(self.sid, "delivery-complete")
        event = {"hook_event_name": "Stop", "cwd": str(project), "session_id": self.sid}
        first = self.guard._stop_block_reason(event, self.sid)
        second = self.guard._stop_block_reason({**event, "stop_hook_active": True}, self.sid)
        self.assertEqual(first, second)
        self.assertTrue(first.strip())
        self.assertEqual(1, len(re.findall(r"(?m)^## ", first)))
        self.assertIn("awaiting approval:", first.casefold())

    def test_learning_session_drafts_without_issue_or_pull_request(self) -> None:
        project = Path(self.td.name) / "learn"
        project.mkdir()
        scratch = _load("scratch_544_learn", hooks_root(ROOT) / "session_scratch.py")
        calls: list[list[str]] = []

        def run(args: list[str]) -> tuple[int, str]:
            calls.append(list(args))
            return 0, ""

        draft = scratch.run_learning_session(project, self.sid, "lesson from the stop", run=run)
        self.assertTrue(draft.is_file())
        self.assertIn("awaiting approval:", draft.read_text(encoding="utf-8"))
        self.assertEqual([], calls)
        self.guard.reflection.record_activity(self.sid, "delivery-complete")
        reason = self.guard.learning_session_reason(self.sid, {"hook_event_name": "Stop", "cwd": str(project), "session_id": self.sid})
        self.assertTrue(reason)
        drafts = list(scratch.folder(project, self.sid).glob("learning-draft.md"))
        self.assertEqual(1, len(drafts))
        self.assertIn("awaiting approval:", drafts[0].read_text(encoding="utf-8"))

    def test_stop_after_fixture_merge_uses_merged_text(self) -> None:
        repo = Path(self.td.name) / "merge-repo"
        _init_repo(repo)
        source = repo / "harness" / "hooks" / "stop_message.txt"
        source.parent.mkdir(parents=True)
        source.write_text("OLD_STOP_MESSAGE\n", encoding="utf-8")
        installed = repo / ".chaos-engine" / "hooks" / "stop_message.txt"
        installed.parent.mkdir(parents=True)
        installed.write_text("OLD_STOP_MESSAGE\n", encoding="utf-8")
        _git(repo, "add", "harness/hooks/stop_message.txt")
        _git(repo, "commit", "-m", "old stop")
        trunk = _git(repo, "branch", "--show-current").stdout.strip()
        _git(repo, "checkout", "-b", "change-stop")
        source.write_text("MERGED_STOP_MESSAGE\n", encoding="utf-8")
        _git(repo, "add", "harness/hooks/stop_message.txt")
        _git(repo, "commit", "-m", "new stop")
        _git(repo, "checkout", trunk)
        _git(repo, "merge", "--no-ff", "-m", "merge stop text", "change-stop")
        self.assertEqual("OLD_STOP_MESSAGE", installed.read_text(encoding="utf-8").strip())
        self.reflection.record_activity(self.sid, "delivery-complete")
        reason = self.guard._stop_block_reason({"hook_event_name": "Stop", "cwd": str(repo), "session_id": self.sid}, self.sid, )
        self.assertIn("MERGED_STOP_MESSAGE", reason)
        self.assertNotIn("OLD_STOP_MESSAGE", reason)

    def test_reviewer_snapshot_keeps_head_while_writer_commits(self) -> None:
        repo = Path(self.td.name) / "review-repo"
        try:
            _init_repo(repo)
            (repo / "file.txt").write_text("one\n", encoding="utf-8")
            _git(repo, "add", "file.txt")
            _git(repo, "commit", "-m", "one")
            sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
            packet = _load("review_packet_544", runtime_root(ROOT) / "review_packet.py")
            snap = Path(self.td.name) / "reviewer-snap"
            packet.pin_reviewer_snapshot(repo, sha, snap)
            (repo / "file.txt").write_text("two\n", encoding="utf-8")
            _git(repo, "add", "file.txt")
            _git(repo, "commit", "-m", "writer moves stream")
            self.assertNotEqual(sha, _git(repo, "rev-parse", "HEAD").stdout.strip())
            self.assertEqual(sha, packet.reviewer_head(snap))
            with self.assertRaises(PermissionError):
                (snap / "file.txt").write_text("writer edit\n", encoding="utf-8")
            denied = _git(snap, "commit", "-am", "writer on snapshot", check=False)
            self.assertNotEqual(0, denied.returncode)
            self.assertEqual(sha, packet.reviewer_head(snap))
        finally:
            _make_writable(Path(self.td.name) / "reviewer-snap")

    def test_pr_merge_residual_gate(self) -> None:
        project = Path(self.td.name) / "residual"
        project.mkdir()
        verdict = project / ".chaos-engine-state" / "review-verdict.txt"
        verdict.parent.mkdir(parents=True)
        verdict.write_text("residual: awaiting-approval draft\n", encoding="utf-8")
        ready = {"mergeStateStatus": "CLEAN", "unresolved": 0, "hasStrategyFlag": True, "checks": [{"name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, }], }
        self.guard.live_merge_probe = lambda *_args, **_kwargs: ready
        event = {"cwd": str(project), "hook_event_name": "PreToolUse"}
        _receipt, _mutation, reason = self.guard._command_guard_state(event, "PreToolUse", ("gh pr merge 544 --merge",), "Bash", {"command": "gh pr merge 544 --merge"}, "", "", self.sid, )
        self.assertIn("residual", reason.casefold())
        self.assertIn("refused gh pr merge", reason.casefold())
        verdict.write_text("residual: awaiting-approval draft\n" "filed: https://github.com/ShaftHQ/chaos-engine/issues/544\n", encoding="utf-8", )
        _receipt, _mutation, allowed = self.guard._command_guard_state(event, "PreToolUse", ("gh pr merge 544 --merge",), "Bash", {"command": "gh pr merge 544 --merge"}, "", "", self.sid, )
        self.assertNotIn("residual", allowed.casefold())
        verdict.write_text("residual: known limit\naccepted-by-owner: owner accepted the limit\n", encoding="utf-8", )
        _receipt, _mutation, accepted = self.guard._command_guard_state(event, "PreToolUse", ("gh pr merge 544 --merge",), "Bash", {"command": "gh pr merge 544 --merge"}, "", "", self.sid, )
        self.assertNotIn("residual", accepted.casefold())

    def test_next_action_merge_without_wake_is_rejected(self) -> None:
        project = Path(self.td.name) / "next-action"
        project.mkdir()
        event = {"hook_event_name": "Stop", "cwd": str(project), "session_id": self.sid, "last_assistant_message": "Next action: merge PR 539\n", }
        reason = self.guard._stop_block_reason(event, self.sid)
        self.assertIn("539", reason)
        self.assertIn("Hint:", reason)
        watching = {**event, "backgroundTasks": [{"command": "python3 scripts/agents/watch_pr_checks.py --pr 539 --until-merged", }], }
        self.assertNotIn("Hint:", self.guard._stop_block_reason(watching, self.sid))
        armed = project / ".chaos-engine-state" / "auto-merge.json"
        armed.parent.mkdir(parents=True)
        armed.write_text(json.dumps({"pullRequest": 539, "armed": True}), encoding="utf-8")
        self.assertNotIn("Hint:", self.guard._stop_block_reason(event, self.sid))

    # ── Issue #677: plan-epoch reset, catch-22 receipt, compact recovery ───

    def test_677_plan_epoch_clears_prior_failures_and_resets_elapsed(self) -> None:
        self.reflection.record_session_start(self.sid, "2020-01-01T00:00:00+00:00")
        self._trigger_third_fix()
        self.assertGreater(self.reflection.session_elapsed_seconds(self.sid) or 0, 3600)
        self.assertGreater(self.reflection.plan_elapsed_seconds(self.sid) or 0, 3600)
        self.assertTrue(self.reflection.record_plan_epoch(self.sid, "new-plan"))
        self.assertIsNone(self.reflection.pending_checkpoint(self.sid))
        self.assertLess(self.reflection.plan_elapsed_seconds(self.sid) or 9999, 60)
        self.assertGreater(self.reflection.session_elapsed_seconds(self.sid) or 0, 3600)
        project = Path(self.td.name) / "proj-677"
        project.mkdir()
        event = {"hook_event_name": "PreToolUse", "cwd": str(project), "session_id": self.sid}
        _rcpt, _mut, pre_reason = self.guard._command_guard_state(event, "PreToolUse", ("pytest -q",), "Bash", {"command": "pytest -q"}, "", "", self.sid)
        self.assertEqual("", pre_reason)
        stop_event = {"hook_event_name": "Stop", "cwd": str(project), "session_id": self.sid}
        self.assertEqual("", self.guard._terminal_reflection_reason(stop_event, self.sid))
        # Genuine 3x failures within the new plan still trigger third-fix.
        self._trigger_third_fix()
        self.assertEqual("third-fix", self.reflection.pending_checkpoint(self.sid)["trigger"])

    def test_677_active_in_progress_plan_defers_terminal_reflection(self) -> None:
        self.reflection.record_session_start(self.sid, "2020-01-01T00:00:00+00:00")
        project = Path(self.td.name) / "active-plan-677"
        project.mkdir()
        tasks_dir = Path(self.td.name) / "tasks-677"
        saved_tasks = os.environ.get("CHAOS_ENGINE_TASKS_DIR")
        os.environ["CHAOS_ENGINE_TASKS_DIR"] = str(tasks_dir)
        try:
            plan_model = _load("plan_model_677", runtime_root(ROOT) / "plan_model.py")
            plan = plan_model.fresh_plan("p677", [plan_model.blank_step("s1", "Work", "in_progress")])
            plan_model.save(plan)
            plan_model.bind_active_task("p677", session_id=self.sid, root=project)
            stop_event = {"hook_event_name": "Stop", "cwd": str(project), "session_id": self.sid}
            self.assertEqual("", self.guard._terminal_reflection_reason(stop_event, self.sid))
        finally:
            if saved_tasks is None:
                os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
            else:
                os.environ["CHAOS_ENGINE_TASKS_DIR"] = saved_tasks

    def test_677_wrapped_receipt_invocation_matrix(self) -> None:
        self._trigger_third_fix()
        rel = os.path.relpath(str(REFLECTION_PATH), str(ROOT)).replace("\\", "/")
        win_rel = rel.replace("/", "\\")
        intake = _load("architect_intake_677", runtime_root(ROOT) / "architect_intake.py")
        cases = [
            (f"cd {ROOT} && python3 {rel} receipt --session-id {self.sid} --assumption a --alternative b --change c --proof d --outcome e", True),
            (f"Set-Location {ROOT}; python3 {rel} receipt --session-id={self.sid} --assumption a", True),
            (f'py -3 "{win_rel}" receipt --session-id {self.sid} --assumption a', True),
            (f"python3 {rel} receipt --session-id {self.sid} --assumption a && rm -rf /", False),
            (f"rm -rf / && python3 {rel} receipt --session-id {self.sid} --assumption a", False),
            (f"cd $(pwd) && python3 {rel} receipt --session-id {self.sid} --assumption a", False),
        ]
        saved_cwd = os.getcwd()
        os.chdir(ROOT)
        try:
            event = {"hook_event_name": "PreToolUse", "cwd": str(ROOT), "session_id": self.sid}
            for cmd, expected in cases:
                with self.subTest(cmd=cmd):
                    rcpt, _mut, reason = self.guard._command_guard_state(event, "PreToolUse", (cmd,), "Bash", {"command": cmd}, "", "", self.sid)
                    self.assertEqual(expected, rcpt)
                    if expected:
                        self.assertEqual("", reason)
                    elif "rm -rf" in cmd:
                        self.assertNotEqual("", reason)
                    if "Set-Location" in cmd or "cd " in cmd:
                        self.assertEqual(expected, intake._architect_diagnostic_command(cmd))
        finally:
            os.chdir(saved_cwd)

    def test_677_recovery_message_fits_before_host_truncation(self) -> None:
        self._trigger_third_fix()
        ckpt = self.reflection.pending_checkpoint(self.sid)
        saved_cwd = os.getcwd()
        os.chdir(ROOT)
        try:
            msg = self.reflection.recovery_message(REFLECTION_PATH, "67d9c86d-8dc6-4a35-abcc-306290c6e6fc", ckpt)
        finally:
            os.chdir(saved_cwd)
        head = msg[:240]
        for flag in ("--session-id", "--assumption", "--alternative", "--change", "--proof", "--outcome"):
            self.assertIn(flag, head)

    def test_836_tool_py_reflection_receipt_status_and_ledger_path(self) -> None:
        self._trigger_third_fix()
        ckpt = self.reflection.pending_checkpoint(self.sid)
        tool_py = ROOT / "harness" / "tool.py"
        reason = self.guard.checkpoint_reason(ckpt, self.sid)
        self.assertIn("tool.py reflection receipt", reason[:240])
        self.assertIn("Ledger:", reason)
        self.assertIn(str(self.reflection.ledger_path(self.sid)), reason)

        saved_cwd = os.getcwd()
        os.chdir(ROOT)
        try:
            event = {"hook_event_name": "PreToolUse", "cwd": str(ROOT), "session_id": self.sid}
            cmd = f"python3 {tool_py.relative_to(ROOT)} reflection receipt --session-id {self.sid} --assumption a --alternative b --change c --proof d --outcome e"
            rcpt, _mut, guard_reason = self.guard._command_guard_state(event, "PreToolUse", (cmd,), "Bash", {"command": cmd}, "", "", self.sid)
            self.assertTrue(rcpt)
            self.assertEqual("", guard_reason)
            # User-scope /payload/<sha>/tool.py reflection receipt must not trigger _anti_bypass_target_reason
            with tempfile.TemporaryDirectory() as udir:
                ptool = Path(udir) / "payload" / "0123456789abcdef" / "tool.py"
                ptool.parent.mkdir(parents=True)
                ptool.write_text((ROOT / "harness" / "tool.py").read_text(encoding="utf-8"), encoding="utf-8")
                payload_cmd = f"python3 {ptool} reflection receipt --session-id {self.sid} --assumption a"
                self.assertEqual("", self.guard._anti_bypass_target_reason("Bash", {"command": payload_cmd}, (payload_cmd,), ROOT))
                status_cmd = f"python3 {ptool} reflection status --session-id {self.sid}"
                self.assertEqual("", self.guard._anti_bypass_target_reason("Bash", {"command": status_cmd}, (status_cmd,), ROOT))
                self.assertEqual("status", self.guard.reflection_recovery(status_cmd, cwd=ROOT))
            # Direct hooks dir shell edit remains blocked
            hook_edit = "echo hacked > .chaos-engine/hooks/reflection.py"
            self.assertTrue(self.guard._anti_bypass_target_reason("Bash", {"command": hook_edit}, (hook_edit,), ROOT))
        finally:
            os.chdir(saved_cwd)

        # CLI status + receipt JSON expose ledgerPath, ledgerDir, envSource via tool.py
        status_proc = subprocess.run([sys.executable, str(tool_py), "reflection", "status", "--session-id", self.sid], capture_output=True, text=True, check=False)
        self.assertEqual(0, status_proc.returncode, status_proc.stderr)
        status_doc = json.loads(status_proc.stdout)
        self.assertEqual(str(self.reflection.ledger_path(self.sid)), status_doc["ledgerPath"])
        self.assertTrue(status_doc["envSource"])

        rcpt_proc = subprocess.run(
            [sys.executable, str(tool_py), "reflection", "receipt", "--session-id", self.sid, "--assumption", "a", "--alternative", "b", "--change", "c", "--proof", "d", "--outcome", "e"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(0, rcpt_proc.returncode, rcpt_proc.stderr)
        rcpt_doc = json.loads(rcpt_proc.stdout)
        self.assertEqual(str(self.reflection.ledger_path(self.sid)), rcpt_doc["ledgerPath"])
        self.assertIsNone(self.reflection.pending_checkpoint(self.sid))

    def test_948_replan_double_quoted_rca_allowed_and_injection_blocked(self) -> None:
        intake = _load("architect_intake_948", runtime_root(ROOT) / "architect_intake.py")
        allowed = (
            'python3 .chaos-engine/tool.py architect replan --rca "a; b && c | d > out; rm old"',
            'python3 .chaos-engine/tool.py architect replan --task t1 --rca="foo; bar"',
            "python3 .chaos-engine/tool.py architect replan --rca 'a; b'",
        )
        for cmd in allowed:
            self.assertTrue(intake._architect_diagnostic_command(cmd), cmd)
        blocked = (
            'python3 .chaos-engine/tool.py architect replan --rca "a; $(rm -rf /)"',
            'python3 .chaos-engine/tool.py architect replan --rca "a; `id`"',
            'python3 .chaos-engine/tool.py architect replan --rca "a; b" && rm -rf /',
            'python3 .chaos-engine/tool.py architect replan --rca "a; b" > /tmp/x',
            "python3 .chaos-engine/tool.py architect replan --rca 'x\\' ; rm -rf / '",
            "python3 .chaos-engine/tool.py plan \\' ; rm -rf / '",
            "git status \\' && rm -rf / '",
            'python3 .chaos-engine/tool.py status; rm -rf /',
        )
        for cmd in blocked:
            self.assertFalse(intake._architect_diagnostic_command(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
