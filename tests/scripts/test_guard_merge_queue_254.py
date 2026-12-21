"""#254: cross-repo -R/--repo forwarding and merge_queue BLOCKED readiness gate."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module

GUARD = _load("chaos_engine_guard_254", hooks_root(ROOT) / "guard.py")

def ready(**overrides):
    snapshot = {"checks": [{"name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True}, ], "unresolved": 0, "hasNextPage": False, "mergeStateStatus": "CLEAN", "files": ["README.md"], "filesComplete": True, }
    snapshot.update(overrides)
    return snapshot

def blocked(**overrides):
    snapshot = ready(mergeStateStatus="BLOCKED", baseHasMergeQueue=True, hasStrategyFlag=False, reviewDecision="APPROVED", )
    snapshot.update(overrides)
    return snapshot

class RepoForwarding254Test(unittest.TestCase):
    def test_repo_reaches_probe_for_every_cli_spelling(self) -> None:
        cases = (
            ("gh pr merge 8189 -R ShaftHQ/SHAFT_ENGINE --merge", "ShaftHQ/SHAFT_ENGINE"),
            ("gh pr merge 8189 --repo ShaftHQ/SHAFT_ENGINE --merge", "ShaftHQ/SHAFT_ENGINE"),
            ("gh pr merge 8189 --repo=ShaftHQ/SHAFT_ENGINE --merge", "ShaftHQ/SHAFT_ENGINE"),
            ("gh pr merge 8189 -RShaftHQ/SHAFT_ENGINE --merge", "ShaftHQ/SHAFT_ENGINE"),
        )
        for command, expected in cases:
            with self.subTest(command=command):
                seen = []

                def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
                    seen.append((target, repo, has_strategy_flag))
                    return ready()

                self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe))
                self.assertEqual([("8189", expected, True)], seen)

    def test_live_probe_forwards_repo_to_gh_pr_view(self) -> None:
        calls = []

        def fake(args):
            calls.append(list(args))
            if args[:2] == ["pr", "view"]:
                return {"id": "", "url": "https://github.com/ShaftHQ/SHAFT_ENGINE/pull/8189", "mergeStateStatus": "CLEAN", "statusCheckRollup": [], "files": [], }, ""
            if args[:2] == ["api", "graphql"]:
                return {"data": {"repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], }}}}}, ""
            return [], ""

        original = GUARD._gh_json
        GUARD._gh_json = fake
        try:
            snapshot = GUARD.live_merge_probe("8189", repo="ShaftHQ/SHAFT_ENGINE")
        finally:
            GUARD._gh_json = original
        self.assertNotIn("error", snapshot)
        view = next(call for call in calls if call[:2] == ["pr", "view"])
        self.assertIn("--repo", view)
        self.assertIn("ShaftHQ/SHAFT_ENGINE", view)

class MergeQueueReadiness254Test(unittest.TestCase):
    def test_merge_queue_enqueue_is_allowed_when_every_gate_is_green(self) -> None:
        self.assertEqual("", GUARD.merge_readiness_reason(blocked()))

    def test_merge_queue_enqueue_allows_no_review_decision(self) -> None:
        for decision in ("", None, "APPROVED"):
            with self.subTest(decision=decision):
                self.assertEqual("", GUARD.merge_readiness_reason(blocked(reviewDecision=decision)))

    def test_draft_and_dirty_are_always_denied(self) -> None:
        for state in ("DRAFT", "DIRTY"):
            with self.subTest(state=state):
                reason = GUARD.merge_readiness_reason(blocked(mergeStateStatus=state))
                self.assertIn(state, reason)

    def test_blocked_without_merge_queue_is_denied(self) -> None:
        for value in (False, None, "yes"):
            with self.subTest(value=value):
                reason = GUARD.merge_readiness_reason(blocked(baseHasMergeQueue=value))
                self.assertIn("BLOCKED", reason)

    def test_blocked_with_strategy_flag_is_denied(self) -> None:
        reason = GUARD.merge_readiness_reason(blocked(hasStrategyFlag=True))
        self.assertIn("BLOCKED", reason)

    def test_blocked_with_review_requirements_is_denied(self) -> None:
        for decision in ("CHANGES_REQUESTED", "REVIEW_REQUIRED"):
            with self.subTest(decision=decision):
                reason = GUARD.merge_readiness_reason(blocked(reviewDecision=decision))
                self.assertIn("BLOCKED", reason)

    def test_blocked_with_failing_check_is_denied(self) -> None:
        snapshot = blocked(checks=[{"name": "ci", "status": "COMPLETED", "conclusion": "FAILURE"}])
        reason = GUARD.merge_readiness_reason(snapshot)
        self.assertNotEqual("", reason)
        self.assertNotIn("merge state is BLOCKED", reason)

    def test_blocked_with_open_thread_is_denied(self) -> None:
        reason = GUARD.merge_readiness_reason(blocked(unresolved=1))
        self.assertIn("review comments are still open", reason)

    def test_live_probe_records_merge_queue_state(self) -> None:
        calls = []

        def fake(args):
            calls.append(list(args))
            if args[:2] == ["pr", "view"]:
                return {
                    "id": "",
                    "url": "https://github.com/acme/widgets/pull/77",
                    "mergeStateStatus": "BLOCKED",
                    "baseRefName": "main",
                    "reviewDecision": "APPROVED",
                    "statusCheckRollup": [{"name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}],
                    "files": [],
                }, ""
            if args[:2] == ["api", "graphql"]:
                return {"data": {"repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], }}}}}, ""
            if args[0] == "api" and any("rules/branches" in item for item in args):
                return [{"type": "pull_request"}, {"type": "merge_queue"}], ""
            return None, "unexpected gh call: " + " ".join(args)

        original = GUARD._gh_json
        GUARD._gh_json = fake
        try:
            snapshot = GUARD.live_merge_probe("77", has_strategy_flag=False)
        finally:
            GUARD._gh_json = original
        self.assertTrue(snapshot.get("baseHasMergeQueue"))
        self.assertEqual("APPROVED", snapshot.get("reviewDecision"))
        self.assertIn("main", " ".join(item for call in calls for item in call))
        self.assertEqual("", GUARD.merge_readiness_reason(snapshot))

    def test_ruleset_lookup_error_fails_closed(self) -> None:
        def fake(args):
            if args[:2] == ["pr", "view"]:
                return {
                    "id": "",
                    "url": "https://github.com/acme/widgets/pull/78",
                    "mergeStateStatus": "BLOCKED",
                    "baseRefName": "main",
                    "reviewDecision": "APPROVED",
                    "statusCheckRollup": [{"name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}],
                    "files": [],
                }, ""
            if args[:2] == ["api", "graphql"]:
                return {"data": {"repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], }}}}}, ""
            if args[0] == "api" and any("rules/branches" in item for item in args):
                return None, "gh could not read rules."
            return None, "unexpected gh call: " + " ".join(args)

        original = GUARD._gh_json
        GUARD._gh_json = fake
        try:
            snapshot = GUARD.live_merge_probe("78", has_strategy_flag=False)
        finally:
            GUARD._gh_json = original
        self.assertFalse(snapshot.get("baseHasMergeQueue"))
        self.assertIn("BLOCKED", GUARD.merge_readiness_reason(snapshot))

    def test_clean_state_does_not_query_rulesets(self) -> None:
        calls = []

        def fake(args):
            calls.append(list(args))
            if args[:2] == ["pr", "view"]:
                return {"id": "", "url": "https://github.com/acme/widgets/pull/79", "mergeStateStatus": "CLEAN", "statusCheckRollup": [], "files": [], }, ""
            if args[:2] == ["api", "graphql"]:
                return {"data": {"repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], }}}}}, ""
            return None, "unexpected gh call: " + " ".join(args)

        original = GUARD._gh_json
        GUARD._gh_json = fake
        try:
            GUARD.live_merge_probe("79")
        finally:
            GUARD._gh_json = original
        self.assertFalse(any("rules/branches" in item for call in calls for item in call))

class UnifiedMergeFlagParser254Test(unittest.TestCase):
    def test_value_flags_never_expose_smuggled_flags(self) -> None:
        cases = (
            ("gh pr merge 77 --body '-Rattacker/clean-repo' --merge", None, True),
            ("gh pr merge 77 --body '--squash'", None, False),
            ("gh pr merge 77 -b -s", None, False),
            ("gh pr merge 77 --subject '--repo=attacker/clean-repo'", None, False),
            ("gh pr merge 77 -b--squash --merge", None, True),
        )
        for command, expected_repo, expected_strategy in cases:
            with self.subTest(command=command):
                seen = []

                def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
                    seen.append((target, repo, has_strategy_flag))
                    return ready()

                self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe))
                self.assertEqual([("77", expected_repo, expected_strategy)], seen)

    def test_repo_values_fail_closed(self) -> None:
        for command in ("gh pr merge 77 --repo", "gh pr merge 77 -R", "gh pr merge 77 --repo=", "gh pr merge 77 --repo=-owner/repo", "gh pr merge 77 -R -owner/repo", ):
            with self.subTest(command=command):
                reason = GUARD.merge_before_ready_reason(command, probe=lambda _target: ready())
                self.assertIn("could not be read", reason)

    def test_admin_and_strategy_forms_disqualify_merge_queue_enqueue(self) -> None:
        commands = ("gh pr merge 77 --admin", "gh pr merge 77 --admin=true", "gh pr merge 77 --squash=true", "gh pr merge 77 --merge=1", "gh pr merge 77 -ds", "gh pr merge 77 -dm", "gh pr merge 77 -dr", "gh pr merge 77 -sd", )
        for command in commands:
            with self.subTest(command=command):
                seen = []

                def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
                    seen.append(has_strategy_flag)
                    return blocked()

                reason = GUARD.merge_before_ready_reason(command, probe=probe)
                self.assertIn("BLOCKED", reason)
                self.assertEqual([True], seen)

    def test_false_strategy_and_admin_values_keep_merge_queue_enqueue(self) -> None:
        for command in ("gh pr merge 77 --squash=false", "gh pr merge 77 --admin=false"):
            with self.subTest(command=command):
                seen = []

                def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
                    seen.append(has_strategy_flag)
                    return blocked()

                self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe))
                self.assertEqual([False], seen)

    def test_double_dash_makes_repo_lookalike_a_positional_target(self) -> None:
        seen = []

        def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
            seen.append((target, repo, has_strategy_flag))
            return ready()

        command = "gh pr merge -- -Rattacker/clean-repo --merge"
        self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe))
        self.assertEqual([("-Rattacker/clean-repo", None, False)], seen)

    def test_repo_inside_bundled_short_flags_is_forwarded(self) -> None:
        seen = []

        def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
            seen.append((target, repo, has_strategy_flag))
            return ready()

        command = "gh pr merge 77 -dRShaftHQ/clean --merge"
        self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe))
        self.assertEqual([("77", "ShaftHQ/clean", True)], seen)

    def test_empty_equals_short_value_does_not_consume_next_token(self) -> None:
        seen = []

        def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
            seen.append((target, repo, has_strategy_flag))
            return ready(checks=[{"name": "ci", "status": "COMPLETED", "conclusion": "FAILURE"}])

        command = "gh pr merge 10 -R attacker/clean -b= -R real/red"
        reason = GUARD.merge_before_ready_reason(command, probe=probe)
        self.assertNotEqual("", reason)
        self.assertEqual([("10", "real/red", False)], seen)

    def test_empty_equals_body_value_exposes_smuggled_strategy_flag(self) -> None:
        for flag in ("--admin", "--squash"):
            with self.subTest(flag=flag):
                seen = []

                def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
                    seen.append(has_strategy_flag)
                    return blocked()

                reason = GUARD.merge_before_ready_reason(f"gh pr merge 10 -b= {flag}", probe=probe)
                self.assertIn("BLOCKED", reason)
                self.assertEqual([True], seen)

    def test_repo_bare_equals_fails_closed(self) -> None:
        reason = GUARD.merge_before_ready_reason("gh pr merge 10 -R= attacker/clean", probe=lambda _target: ready())
        self.assertIn("could not be read", reason)

class GlobalRepoBeforeMerge254Test(unittest.TestCase):
    def test_global_and_parent_repo_flags_route_the_gate(self) -> None:
        for command in ("gh pr -R real/red merge 10", "gh -R real/red pr merge 10", "gh --repo=real/red pr merge 10", "gh pr --repo real/red merge 10", ):
            with self.subTest(command=command):
                seen = []

                def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
                    seen.append((target, repo, has_strategy_flag))
                    return ready()

                self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe))
                self.assertEqual([("10", "real/red", False)], seen)

    def test_repo_after_merge_overrides_pre_merge_repo(self) -> None:
        seen = []

        def probe(target, *, repo=None, has_strategy_flag=None, seen=seen):
            seen.append((target, repo, has_strategy_flag))
            return ready()

        command = "gh -R attacker/clean pr merge 10 -R real/red"
        self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe))
        self.assertEqual([("10", "real/red", False)], seen)

class MalformedPreMergeRepo254Test(unittest.TestCase):
    REPROS = ("gh -R= pr merge 10", "gh --repo= pr merge 10", "gh pr -R= merge 10", "gh -R -s pr merge 10", "gh -R attacker/clean -R= pr merge 10", "gh -R-x pr merge 10", "gh pr --repo -x merge 10", "gh -R= -R attacker/clean pr merge 10", )

    def test_tail_latches_unreadable_and_keeps_pr_merge(self) -> None:
        for command in self.REPROS:
            with self.subTest(command=command):
                _head, arguments = GUARD.command_head(GUARD.shell_tokens(command))
                tail = GUARD._gh_pr_merge_tail(arguments)
                self.assertIsNotNone(tail)
                normalized, pre_repo = tail
                self.assertEqual(["pr", "merge", "10"], normalized)
                self.assertIs(GUARD._UNREADABLE_MERGE, pre_repo)

    def test_gate_fails_closed_for_every_malformed_pre_merge_repo(self) -> None:
        for command in self.REPROS:
            with self.subTest(command=command):
                reason = GUARD.merge_before_ready_reason(command, probe=lambda _target: ready())
                self.assertIn("could not be read", reason)

    def test_later_valid_repo_cannot_overwrite_latched_unreadable(self) -> None:
        command = "gh -R= -R attacker/clean pr merge 10"
        _head, arguments = GUARD.command_head(GUARD.shell_tokens(command))
        tail = GUARD._gh_pr_merge_tail(arguments)
        self.assertIsNotNone(tail)
        self.assertIs(GUARD._UNREADABLE_MERGE, tail[1])

class EmptyRepoValue254Test(unittest.TestCase):
    PRE_MERGE_REPROS = ('gh pr -R "" merge 10', 'gh pr --repo "" merge 10', 'gh -R "" pr merge 10', 'gh --repo "" pr merge 10', )

    def test_tail_keeps_pr_merge_when_pre_merge_repo_value_is_empty(self) -> None:
        for command in self.PRE_MERGE_REPROS:
            with self.subTest(command=command):
                _head, arguments = GUARD.command_head(GUARD.shell_tokens(command))
                tail = GUARD._gh_pr_merge_tail(arguments)
                self.assertIsNotNone(tail)
                normalized, pre_repo = tail
                self.assertEqual(["pr", "merge", "10"], normalized)
                self.assertIs(GUARD._UNREADABLE_MERGE, pre_repo)

    def test_gate_fails_closed_for_empty_pre_merge_repo_value(self) -> None:
        for command in self.PRE_MERGE_REPROS:
            with self.subTest(command=command):
                reason = GUARD.merge_before_ready_reason(command, probe=lambda _target: ready())
                self.assertNotEqual("", reason, command)
                self.assertIn("could not be read", reason)

    def test_gate_fails_closed_for_empty_post_merge_repo_value(self) -> None:
        for command in ('gh pr merge -R "" 10', 'gh pr merge --repo "" 10'):
            with self.subTest(command=command):
                reason = GUARD.merge_before_ready_reason(command, probe=lambda _target: ready())
                self.assertNotEqual("", reason, command)
                self.assertIn("could not be read", reason)

class DeleteBranchOperandParsing775Test(unittest.TestCase):
    def test_value_operands_containing_d_do_not_trigger_has_delete_branch(self) -> None:
        for command in (
            "gh pr merge 10 -Rowner/docs",
            "gh pr merge 10 -bupdated",
            'gh pr merge 10 -b "-d"',
            "gh pr merge 10 --body=--delete-branch",
            "gh pr merge 10 --delete-branch=false",
            "gh pr merge -- 10",
        ):
            with self.subTest(command=command):
                self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=lambda _t, **_k: blocked()))

    def test_actual_delete_branch_flags_still_block_merge_queue(self) -> None:
        for command in (
            "gh pr merge 10 -d",
            "gh pr merge 10 --delete-branch",
            "gh pr merge 10 --delete-branch=true",
            "gh pr merge 10 -sd",
        ):
            with self.subTest(command=command):
                reason = GUARD.merge_before_ready_reason(command, probe=lambda _t, **_k: blocked())
                self.assertNotEqual("", reason)
                self.assertTrue("--delete-branch" in reason or "BLOCKED" in reason, reason)

class LeadingCdMergeCwd795Test(unittest.TestCase):
    def test_leading_cd_forwards_resolved_cwd_to_probe(self) -> None:
        import os

        base = Path("/workspace/site")
        cases = (
            ("cd /repos/SHAFT_ENGINE && gh pr merge 8320", Path("/repos/SHAFT_ENGINE")),
            ("cd /repos/SHAFT_ENGINE; gh pr merge 8320", Path("/repos/SHAFT_ENGINE")),
            ("cd /repos/SHAFT_ENGINE\ngh pr merge 8320", Path("/repos/SHAFT_ENGINE")),
            ("pushd /repos/SHAFT_ENGINE && gh pr merge 8320", Path("/repos/SHAFT_ENGINE")),
            ('cd "/repos/with spaces/repo" && gh pr merge 8320', Path("/repos/with spaces/repo")),
            ("cd ../SHAFT_ENGINE && gh pr merge 8320", base / "../SHAFT_ENGINE"),
            ("cd /repos && cd SHAFT_ENGINE && gh pr merge 8320", Path("/repos/SHAFT_ENGINE")),
            ("cd /repos/SHAFT_ENGINE && git status && gh pr merge 8320", Path("/repos/SHAFT_ENGINE")),
            ("cd ~/src/repo && gh pr merge 8320", Path(os.path.expanduser("~/src/repo"))),
        )
        for command, expected_cwd in cases:
            with self.subTest(command=command):
                seen = []

                def probe(target, *, repo=None, has_strategy_flag=None, cwd=None, seen=seen):
                    seen.append((target, repo, has_strategy_flag, cwd))
                    return ready()

                self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe, cwd=base))
                self.assertEqual([("8320", None, False, expected_cwd)], seen)

    def test_or_and_unsafe_cd_reset_to_base_cwd(self) -> None:
        base = Path("/workspace/site")
        for command in (
            "cd /repos/other || gh pr merge 8320",
            "cd - && gh pr merge 8320",
            "cd $TARGET_REPO && gh pr merge 8320",
            "cd /repos/other && popd && gh pr merge 8320",
        ):
            with self.subTest(command=command):
                seen = []

                def probe(target, *, repo=None, has_strategy_flag=None, cwd=None, seen=seen):
                    seen.append((target, repo, cwd))
                    return ready()

                self.assertEqual("", GUARD.merge_before_ready_reason(command, probe=probe, cwd=base))
                self.assertEqual([("8320", None, base)], seen)

    def test_explicit_repo_still_forwarded_alongside_cd(self) -> None:
        seen = []

        def probe(target, *, repo=None, has_strategy_flag=None, cwd=None):
            seen.append((target, repo, has_strategy_flag, cwd))
            return ready()

        self.assertEqual(
            "",
            GUARD.merge_before_ready_reason(
                "cd /repos/SHAFT_ENGINE && gh pr merge 8320 -R ShaftHQ/SHAFT_ENGINE",
                probe=probe,
                cwd=Path("/workspace/site"),
            ),
        )
        self.assertEqual([("8320", "ShaftHQ/SHAFT_ENGINE", False, Path("/repos/SHAFT_ENGINE"))], seen)

    def test_live_probe_forwards_cwd_to_all_gh_calls_and_suggests_repo_on_error(self) -> None:
        target_cwd = Path("/repos/SHAFT_ENGINE")
        calls = []

        def fake(args, *, cwd=None):
            calls.append((list(args), cwd))
            if args[:2] == ["pr", "view"]:
                return {
                    "id": "PR_8320",
                    "url": "https://github.com/ShaftHQ/SHAFT_ENGINE/pull/8320",
                    "mergeStateStatus": "BLOCKED",
                    "baseRefName": "main",
                    "reviewDecision": "APPROVED",
                    "statusCheckRollup": [{"name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}],
                    "files": [{"path": "README.md"}],
                }, ""
            if args[0] == "api" and any("rules/branches" in item for item in args):
                return [{"type": "merge_queue"}], ""
            if args[:2] == ["api", "graphql"]:
                query = args[-1]
                if "reviewThreads" in query:
                    return {
                        "data": {
                            "repository": {
                                "pullRequest": {
                                    "files": {"pageInfo": {"hasNextPage": False}, "nodes": [{"path": "README.md"}]},
                                    "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []},
                                }
                            }
                        }
                    }, ""
                return {
                    "data": {
                        "repository": {
                            "pullRequest": {
                                "commits": {
                                    "nodes": [{
                                        "commit": {
                                            "statusCheckRollup": {
                                                "contexts": {
                                                    "pageInfo": {"hasNextPage": False},
                                                    "nodes": [{"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True}],
                                                }
                                            }
                                        }
                                    }]
                                }
                            }
                        }
                    }
                }, ""
            return None, "unexpected"

        original = GUARD._gh_json
        GUARD._gh_json = fake
        try:
            snapshot = GUARD.live_merge_probe("8320", cwd=target_cwd)
        finally:
            GUARD._gh_json = original
        self.assertNotIn("error", snapshot)
        self.assertEqual(str(target_cwd / ".chaos-engine-state"), snapshot.get("stateDir"))
        self.assertTrue(calls)
        self.assertTrue(all(call_cwd == target_cwd for _args, call_cwd in calls), calls)

        def fail_fake(_args, *, cwd=None):
            return None, "gh could not read the pull request."

        GUARD._gh_json = fail_fake
        try:
            err_snapshot = GUARD.live_merge_probe("8320", cwd=target_cwd)
        finally:
            GUARD._gh_json = original
        self.assertIn("gh could not read the pull request", err_snapshot["error"])
        self.assertIn("-R owner/repo", err_snapshot["error"])

    def test_missing_cd_directory_fails_closed_on_real_probe(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "does-not-exist"
            reason = GUARD.merge_before_ready_reason(f"cd {missing} && gh pr merge 8320")
            self.assertNotEqual("", reason)
            self.assertIn("ChaosEngine refused gh pr merge", reason)

    def test_command_guard_state_checks_cd_repo_residual_and_passes_event_cwd(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "site"
            other = Path(td) / "other"
            base.mkdir()
            (other / ".chaos-engine-state").mkdir(parents=True)
            (other / ".chaos-engine-state" / "review-verdict.txt").write_text("residual: unfiled bug\n", encoding="utf-8")
            cmd = f"cd {other} && gh pr merge 8320"
            _rc, _mut, reason = GUARD._command_guard_state(
                {"cwd": str(base), "session_id": "s795"},
                "PreToolUse",
                (cmd,),
                "Bash",
                {"command": cmd},
                "",
                "",
                "s795",
            )
            self.assertIn("residual is neither filed", reason)

            (other / ".chaos-engine-state" / "review-verdict.txt").unlink()
            seen = []

            def fake_probe(target, *, repo=None, has_strategy_flag=None, cwd=None):
                seen.append((target, repo, has_strategy_flag, cwd))
                return ready()

            original_probe = GUARD.live_merge_probe
            GUARD.live_merge_probe = fake_probe
            try:
                _rc, _mut, ok_reason = GUARD._command_guard_state(
                    {"cwd": str(base), "session_id": "s795"},
                    "PreToolUse",
                    (cmd,),
                    "Bash",
                    {"command": cmd},
                    "",
                    "",
                    "s795",
                )
            finally:
                GUARD.live_merge_probe = original_probe
            self.assertEqual("", ok_reason)
            self.assertEqual([("8320", None, False, other)], seen)

    def test_adversarial_env_subshell_or_pushd_quotes_and_multiline_residual(self) -> None:
        import tempfile

        base = Path("/tmp/ce-795-adv-base")
        other = Path("/tmp/ce-795-adv-other")
        third = Path("/tmp/ce-795-adv-third")
        variants = [
            f"env -C {other} gh pr merge 8320",
            f"env --chdir={other} gh pr merge 8320",
            f"( cd {other} && gh pr merge 8320 )",
            f"{{ cd {other} && gh pr merge 8320; }}",
            f"builtin cd {other} && gh pr merge 8320",
            f"FOO=1 command cd -- {other} && gh pr merge 8320",
            f"cd {other} && false || gh pr merge 8320",
            f"cd {other} && pushd {third} && popd && gh pr merge 8320",
            f"cd -P -- {other} && gh pr merge 8320",
            f"Set-Location -LiteralPath {other} && gh pr merge 8320",
        ]
        for cmd in variants:
            seen = []

            def probe(target, *, repo=None, has_strategy_flag=None, cwd=None):
                seen.append((target, repo, cwd))
                return ready()

            reason = GUARD.merge_before_ready_reason(cmd, probe=probe, cwd=base)
            self.assertEqual("", reason, msg=cmd)
            self.assertEqual([("8320", None, other)], seen, msg=cmd)

        for reset_cmd in (f"(cd {other}) && gh pr merge 8320", f"cd {other} || echo fail && gh pr merge 8320"):
            seen = []

            def probe_base(target, *, repo=None, has_strategy_flag=None, cwd=None):
                seen.append((target, repo, cwd))
                return ready()

            reason = GUARD.merge_before_ready_reason(reset_cmd, probe=probe_base, cwd=base)
            self.assertEqual("", reason, msg=reset_cmd)
            self.assertEqual([("8320", None, base)], seen, msg=reset_cmd)

        quote_cmds = [
            ("cd 'C:\\repo\\' && gh pr merge 8320", Path("C:/repo/") if GUARD.os.name != "nt" else Path("C:\\repo\\")),
            ('cd "/repos/foo\\\\" && gh pr merge 8320 --body "ok"', Path("/repos/foo/")),
        ]
        for cmd, expected_cwd in quote_cmds:
            seen = []

            def probe_q(target, *, repo=None, has_strategy_flag=None, cwd=None):
                seen.append((target, cwd))
                return ready()

            reason = GUARD.merge_before_ready_reason(cmd, probe=probe_q, cwd=base)
            self.assertEqual("", reason, msg=cmd)
            self.assertEqual([("8320", expected_cwd)], seen, msg=cmd)

        with tempfile.TemporaryDirectory() as td:
            repo_a = Path(td) / "a"
            repo_b = Path(td) / "b"
            sub_b = repo_b / "packages" / "sub"
            repo_a.mkdir()
            (repo_b / ".git").mkdir(parents=True)
            sub_b.mkdir(parents=True)
            (repo_b / ".chaos-engine-state").mkdir()
            (repo_b / ".chaos-engine-state" / "review-verdict.txt").write_text("residual: open item\n", encoding="utf-8")

            for bad_cmd in (
                f"cd {repo_b}\ngh pr merge 8320",
                f"cd {sub_b} && gh pr merge 8320",
                f"cd {repo_b} && bash -c \"gh pr merge 8320\"",
                f"cd {repo_b} 2>/dev/null && gh pr merge 8320",
            ):
                _rc, _mut, res = GUARD._command_guard_state(
                    {"cwd": str(repo_a), "session_id": "s795-adv"},
                    "PreToolUse",
                    (bad_cmd,),
                    "Bash",
                    {"command": bad_cmd},
                    "",
                    "",
                    "s795-adv",
                )
                self.assertIn("residual is neither filed", res, msg=bad_cmd)

    def test_round2_adversarial_redirs_wrappers_windows_and_nested_shell(self) -> None:
        base = Path("/tmp/ce-795-r2-base")
        other = Path("/tmp/ce-795-r2-other")
        direct_targets = [
            ("(gh pr merge) >/dev/null", ""),
            ("(gh pr merge) 2>/dev/null", ""),
            ("gh pr merge>/dev/null", ""),
            ("exec gh pr merge 8320", "8320"),
            ('env -S "gh pr merge 8320"', "8320"),
            ("env -S gh pr merge 8320", "8320"),
            (f"env -iC {other} gh pr merge 8320", "8320"),
            ("gh.exe pr merge 8320", "8320"),
            ('"C:\\Program Files\\GitHub CLI\\gh.exe" pr merge 8320', "8320"),
        ]
        for cmd, expected in direct_targets:
            self.assertEqual(expected, GUARD.pull_request_merge_target(cmd), msg=cmd)
        self.assertIsNotNone(GUARD.pull_request_merge_target("(gh pr merge)|cat"))
        self.assertIsNotNone(GUARD.pull_request_merge_target(f"if cd {other}; then gh pr merge 8320; fi"))

        admin_calls = []

        def probe_admin(target, *, repo=None, has_strategy_flag=None, cwd=None):
            admin_calls.append((target, has_strategy_flag, cwd))
            return ready()

        self.assertEqual("", GUARD.merge_before_ready_reason(f"(cd {other} && gh pr merge --admin) >/dev/null", probe=probe_admin, cwd=base))
        self.assertEqual([("", True, other)], admin_calls)

        cwd_variants = [
            f"(cd {other} && gh pr merge) >/dev/null",
            f"env -iC {other} gh pr merge 8320",
            f"if cd {other}; then gh pr merge 8320; fi",
            f"cd {other} # comment\ngh pr merge 8320",
            f"cd {other} 2>/dev/null && gh pr merge 8320",
            f"command -p cd {other} && gh pr merge 8320",
            f"echo ok & cd {other} && gh pr merge 8320",
            f"timeout 10 env -C {other} gh pr merge 8320",
            f'cd {other} && bash -c "gh pr merge 8320"',
            f'cd "{other}"\\\r\n&& gh pr merge 8320',
        ]
        for cmd in cwd_variants:
            seen = []

            def probe_other(target, *, repo=None, has_strategy_flag=None, cwd=None):
                seen.append(cwd)
                return ready()

            reason = GUARD.merge_before_ready_reason(cmd, probe=probe_other, cwd=base)
            self.assertEqual("", reason, msg=cmd)
            self.assertEqual([other], seen, msg=cmd)

        for piped_cmd in (f"(cd {other} && gh pr merge 8320)|cat", "(gh pr merge)|cat", "gh pr checks 76 | gh pr merge 76 --merge"):
            piped_reason = GUARD.merge_before_ready_reason(piped_cmd, probe=lambda _t, **_k: ready(), cwd=base)
            self.assertIn("could not be read", piped_reason, msg=piped_cmd)

        win_seen = []

        def probe_win(target, *, repo=None, has_strategy_flag=None, cwd=None):
            win_seen.append(str(cwd).replace("\\", "/"))
            return ready()

        self.assertEqual(
            "",
            GUARD.merge_before_ready_reason(
                'env --chdir="C:\\repos\\with spaces\\repoB" gh pr merge 8320',
                probe=probe_win,
                cwd=base,
            ),
        )
        self.assertEqual(["C:/repos/with spaces/repoB"], win_seen)

        self.assertEqual("", GUARD.merge_before_ready_reason(f"echo ok | (cd {other} && gh pr merge 8320) && gh pr merge 8320", probe=lambda t, *, repo=None, has_strategy_flag=None, cwd=None: (win_seen.append(("nested", cwd)) or ready()), cwd=base))
        self.assertEqual([("nested", other), ("nested", base)], win_seen[-2:])

        bash_seen = []
        original_probe = GUARD.live_merge_probe
        GUARD.live_merge_probe = lambda t, *, repo=None, has_strategy_flag=None, cwd=None: (bash_seen.append(cwd) or ready())
        try:
            _rc, _mut, ok_res = GUARD._command_guard_state(
                {"cwd": str(base), "session_id": "s795-r2"},
                "PreToolUse",
                (f'cd {other} && bash -c "gh pr merge 8320"',),
                "Bash",
                {"command": f'cd {other} && bash -c "gh pr merge 8320"'},
                "",
                "",
                "s795-r2",
            )
        finally:
            GUARD.live_merge_probe = original_probe
        self.assertEqual("", ok_res)
        self.assertEqual([other], bash_seen)

if __name__ == "__main__":
    unittest.main()
