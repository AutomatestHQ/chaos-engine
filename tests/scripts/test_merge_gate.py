"""gh pr merge waits for successful checks and resolved review threads."""

from __future__ import annotations

import importlib.util
import io
import json as _json
import os
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, hooks_root, references_root, skills_root  # noqa: E402
ensure_import_path(ROOT)

def _module_text(path: Path) -> str:
    parts = path.parent / f"{path.stem}_parts"
    chunks = [path.read_text(encoding="utf-8")]
    if parts.is_dir():
        chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
    return "".join(chunks)




def load():
    spec = importlib.util.spec_from_file_location("ce_merge_gate", hooks_root(ROOT) / "guard.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def ready(**overrides):
    snapshot = {
        "checks": [{"name": "installer", "status": "COMPLETED", "conclusion": "SUCCESS"}, {"name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", }, ],
        "unresolved": 0,
        "hasNextPage": False,
        "mergeStateStatus": "CLEAN",
    }
    snapshot.update(overrides)
    return snapshot


class MergeGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guard = load()

    def reason(self, command, snapshot):
        return self.guard.merge_before_ready_reason(command, probe=lambda _target: snapshot)

    def test_in_progress_check_has_not_finished(self):
        snapshot = ready(checks=[{"name": "installer", "status": "IN_PROGRESS", "conclusion": ""}])
        self.assertIn("installer has not finished", self.reason("gh pr merge 76 --merge", snapshot))

    def test_failed_check_is_not_successful(self):
        snapshot = ready(checks=[{"name": "installer", "status": "COMPLETED", "conclusion": "FAILURE"}])
        self.assertIn("installer is not successful", self.reason("gh pr merge 76 --merge", snapshot))

    def test_empty_rollup_has_not_finished(self):
        self.assertIn("CI checks have not finished", self.reason("gh pr merge 76 --merge", ready(checks=[])), )

    def test_success_and_no_open_threads_allows_merge(self):
        self.assertEqual("", self.reason("gh pr merge 76 --merge", ready()))

    def test_unresolved_thread_blocks(self):
        self.assertIn("review comments are still open", self.reason("gh pr merge 76 --merge", ready(unresolved=1)), )

    def test_auto_does_not_bypass_a_pending_check(self):
        snapshot = ready(checks=[{"name": "installer", "status": "IN_PROGRESS", "conclusion": ""}])
        self.assertIn("has not finished", self.reason("gh pr merge 76 --merge --auto", snapshot))
        self.assertIn("has not finished", self.reason("gh pr merge --auto --merge 76", snapshot))

    def test_auto_is_allowed_once_the_head_is_ready(self):
        self.assertEqual("", self.reason("gh pr merge 76 --auto --merge", ready()))

    def test_non_merge_command_does_not_call_the_probe(self):
        def boom(_target):
            raise AssertionError("probe")

        self.assertEqual("", self.guard.merge_before_ready_reason("gh pr view 76", probe=boom))
        self.assertEqual("", self.guard.merge_before_ready_reason("echo gh pr merge 76", probe=boom))

    def test_draft_dirty_and_blocked_deny(self):
        for state in ("DRAFT", "DIRTY", "BLOCKED"):
            with self.subTest(state=state):
                self.assertIn(state, self.reason("gh pr merge 76 --merge", ready(mergeStateStatus=state)))

    def test_behind_alone_does_not_deny(self):
        self.assertEqual("", self.reason("gh pr merge 76 --merge", ready(mergeStateStatus="BEHIND")))

    def test_skipped_and_neutral_are_not_success(self):
        for conclusion in ("SKIPPED", "NEUTRAL"):
            with self.subTest(conclusion=conclusion):
                snapshot = ready(checks=[{"name": "installer", "status": "COMPLETED", "conclusion": conclusion}])
                self.assertIn("is not successful", self.reason("gh pr merge 76 --merge", snapshot))

    def test_status_context_success_allows_and_pending_denies(self):
        self.assertEqual("", self.reason("gh pr merge 76 --merge", ready(checks=[{"context": "ci", "state": "SUCCESS"}])), )
        self.assertIn("has not finished", self.reason("gh pr merge 76 --merge", ready(checks=[{"context": "ci", "state": "PENDING"}])), )

    def test_probe_exception_fails_closed(self):
        def boom(_target):
            raise RuntimeError("nope")

        reason = self.guard.merge_before_ready_reason("gh pr merge 76 --merge", probe=boom)
        self.assertIn("could not be read", reason)

    def test_missing_gh_fails_closed(self):
        self.assertIn("gh is missing", self.reason("gh pr merge 76 --merge", {"error": "gh is missing."}))

    def test_unread_thread_page_fails_closed(self):
        self.assertIn("did not fit", self.reason("gh pr merge 76 --merge", ready(hasNextPage=True)))

    def test_bool_unresolved_fails_closed(self):
        self.assertIn("could not be read", self.reason("gh pr merge 76 --merge", ready(unresolved=True)))

    def test_compound_merge_is_still_gated(self):
        self.assertIn("CI checks have not finished", self.reason("true && gh pr merge 76 --merge", ready(checks=[])), )

    def test_piped_merge_cannot_skip_the_gate(self):
        reason = self.guard.merge_before_ready_reason("gh pr checks 76 | gh pr merge 76 --merge", probe=lambda _target: ready(), )
        self.assertIn("could not be read", reason)

    def test_repo_flag_keeps_the_pull_request_number(self):
        seen = []

        def probe(target):
            seen.append(target)
            return ready()

        self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge --repo ShaftHQ/chaos-engine 76 --merge", probe=probe, ), )
        self.assertEqual(["76"], seen)

    def test_attached_repo_flag_keeps_the_pull_request_number(self):
        seen = []

        def probe(target):
            seen.append(target)
            return ready()

        self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge -R=ShaftHQ/chaos-engine 12 --merge", probe=probe, ), )
        self.assertEqual(["12"], seen)

    def test_merge_without_a_number_still_reads_the_current_pull_request(self):
        seen = []

        def probe(target):
            seen.append(target)
            return ready()

        self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge --merge", probe=probe))
        self.assertEqual([""], seen)

    def test_value_flag_without_a_value_fails_closed(self):
        reason = self.guard.merge_before_ready_reason("gh pr merge --repo", probe=lambda _target: ready())
        self.assertIn("could not be read", reason)

    def test_unparsed_merge_fails_closed(self):
        reason = self.guard.merge_before_ready_reason('gh pr merge 76 --body "unterminated', probe=lambda _target: ready(), )
        self.assertIn("could not be read", reason)

    def test_removing_the_success_check_would_fail_this_test(self):
        """A head whose only check is still running must not merge."""
        snapshot = ready(checks=[{"name": "installer", "status": "IN_PROGRESS", "conclusion": "SUCCESS"}])
        self.assertIn("has not finished", self.reason("gh pr merge 86 --merge --auto", snapshot))

    def test_guard_merge_instruction_uses_merge_and_the_required_set(self):
        text = _module_text(hooks_root(ROOT) / "guard.py")
        self.assertNotIn("every CI check", text)
        self.assertIn("gh pr merge --merge only", text)
        self.assertNotIn("Never squash", text)
        self.assertNotIn("gh pr merge --" + "squash", text)
        self.assertIn("outside the required set does not block", text)
        self.assertIn("when no check is marked required", text)
        self.assertIn("An unmarked skip blocks", text)
        self.assertIn("An empty check list is not success", text)

    def test_standard_text_keeps_sequential_reviews_and_forbids_early_merge(self):
        cycle = (references_root(ROOT) / "delivery-cycle.md").read_text(encoding="utf-8")
        skill = (skills_root(ROOT) / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8")
        planning = (references_root(ROOT) / "work-github-playbook.md").read_text(encoding="utf-8")
        self.assertIn("Do not run the two reviews in parallel", cycle)
        self.assertIn("Adversarial review 1", cycle)
        self.assertIn("adversarial review 2", cycle)
        self.assertIn("whichever of review 1 and CI returns first", cycle)
        self.assertNotIn("Reviews start only on a green head", cycle)
        self.assertNotIn("Review only after required checks are green", cycle)
        self.assertIn("does not start a third", cycle.casefold())
        self.assertIn("A pending check is not success", cycle)
        self.assertIn("Do not start both reviewers in one step", cycle)
        self.assertIn("review 1 with the self-accept push", skill)
        self.assertIn("hard-to-reverse: 2 sequential", skill)
        self.assertIn("A pending check is not success", skill)
        self.assertIn("gh pr merge --merge --auto", planning)
        self.assertIn("Do not run `gh pr merge --merge --auto`", planning)
        self.assertNotIn("gh pr merge --" + "squash", planning)
        self.assertNotIn("No squash", planning)
        self.assertNotIn("Merge with `gh pr merge --merge --auto` only", planning)

    def test_pre_tool_use_refuses_a_pending_merge(self):
        seen = []

        def probe(target):
            seen.append(target)
            return ready(checks=[{"name": "installer", "status": "IN_PROGRESS", "conclusion": ""}])

        self.guard.live_merge_probe = probe
        _receipt, _mutation, reason = self.guard._command_guard_state(
            {"hook_event_name": "PreToolUse", "cwd": str(ROOT), "session_id": "merge-gate-unit", "tool_name": "Bash", },
            "PreToolUse",
            ("gh pr merge 76 --auto --merge",),
            "Bash",
            {"command": "gh pr merge 76 --auto --merge"},
            "",
            "",
            "merge-gate-unit",
        )
        self.assertEqual(["76"], seen)
        self.assertIn("installer has not finished", reason)

    def test_quoted_body_separators_still_gate_the_merge(self):
        pending = ready(checks=[{"name": "installer", "status": "IN_PROGRESS", "conclusion": ""}])
        commands = ('gh pr merge 76 --merge --body "a && b"', "gh pr merge 76 --merge --body \"line1\nline2\"", "gh pr merge 76 --merge --body 'a; b'", )
        for command in commands:
            seen = []

            def probe(target, seen=seen):
                seen.append(target)
                return pending

            reason = self.guard.merge_before_ready_reason(command, probe=probe)
            with self.subTest(command=command):
                self.assertEqual(["76"], seen)
                self.assertIn("installer has not finished", reason)

    def test_recorded_403_blocks_before_the_merge_probe(self):
        calls = []

        def probe(target):
            calls.append(target)
            return ready()

        self.guard.live_merge_probe = probe
        with tempfile.TemporaryDirectory() as temporary:
            environment = {**os.environ, "TMPDIR": temporary, "TEMP": temporary}
            session = "merge-gate-403"
            with unittest.mock.patch.dict(os.environ, environment):
                posted = self.guard._run_event(
                    {
                        "hook_event_name": "PostToolUse",
                        "cwd": temporary,
                        "tool_name": "Bash",
                        "tool_input": {"command": "gh pr merge 99 --auto --merge"},
                        "tool_response": {"status": "error", "exit_code": 1, "stderr": ("GraphQL: Resource not accessible by integration " "(EnablePullRequestAutoMerge)\nHTTP 403\n"), },
                        "session_id": session,
                    },
                    "grok",
                )
                self.assertEqual(0, posted)
                captured = io.StringIO()
                with redirect_stdout(captured):
                    blocked = self.guard._run_event({"hook_event_name": "PreToolUse", "cwd": temporary, "tool_name": "Bash", "tool_input": {"command": "gh pr merge 99 --auto --merge"}, "session_id": session, }, "grok", )
            text = captured.getvalue().casefold()
            self.assertNotEqual(0, blocked)
            self.assertIn("403", text)
            self.assertIn("permission", text)
            self.assertEqual([], calls)

    def test_newline_in_the_body_still_takes_the_permission_denial(self):
        multiline = 'gh pr merge 99 --merge --body "hello\nworld" --auto'
        auto_value = 'gh pr merge 99 --merge --body "hello\nworld" --auto=true'
        self.assertIsNotNone(self.guard._AUTO_MERGE_ARM.search("gh pr merge 99 --auto --merge"))
        self.assertIsNone(self.guard._AUTO_MERGE_ARM.search(multiline))
        self.assertTrue(self.guard._command_is_github_write_permission_mutation(multiline))
        self.assertTrue(self.guard._command_is_github_write_permission_mutation(auto_value))
        calls = []

        def probe(target):
            calls.append(target)
            return ready()

        self.guard.live_merge_probe = probe
        with tempfile.TemporaryDirectory() as temporary:
            environment = {**os.environ, "TMPDIR": temporary, "TEMP": temporary}
            session = "merge-gate-403-newline-body"
            with unittest.mock.patch.dict(os.environ, environment):
                posted = self.guard._run_event(
                    {
                        "hook_event_name": "PostToolUse",
                        "cwd": temporary,
                        "tool_name": "Bash",
                        "tool_input": {"command": "gh pr merge 99 --auto --merge"},
                        "tool_response": {"status": "error", "exit_code": 1, "stderr": ("GraphQL: Resource not accessible by integration " "(EnablePullRequestAutoMerge)\nHTTP 403\n"), },
                        "session_id": session,
                    },
                    "grok",
                )
                self.assertEqual(0, posted)
                captured = io.StringIO()
                with redirect_stdout(captured):
                    blocked = self.guard._run_event({"hook_event_name": "PreToolUse", "cwd": temporary, "tool_name": "Bash", "tool_input": {"command": multiline}, "session_id": session, }, "grok", )
            text = captured.getvalue().casefold()
            self.assertNotEqual(0, blocked)
            self.assertIn("403", text)
            self.assertEqual([], calls)

    def test_backslash_continuation_still_hits_the_probe(self):
        pending = ready(checks=[{"name": "installer", "status": "IN_PROGRESS", "conclusion": ""}])
        commands = (("gh pr merge 99 --merge \\\n--auto", "99"), ('gh pr merge 76 --merge \\\n--body "long"', "76"), ("gh pr merge \\\n76 --merge", "76"), )
        for command, number in commands:
            seen = []

            def probe(target, seen=seen):
                seen.append(target)
                return pending

            reason = self.guard.merge_before_ready_reason(command, probe=probe)
            with self.subTest(command=command):
                self.assertEqual([number], seen)
                self.assertIn("installer has not finished", reason)
        self.assertEqual(["gh pr merge 99 --merge --auto"], self.guard._merge_command_statements("gh pr merge 99 --merge \\\n--auto"), )
        self.assertEqual(["echo \\\\", "gh pr merge 76 --merge"], self.guard._merge_command_statements("echo \\\\\ngh pr merge 76 --merge"), )
        self.assertEqual(['gh pr merge 76 --merge --body "a\nb"'], self.guard._merge_command_statements('gh pr merge 76 --merge --body "a\nb"'), )


def _required_green():
    return {"name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, }


class InstallerContractMergeGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guard = load()

    def test_installer_contract_paths_are_the_installer_surface(self):
        self.assertEqual(("install.py", "bootstrap.py", "runtime/dependencies.py", "install.sh", "install.ps1", ), self.guard._INSTALLER_CONTRACT_PATHS, )

    def test_failed_installer_cell_blocks_an_installer_diff(self):
        cell = {"name": "ubuntu-latest upgrade empty", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, }
        for files in (["runtime/dependencies.py"], ["./runtime/dependencies.py"], ["runtime\\dependencies.py"], ):
            with self.subTest(files=files):
                snapshot = ready(checks=[_required_green(), cell], files=files, mergeStateStatus="UNSTABLE", )
                reason = self.guard.merge_readiness_reason(snapshot)
                self.assertIn("installer-contract", reason)
                self.assertIn("ubuntu-latest upgrade empty", reason)
                self.assertNotIn("UNSTABLE", reason)

    def test_workflow_name_blocks_an_installer_diff(self):
        snapshot = ready(checks=[_required_green(), {"name": "build", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, }, ], files=["install.py"], )
        reason = self.guard.merge_readiness_reason(snapshot)
        self.assertIn("installer-contract", reason)
        self.assertIn("build", reason)

    def test_pending_and_cancelled_installer_checks_block_installer_diffs(self):
        pending = {"name": "macos-latest upgrade empty", "status": "IN_PROGRESS", "conclusion": "", "isRequired": False, }
        cancelled = {"name": "windows-latest fresh empty", "workflowName": "Installer-Contract", "status": "COMPLETED", "conclusion": "CANCELLED", "isRequired": False, }
        cases = ((["install.py"], pending), (["bootstrap.py"], pending), (["install.sh"], cancelled), (["install.ps1"], cancelled), ([{"path": "./install.py"}], pending), )
        for files, check in cases:
            with self.subTest(files=files, check=check["conclusion"] or check["status"]):
                snapshot = ready(checks=[_required_green(), check], files=files)
                reason = self.guard.merge_readiness_reason(snapshot)
                self.assertIn("installer-contract", reason)
                self.assertIn(check["name"], reason)

    def test_same_failed_cell_allows_a_docs_only_diff(self):
        snapshot = ready(
            checks=[_required_green(), {"name": "ubuntu-latest upgrade empty", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, }, ],
            files=["README.md"],
            mergeStateStatus="UNSTABLE",
        )
        self.assertEqual("", self.guard.merge_readiness_reason(snapshot))

    def test_skipped_installer_cell_on_a_docs_diff_stays_allowed(self):
        snapshot = ready(checks=[_required_green(), {"name": "ubuntu-latest fresh empty", "status": "COMPLETED", "conclusion": "SKIPPED", "isRequired": False, }, ], files=["docs/layout.md"], )
        self.assertEqual("", self.guard.merge_readiness_reason(snapshot))

    def test_non_installer_failure_still_does_not_block_an_installer_diff(self):
        snapshot = ready(checks=[_required_green(), {"name": "codecov", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, }, ], files=["install.py", "runtime/dependencies.py"], )
        self.assertEqual("", self.guard.merge_readiness_reason(snapshot))

    def test_empty_check_list_still_blocks(self):
        self.assertIn("CI checks have not finished", self.guard.merge_readiness_reason(ready(checks=[], files=["install.py"])), )
        self.assertIn("CI checks have not finished", self.guard.merge_readiness_reason(ready(checks=[])), )
        self.assertIn("CI checks have not finished", self.guard.merge_readiness_reason(ready(checks=[], repoHasWorkflows=True)), )

    def test_ci_less_repo_empty_rollup_clean_allows_merge_802(self):
        self.assertEqual("", self.guard.merge_readiness_reason(ready(checks=[], mergeStateStatus="CLEAN", repoHasWorkflows=False)))
        self.assertIn("BLOCKED", self.guard.merge_readiness_reason(ready(checks=[], mergeStateStatus="BLOCKED", repoHasWorkflows=False)))

    def test_rollup_preserves_workflow_name_and_probe_reads_files(self):
        checks = self.guard.checks_from_rollup_contexts([
            {"__typename": "CheckRun", "name": "ubuntu-latest upgrade empty", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, "checkSuite": {"workflowRun": {"workflow": {"name": "installer-contract"}}}, },
            {"__typename": "CheckRun", "name": "build", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, "workflowName": "offline", },
            {"__typename": "StatusContext", "context": "ci", "state": "SUCCESS", "isRequired": True},
        ])
        self.assertEqual("installer-contract", checks[0]["workflowName"])
        self.assertEqual("offline", checks[1]["workflowName"])
        self.assertNotIn("workflowName", checks[2])

        seen = []

        def fake(args):
            seen.append(list(args))
            if args[:2] == ["pr", "view"]:
                self.assertIn("files", args[args.index("--json") + 1])
                return {"id": "PR_abc", "url": "https://github.com/acme/widgets/pull/9", "mergeStateStatus": "UNSTABLE", "statusCheckRollup": [], "files": [{"path": "runtime/dependencies.py", "additions": 1, "deletions": 0}], }, ""
            query = args[-1]
            if "reviewThreads" in query:
                self.assertIn("files(first: 100)", query)
                return {"data": {"repository": {"pullRequest": {"files": {"nodes": [{"path": "ignored-by-view.py"}]}, "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], }, }}}}, ""
            self.assertIn("workflow { name }", query)
            self.assertIn("isRequired", query)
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
                                                "nodes": [{
                                                    "__typename": "CheckRun",
                                                    "name": "ubuntu-latest upgrade empty",
                                                    "status": "COMPLETED",
                                                    "conclusion": "FAILURE",
                                                    "isRequired": False,
                                                    "checkSuite": {"workflowRun": {"workflow": {"name": "installer-contract"}}},
                                                }],
                                            }
                                        }
                                    }
                                }]
                            }
                        }
                    }
                }
            }, ""

        self.guard._gh_json = fake
        snapshot = self.guard.live_merge_probe("9")
        self.assertIn("runtime/dependencies.py", snapshot["files"])
        self.assertEqual("installer-contract", snapshot["checks"][0]["workflowName"])
        reason = self.guard.merge_readiness_reason(snapshot)
        self.assertIn("installer-contract", reason)
        self.assertIn("ubuntu-latest upgrade empty", reason)
        self.assertTrue(seen)

    def test_skipped_installer_cell_on_installer_diff_stays_allowed(self):
        snapshot = ready(checks=[_required_green(), {"name": "ubuntu-latest fresh empty", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "SKIPPED", "isRequired": False, }, ], files=["install.py"], )
        self.assertEqual("", self.guard.merge_readiness_reason(snapshot))

    def test_incomplete_file_list_fails_closed_on_red_installer_contract(self):
        failed = {"name": "ubuntu-latest upgrade empty", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, }
        snapshot = ready(checks=[_required_green(), failed], files=["README.md"], filesComplete=False, )
        reason = self.guard.merge_readiness_reason(snapshot)
        self.assertIn("installer-contract", reason)
        self.assertIn("ubuntu-latest upgrade empty", reason)

    def test_live_probe_paginates_pr_files_beyond_100_and_blocks(self):
        def fake(args):
            if args[:2] == ["pr", "view"]:
                return {"id": "PR_big", "url": "https://github.com/acme/widgets/pull/201", "mergeStateStatus": "UNSTABLE", "statusCheckRollup": [], "files": [{"path": f"docs/file-{i}.md"} for i in range(100)], }, ""
            query = args[-1]
            if "reviewThreads" in query:
                return {
                    "data": {
                        "repository": {
                            "pullRequest": {
                                "files": {"pageInfo": {"hasNextPage": True, "endCursor": "CUR100"}, "nodes": [{"path": f"docs/file-{i}.md"} for i in range(100)], },
                                "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], },
                            }
                        }
                    }
                }, ""
            if 'after: "CUR100"' in query:
                return {"data": {"repository": {"pullRequest": {"files": {"pageInfo": {"hasNextPage": False, "endCursor": "CUR143"}, "nodes": [{"path": "runtime/dependencies.py"}], }}}}}, ""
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
                                                "nodes": [
                                                    {"__typename": "CheckRun", "name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, },
                                                    {
                                                        "__typename": "CheckRun",
                                                        "name": "windows-latest fresh shaft-dev",
                                                        "status": "COMPLETED",
                                                        "conclusion": "FAILURE",
                                                        "isRequired": False,
                                                        "checkSuite": {"workflowRun": {"workflow": {"name": "installer-contract"}}},
                                                    },
                                                ],
                                            }
                                        }
                                    }
                                }]
                            }
                        }
                    }
                }
            }, ""

        self.guard._gh_json = fake
        snapshot = self.guard.live_merge_probe("201")
        self.assertTrue(snapshot["filesComplete"])
        self.assertIn("runtime/dependencies.py", snapshot["files"])
        reason = self.guard.merge_readiness_reason(snapshot)
        self.assertIn("installer-contract", reason)
        self.assertIn("windows-latest fresh shaft-dev", reason)

    def test_live_probe_pagination_error_marks_files_incomplete_and_fails_closed(self):
        def fake(args):
            if args[:2] == ["pr", "view"]:
                return {"id": "PR_trunc", "url": "https://github.com/acme/widgets/pull/202", "mergeStateStatus": "UNSTABLE", "statusCheckRollup": [], "files": [{"path": f"docs/file-{i}.md"} for i in range(100)], }, ""
            query = args[-1]
            if "reviewThreads" in query:
                return {
                    "data": {
                        "repository": {
                            "pullRequest": {
                                "files": {"pageInfo": {"hasNextPage": True, "endCursor": "CUR100"}, "nodes": [{"path": f"docs/file-{i}.md"} for i in range(100)], },
                                "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], },
                            }
                        }
                    }
                }, ""
            if 'after: "CUR100"' in query:
                return None, "gh timed out."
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
                                                "nodes": [
                                                    {"__typename": "CheckRun", "name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, },
                                                    {"__typename": "CheckRun", "name": "ubuntu-latest upgrade empty", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, },
                                                ],
                                            }
                                        }
                                    }
                                }]
                            }
                        }
                    }
                }
            }, ""

        self.guard._gh_json = fake
        snapshot = self.guard.live_merge_probe("202")
        self.assertFalse(snapshot["filesComplete"])
        reason = self.guard.merge_readiness_reason(snapshot)
        self.assertIn("installer-contract", reason)
        self.assertIn("ubuntu-latest upgrade empty", reason)

    def test_live_probe_page2_missing_or_null_has_next_page_fails_closed(self):
        for page2_info in ({}, {"hasNextPage": None}):
            with self.subTest(page2_info=page2_info):
                def fake(args, page2_info=page2_info):
                    if args[:2] == ["pr", "view"]:
                        return {"id": "PR_p2", "url": "https://github.com/acme/widgets/pull/203", "mergeStateStatus": "UNSTABLE", "statusCheckRollup": [], "files": [{"path": f"docs/file-{i}.md"} for i in range(100)], }, ""
                    query = args[-1]
                    if "reviewThreads" in query:
                        return {
                            "data": {
                                "repository": {
                                    "pullRequest": {
                                        "files": {"pageInfo": {"hasNextPage": True, "endCursor": "CUR100"}, "nodes": [{"path": f"docs/file-{i}.md"} for i in range(100)], },
                                        "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], },
                                    }
                                }
                            }
                        }, ""
                    if 'after: "CUR100"' in query:
                        return {"data": {"repository": {"pullRequest": {"files": {"pageInfo": page2_info, "nodes": [{"path": f"docs/page2-{i}.md"} for i in range(100)], }}}}}, ""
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
                                                        "nodes": [
                                                            {"__typename": "CheckRun", "name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, },
                                                            {"__typename": "CheckRun", "name": "ubuntu-latest upgrade empty", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, },
                                                        ],
                                                    }
                                                }
                                            }
                                        }]
                                    }
                                }
                            }
                        }
                    }, ""

                self.guard._gh_json = fake
                snapshot = self.guard.live_merge_probe("203")
                self.assertFalse(snapshot["filesComplete"])
                reason = self.guard.merge_readiness_reason(snapshot)
                self.assertIn("installer-contract", reason)
                self.assertIn("ubuntu-latest upgrade empty", reason)

    def test_live_probe_empty_graphql_with_100_view_files_fails_closed(self):
        def fake(args):
            if args[:2] == ["pr", "view"]:
                return {"id": "PR_v100", "url": "https://github.com/acme/widgets/pull/204", "mergeStateStatus": "UNSTABLE", "statusCheckRollup": [], "files": [{"path": f"docs/file-{i}.md"} for i in range(100)], }, ""
            query = args[-1]
            if "reviewThreads" in query:
                return {"data": {"repository": {"pullRequest": {"files": {"pageInfo": {"hasNextPage": False}, "nodes": [], }, "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": [], }, }}}}, ""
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
                                                "nodes": [
                                                    {"__typename": "CheckRun", "name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, },
                                                    {"__typename": "CheckRun", "name": "ubuntu-latest upgrade empty", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": False, },
                                                ],
                                            }
                                        }
                                    }
                                }]
                            }
                        }
                    }
                }
            }, ""

        self.guard._gh_json = fake
        snapshot = self.guard.live_merge_probe("204")
        self.assertFalse(snapshot["filesComplete"])
        reason = self.guard.merge_readiness_reason(snapshot)
        self.assertIn("installer-contract", reason)
        self.assertIn("ubuntu-latest upgrade empty", reason)

    def test_cancelled_installer_contract_empty_steps_is_pending_rerun_first_then_runner_problem(self):
        first = ready(
            files=[{"path": "install.py"}],
            filesComplete=True,
            checks=[
                {"name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True},
                {"name": "ubuntu-latest fresh empty", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "CANCELLED", "isRequired": False, "steps": [], "runAttempt": 1, },
            ],
        )
        reason_first = self.guard.merge_readiness_reason(first)
        self.assertIn("runner reclaim", reason_first)
        self.assertIn("pending a rerun", reason_first)
        self.assertNotIn("is not successful", reason_first)

        second = ready(
            files=[{"path": "install.py"}],
            filesComplete=True,
            checks=[
                {"name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True},
                {"name": "ubuntu-latest fresh empty", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "CANCELLED", "isRequired": False, "steps": [], "runAttempt": 2, },
            ],
        )
        reason_second = self.guard.merge_readiness_reason(second)
        self.assertIn("runner problem", reason_second)
        self.assertIn("second empty-step cancel", reason_second)

    def test_cancelled_installer_contract_with_steps_or_other_workflow_stays_not_successful(self):
        with_steps = ready(
            files=[{"path": "install.py"}],
            filesComplete=True,
            checks=[
                {"name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True},
                {"name": "ubuntu-latest fresh empty", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "CANCELLED", "isRequired": False, "steps": [{"name": "Checkout", "conclusion": "cancelled"}], },
            ],
        )
        self.assertIn("is not successful", self.guard.merge_readiness_reason(with_steps))

        other_wf = ready(checks=[{"name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "CANCELLED", "steps": []}, ], )
        self.assertIn("is not successful", self.guard.merge_readiness_reason(other_wf))

    def test_cancelled_installer_contract_empty_steps_with_stepCount_zero(self):
        check = {"name": "ubuntu-latest fresh empty-count", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "CANCELLED", "stepCount": 0, }
        reason = self.guard.merge_readiness_reason(ready(files=[{"path": "install.py"}], checks=[check]))
        self.assertIn("runner reclaim", reason)
        self.assertIn("pending a rerun", reason)

    def test_cancelled_installer_contract_empty_steps_with_stepCount_positive_is_not_empty(self):
        check = {"name": "ubuntu-latest fresh empty-contradiction", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "CANCELLED", "steps": [], "stepCount": 3, }
        reason = self.guard.merge_readiness_reason(ready(files=[{"path": "install.py"}], checks=[check]))
        self.assertIn("is not successful", reason)

    def test_cancelled_installer_contract_missing_step_info_is_not_successful(self):
        check = {"name": "ubuntu-latest fresh no-step-info", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "CANCELLED", }
        reason = self.guard.merge_readiness_reason(ready(files=[{"path": "install.py"}], checks=[check]))
        self.assertIn("is not successful", reason)

    def test_issue_704_runner_reclaim_waiver_allows_2x_empty_step_cancel_only(self):
        reclaim = {"name": "windows-latest fresh empty", "workflowName": "installer-contract", "status": "COMPLETED", "conclusion": "CANCELLED", "isRequired": False, "steps": [], "emptyStepCancelCount": 2}
        waiver = {"kind": "runner-reclaim-waiver", "recordedBy": "owner", "ownerApproved": True, "reason": "2x reclaim", "prNumber": 704, "headRefOid": "deadbeef1234"}
        base_ok = {"name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True}
        no_waiver = ready(url="https://github.com/ShaftHQ/chaos-engine/pull/704", headRefOid="deadbeef1234", files=[{"path": "install.py"}], filesComplete=True, checks=[base_ok, reclaim])
        self.assertIn("runner problem, not a failed test", self.guard.merge_readiness_reason(no_waiver))
        self.assertEqual("", self.guard.merge_readiness_reason(dict(no_waiver, runnerReclaimWaiver=waiver)))
        exec_cancel = dict(reclaim, name="ubuntu-latest upgrade", steps=[{"name": "Install", "conclusion": "cancelled"}], emptyStepCancelCount=2)
        self.assertIn("is not successful", self.guard.merge_readiness_reason(dict(no_waiver, checks=[base_ok, reclaim, exec_cancel], runnerReclaimWaiver=waiver)))
        with tempfile.TemporaryDirectory() as tmp:
            import json as _json
            wf = Path(tmp) / "runner-reclaim-waiver.json"
            wf.write_text(_json.dumps(waiver), encoding="utf-8")
            snap = dict(no_waiver, stateDir=tmp)
            self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge 704 --merge", probe=lambda *_a, **_k: dict(snap, checks=[base_ok])))
            self.assertFalse(_json.loads(wf.read_text(encoding="utf-8")).get("consumedAt"))
            self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge 704 --merge", probe=lambda *_a, **_k: dict(snap, files=[{"path": "README.md"}])))
            self.assertFalse(_json.loads(wf.read_text(encoding="utf-8")).get("consumedAt"))
            self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge 704 --merge", probe=lambda *_a, **_k: snap))
            self.assertTrue(_json.loads(wf.read_text(encoding="utf-8")).get("consumedAt"))
            self.assertIn("second empty-step cancel", self.guard.merge_readiness_reason(snap))
        self.assertIn("second empty-step cancel", self.guard.merge_readiness_reason(dict(no_waiver, runnerReclaimWaiver=dict(waiver, prNumber=999))))
        self.assertIn("second empty-step cancel", self.guard.merge_readiness_reason(dict({k: v for k, v in no_waiver.items() if k != "headRefOid"}, runnerReclaimWaiver=waiver)))
        self.assertIn("second empty-step cancel", self.guard.merge_readiness_reason(dict(no_waiver, runnerReclaimWaiver={k: v for k, v in waiver.items() if k != "prNumber"})))
        self.assertIn("second empty-step cancel", self.guard.merge_readiness_reason(dict(no_waiver, runnerReclaimWaiver={k: v for k, v in waiver.items() if k != "headRefOid"})))

    def test_live_merge_probe_fetches_job_steps_for_cancelled_installer_contract(self):
        def fake(args, *_rest, **_kwargs):
            if args[:2] == ["pr", "view"]:
                return {
                    "id": "PR_1",
                    "url": "https://github.com/ShaftHQ/chaos-engine/pull/205",
                    "mergeStateStatus": "CLEAN",
                    "baseRefName": "main",
                    "reviewDecision": "",
                    "files": [{"path": "install.py"}],
                    "statusCheckRollup": [],
                }, ""
            if args[:2] == ["api", "repos/ShaftHQ/chaos-engine/actions/jobs/9901"]:
                return {"id": 9901, "steps": [], "run_attempt": 1}, ""
            query = args[-1]
            if "reviewThreads" in query:
                return {"data": {"repository": {"pullRequest": {"files": {"pageInfo": {"hasNextPage": False}, "nodes": [{"path": "install.py"}]}, "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []}, }}}}, ""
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
                                                "nodes": [
                                                    {"__typename": "CheckRun", "databaseId": 1001, "name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, },
                                                    {"__typename": "CheckRun", "databaseId": 9901, "name": "ubuntu-latest fresh empty", "status": "COMPLETED", "conclusion": "CANCELLED", "isRequired": False, },
                                                ],
                                            }
                                        }
                                    }
                                }]
                            }
                        }
                    }
                }
            }, ""

        self.guard._gh_json = fake
        snapshot = self.guard.live_merge_probe("205")
        self.assertEqual(205, snapshot.get("number"))
        self.assertEqual("https://github.com/ShaftHQ/chaos-engine/pull/205", snapshot.get("url"))
        reason = self.guard.merge_readiness_reason(snapshot)
        self.assertIn("runner reclaim", reason)
        self.assertIn("pending a rerun", reason)

    def test_cancelled_installer_contract_with_unstarted_steps_counts_as_empty_reclaim(self):
        check = {"name": "ubuntu-latest fresh empty", "status": "COMPLETED", "conclusion": "CANCELLED", "steps": [{"name": "Set up job", "started_at": None, "completed_at": None}]}
        reason = self.guard.merge_readiness_reason(ready(files=[{"path": "install.py"}], checks=[check]))
        self.assertIn("runner reclaim", reason)

    def test_live_merge_probe_falls_back_to_details_url_job_id(self):
        original_marked = self.guard._marked_required_checks
        def fake(args, *_rest, **_kwargs):
            if args[:2] == ["pr", "view"]:
                return {
                    "id": "PR_1",
                    "url": "https://github.com/ShaftHQ/chaos-engine/pull/205",
                    "mergeStateStatus": "CLEAN",
                    "baseRefName": "main",
                    "reviewDecision": "",
                    "files": [{"path": "install.py"}],
                    "statusCheckRollup": [],
                }, ""
            if args[:2] == ["api", "repos/ShaftHQ/chaos-engine/actions/jobs/98765"]:
                return {"id": 98765, "steps": [], "run_attempt": 1}, ""
            query = args[-1]
            if "reviewThreads" in query:
                return {"data": {"repository": {"pullRequest": {"files": {"pageInfo": {"hasNextPage": False}, "nodes": [{"path": "install.py"}]}, "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []}, }}}}, ""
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
                                                "nodes": [
                                                    {"__typename": "CheckRun", "databaseId": 1001, "name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True, },
                                                    {
                                                        "__typename": "CheckRun",
                                                        "name": "ubuntu-latest fresh empty",
                                                        "status": "COMPLETED",
                                                        "conclusion": "CANCELLED",
                                                        "detailsUrl": "https://github.com/ShaftHQ/chaos-engine/actions/runs/1/job/98765",
                                                        "isRequired": False,
                                                    },
                                                ],
                                            }
                                        }
                                    }
                                }]
                            }
                        }
                    }
                }
            }, ""

        self.guard._gh_json = fake
        self.guard._marked_required_checks = lambda *a, **k: (
            [
                {"name": "Offline structure and syntax checks", "status": "COMPLETED", "conclusion": "SUCCESS", "databaseId": 1001, "isRequired": True, },
                {"name": "ubuntu-latest fresh empty", "status": "COMPLETED", "conclusion": "CANCELLED", "detailsUrl": "https://github.com/ShaftHQ/chaos-engine/actions/runs/1/job/98765", "isRequired": False, },
            ],
            "",
        )
        try:
            snapshot = self.guard.live_merge_probe("205")
            reason = self.guard.merge_readiness_reason(snapshot)
            self.assertIn("runner reclaim", reason)
            self.assertIn("pending a rerun", reason)
        finally:
            self.guard._marked_required_checks = original_marked

    def test_superseded_check_failure_allows_merge_when_latest_passes_823(self):
        # Issue #823: earlier FAILURE followed by newer SUCCESS on the same check name allows merge,
        # even when the stale FAILURE appears later in the array than the newer SUCCESS.
        checks = [
            {
                "__typename": "CheckRun",
                "databaseId": 200,
                "name": "Release-note governance",
                "status": "COMPLETED",
                "conclusion": "SUCCESS",
                "startedAt": "2026-12-12T06:17:40Z",
                "completedAt": "2026-12-12T06:17:56Z",
                "isRequired": True,
                "checkSuite": {"workflowRun": {"workflow": {"name": "Release-note governance"}}},
            },
            {
                "__typename": "CheckRun",
                "databaseId": 100,
                "name": "Release-note governance",
                "status": "COMPLETED",
                "conclusion": "FAILURE",
                "startedAt": "2026-12-12T06:13:10Z",
                "completedAt": "2026-12-12T06:13:29Z",
                "isRequired": True,
                "checkSuite": {"workflowRun": {"workflow": {"name": "Release-note governance"}}},
            },
        ]
        collapsed = self.guard.checks_from_rollup_contexts(checks)
        self.assertEqual(1, len(collapsed))
        self.assertEqual("SUCCESS", collapsed[0]["conclusion"])
        self.assertEqual("", self.guard.merge_readiness_reason(ready(checks=collapsed)))

        # Direct merge_readiness_reason call on uncollapsed checks also collapses superseded failures.
        self.assertEqual("", self.guard.merge_readiness_reason(ready(checks=[
            {"name": "Release-note governance", "status": "COMPLETED", "conclusion": "FAILURE", "completedAt": "2026-12-12T06:13:29Z"},
            {"name": "Release-note governance", "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": "2026-12-12T06:17:56Z"},
        ])))

        # Latest FAILURE after an earlier SUCCESS must remain blocked.
        latest_fail = [
            {"name": "Release-note governance", "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": "2026-12-12T06:13:29Z"},
            {"name": "Release-note governance", "status": "COMPLETED", "conclusion": "FAILURE", "completedAt": "2026-12-12T06:17:56Z"},
        ]
        self.assertIn("is not successful", self.guard.merge_readiness_reason(ready(checks=latest_fail)))

        # Latest IN_PROGRESS (with Go zero completedAt) after an earlier FAILURE must remain blocked.
        latest_pending = [
            {"name": "Release-note governance", "status": "COMPLETED", "conclusion": "FAILURE", "completedAt": "2026-12-12T06:13:29Z"},
            {"name": "Release-note governance", "status": "IN_PROGRESS", "conclusion": "", "startedAt": "2026-12-12T06:17:00Z", "completedAt": "0001-01-01T00:00:00Z"},
        ]
        self.assertIn("has not finished", self.guard.merge_readiness_reason(ready(checks=latest_pending)))

        # Untimestamped QUEUED rerun without databaseId must not be overwritten by older timestamped SUCCESS.
        queued_before_old_success = [
            {"name": "Release-note governance", "status": "QUEUED", "conclusion": ""},
            {"name": "Release-note governance", "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": "2026-12-12T06:13:29Z"},
        ]
        self.assertIn("has not finished", self.guard.merge_readiness_reason(ready(checks=queued_before_old_success)))

        # Overlapping active higher databaseId must beat older COMPLETED run even with earlier startedAt.
        higher_id_in_progress = [
            {"databaseId": 100, "name": "CI", "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": "2026-12-12T06:15:00Z"},
            {"databaseId": 200, "name": "CI", "status": "IN_PROGRESS", "conclusion": "", "startedAt": "2026-12-12T06:11:00Z"},
        ]
        self.assertIn("has not finished", self.guard.merge_readiness_reason(ready(checks=higher_id_in_progress)))

        # StatusContext collapsing across createdAt order (including dicts carrying empty "name").
        ctx_checks = [
            {"context": "ci/external", "name": "", "state": "SUCCESS", "createdAt": "2026-12-12T06:20:00+02:00"},
            {"context": "ci/external", "name": None, "state": "FAILURE", "createdAt": "2026-12-12T04:10:00Z"},
        ]
        collapsed_ctx = self.guard._collapse_superseded_checks(ctx_checks)
        self.assertEqual(1, len(collapsed_ctx))
        self.assertEqual("SUCCESS", collapsed_ctx[0]["state"])

        # Same check name in distinct workflows stays separate.
        distinct_wf = self.guard._collapse_superseded_checks([
            {"name": "lint", "workflowName": "WF-A", "status": "COMPLETED", "conclusion": "FAILURE", "completedAt": "2026-12-12T06:00:00Z"},
            {"name": "lint", "workflowName": "WF-B", "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": "2026-12-12T06:01:00Z"},
        ])
        self.assertEqual(2, len(distinct_wf))

        # Fail-closed isRequired: never copy False onto unmarked newer run, preserve True when omitted.
        req_kept = self.guard._collapse_superseded_checks([
            {"name": "Req", "isRequired": True, "status": "COMPLETED", "conclusion": "FAILURE", "completedAt": "2026-12-12T06:00:00Z"},
            {"name": "Req", "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": "2026-12-12T06:05:00Z"},
        ])
        self.assertIs(True, req_kept[0].get("isRequired"))
        nonreq_not_copied = self.guard._collapse_superseded_checks([
            {"name": "Unmarked", "isRequired": False, "status": "COMPLETED", "conclusion": "FAILURE", "completedAt": "2026-12-12T06:00:00Z"},
            {"name": "Unmarked", "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": "2026-12-12T06:05:00Z"},
        ])
        self.assertNotIn("isRequired", nonreq_not_copied[0])

        # Superseded reclaim CANCELLED + newer SUCCESS must NOT trigger _snapshot_has_confirmed_reclaim.
        reclaim_snap = ready(checks=[
            {"name": "CI", "status": "COMPLETED", "conclusion": "CANCELLED", "completedAt": "2026-12-12T06:00:00Z", "steps": []},
            {"name": "CI", "status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": "2026-12-12T06:05:00Z"},
        ])
        self.assertFalse(self.guard._snapshot_has_confirmed_reclaim(reclaim_snap))
        import inspect

        self.assertIn("startedAt", inspect.getsource(self.guard._marked_required_checks))
        self.assertIn("completedAt", inspect.getsource(self.guard._marked_required_checks))
        self.assertIn("createdAt", inspect.getsource(self.guard._marked_required_checks))


class WatchPrChecksTests(unittest.TestCase):
    """Tests for scripts/agents/watch_pr_checks.py via subprocess.run mocking."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("watch_pr_checks", ROOT / "scripts" / "agents" / "watch_pr_checks.py", )
        cls.wpc = importlib.util.module_from_spec(spec)
        sys.modules["watch_pr_checks"] = cls.wpc
        spec.loader.exec_module(cls.wpc)

    def _run_main(
        self,
        *,
        pr_number: str = "42",
        head_sha: str | None = "abc123",
        checks: list[dict] | None = None,
        is_merged: bool = False,
        until_merged: bool = False,
        digest: bool = False,
        interval: int = 1,
        max_polls: int = 1,
        sleep_fn: callable | None = None,
    ) -> int:
        if checks is None:
            checks = []
        args_list: list[list[str]] = []

        def fake_subprocess_run(cmd, *, capture_output=False, text=False, timeout=None):
            import json as _json
            args_list.append(list(cmd))
            if cmd[:3] == ["gh", "pr", "view"]:
                # _fetch_head_sha or _is_merged
                has_is_merged = "isMerged" in cmd
                has_head_ref = "headRefOid" in cmd
                if has_is_merged:
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"isMerged": is_merged}), stderr="", )
                if has_head_ref:
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"headRefOid": head_sha}) if head_sha else _json.dumps({}), stderr="", )
            if cmd[:3] == ["gh", "pr", "checks"]:
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps(checks), stderr="", )
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="gh error", )

        with unittest.mock.patch("watch_pr_checks.subprocess.run", side_effect=fake_subprocess_run, ):
            result = self.wpc.main(["--pr", pr_number], _sleep=sleep_fn or (lambda n: None), _max_polls=max_polls, )
        return result

    def test_green_exit_zero(self):
        checks = [{"name": "ci", "state": "SUCCESS", "bucket": ""}, ]
        exit_code = self._run_main(checks=checks)
        self.assertEqual(0, exit_code)

    def test_red_exits_non_zero(self):
        checks = [{"name": "ci", "state": "FAILURE", "bucket": ""}, ]
        exit_code = self._run_main(checks=checks)
        self.assertEqual(1, exit_code)

    def test_sha_change_skips_classification(self):
        # Two polls return two different SHAs; the second poll's checks decide the exit code.
        # First poll (abc123) is FAILURE, second poll (def456) is SUCCESS -> exit 0.
        import json as _json

        sha_sequence = ["abc123", "def456"]
        sha_idx = [0]
        check_state = ["FAILURE", "SUCCESS"]
        check_idx = [0]

        def fake_subprocess_run(cmd, *, capture_output=False, text=False, timeout=None):
            args_list_local.append(list(cmd))
            if cmd[:3] == ["gh", "pr", "view"]:
                has_is_merged = "isMerged" in cmd
                has_head_ref = "headRefOid" in cmd
                if has_is_merged:
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"isMerged": False}), stderr="", )
                if has_head_ref:
                    idx = sha_idx[0]
                    sha_idx[0] += 1
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"headRefOid": sha_sequence[idx]}), stderr="", )
            if cmd[:3] == ["gh", "pr", "checks"]:
                idx = check_idx[0]
                check_idx[0] += 1
                state = check_state[idx]
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps([{"name": "ci", "state": state, "bucket": ""}]), stderr="", )
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="gh error")

        args_list_local: list[list[str]] = []
        with unittest.mock.patch("watch_pr_checks.subprocess.run", side_effect=fake_subprocess_run, ):
            exit_code = self.wpc.main(["--pr", "42"], _sleep=lambda n: None, _max_polls=2, )
        self.assertEqual(0, exit_code)

    def test_gh_error_does_not_exit_zero(self):
        # subprocess.run returns non-zero for the gh pr checks call.
        import json as _json

        def fake_subprocess_run(cmd, *, capture_output=False, text=False, timeout=None):
            if cmd[:3] == ["gh", "pr", "view"]:
                has_is_merged = "isMerged" in cmd
                has_head_ref = "headRefOid" in cmd
                if has_is_merged:
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"isMerged": False}), stderr="", )
                if has_head_ref:
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"headRefOid": "abc123"}), stderr="", )
            if cmd[:3] == ["gh", "pr", "checks"]:
                # gh error — non-zero return code
                return unittest.mock.MagicMock(returncode=1, stdout="", stderr="rate limit exceeded", )
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="error")

        with unittest.mock.patch("watch_pr_checks.subprocess.run", side_effect=fake_subprocess_run, ):
            exit_code = self.wpc.main(["--pr", "42"], _sleep=lambda n: None, _max_polls=1, )
        self.assertEqual(1, exit_code)

    def test_closed_pr_not_merged_exits_non_zero(self):
        # PR is closed but not merged -- _is_merged returns False.
        # Checks include a PENDING-like state so classification is not GREEN.
        checks: list[dict] = [{"name": "ci", "state": "PENDING", "bucket": ""}, ]
        exit_code = self._run_main(checks=checks, is_merged=False)
        self.assertEqual(1, exit_code)

    def test_until_merged_exits_zero_after_merge(self):
        # First poll: not merged. Second poll: merged -> exit 0.
        import json as _json

        calls = [False, True]

        def fake_subprocess_run(cmd, *, capture_output=False, text=False, timeout=None):
            if cmd[:3] == ["gh", "pr", "view"]:
                if "isMerged" in cmd:
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"isMerged": calls.pop()}), stderr="", )
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"headRefOid": "abc123"}), stderr="", )
            if cmd[:3] == ["gh", "pr", "checks"]:
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps([{"name": "ci", "state": "SUCCESS", "bucket": ""}]), stderr="", )
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="error")

        with unittest.mock.patch("watch_pr_checks.subprocess.run", side_effect=fake_subprocess_run, ):
            exit_code = self.wpc.main(["--pr", "42", "--until-merged"], _sleep=lambda n: None, _max_polls=3, )
        self.assertEqual(0, exit_code)

    def test_until_merged_exits_non_zero_when_timeout(self):
        checks: list[dict] = [{"name": "ci", "state": "FAILURE", "bucket": ""}]
        exit_code = self._run_main(checks=checks, is_merged=False, until_merged=True, max_polls=1, )
        self.assertEqual(1, exit_code)

    def test_digest_prints_on_first_green(self):
        import json as _json

        def fake_subprocess_run(cmd, *, capture_output=False, text=False, timeout=None):
            if cmd[:3] == ["gh", "pr", "view"]:
                if "isMerged" in cmd:
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"isMerged": False}), stderr="", )
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"headRefOid": "abc123"}), stderr="", )
            if cmd[:3] == ["gh", "pr", "checks"]:
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps([{"name": "ci", "state": "SUCCESS", "bucket": ""}]), stderr="", )
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="error")

        with unittest.mock.patch("watch_pr_checks.subprocess.run", side_effect=fake_subprocess_run, ):
            with unittest.mock.patch("watch_pr_checks.sys.stdout") as mock_stdout:
                self.wpc.main(["--pr", "42", "--digest"], _sleep=lambda n: None, _max_polls=1, )

        output = "".join(str(call[0][0]) for call in mock_stdout.write.call_args_list)
        self.assertIn("GREEN", output)
        self.assertIn("abc123", output)

    def test_no_second_json_appended(self):
        """_gh_json must not append a second --json flag."""
        import json as _json

        captured_cmds: list[list[str]] = []

        def fake_subprocess_run(cmd, *, capture_output=False, text=False, timeout=None):
            captured_cmds.append(list(cmd))
            if cmd[:3] == ["gh", "pr", "view"]:
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"headRefOid": "abc123"}), stderr="", )
            if cmd[:3] == ["gh", "pr", "checks"]:
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps([]), stderr="", )
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="error")

        with unittest.mock.patch("watch_pr_checks.subprocess.run", side_effect=fake_subprocess_run, ):
            self.wpc.main(["--pr", "42"], _sleep=lambda n: None, _max_polls=1, )

        # Check that no command has --json appearing twice consecutively.
        for cmd in captured_cmds:
            json_indices = [i for i, a in enumerate(cmd) if a == "--json"]
            for idx in json_indices:
                next_arg = cmd[idx + 1] if idx + 1 < len(cmd) else ""
                self.assertNotEqual(next_arg, "--json", f"--json appended twice in command: {cmd}", )

    def test_interval_le_zero_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.wpc.default_max_polls(0)
        with self.assertRaises(ValueError):
            self.wpc.default_max_polls(-1)

    def test_one_poll_no_sleep_network(self):
        """Verify the loop uses injected sleep and poll cap, no real network."""
        import json as _json

        poll_count = [0]

        def counting_sleep(n):
            poll_count[0] += 1

        checks = [{"name": "ci", "state": "FAILURE", "bucket": ""}]

        def fake_subprocess_run(cmd, *, capture_output=False, text=False, timeout=None):
            if cmd[:3] == ["gh", "pr", "view"]:
                if "isMerged" in cmd:
                    return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"isMerged": False}), stderr="", )
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps({"headRefOid": "abc123"}), stderr="", )
            if cmd[:3] == ["gh", "pr", "checks"]:
                return unittest.mock.MagicMock(returncode=0, stdout=_json.dumps(checks), stderr="", )
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="error")

        with unittest.mock.patch("watch_pr_checks.subprocess.run", side_effect=fake_subprocess_run, ):
            exit_code = self.wpc.main(["--pr", "42"], _sleep=counting_sleep, _max_polls=1, )
        self.assertEqual(1, exit_code)
        # sleep should have been called once after the non-green poll before loop ends
        self.assertEqual(poll_count[0], 1)

    def test_overlay_pre_push_hoists_docs_drift_when_paths_omitted(self):
        spec = importlib.util.spec_from_file_location("ce_opp_855", ROOT / "scripts/ci/overlay_pre_push.py")
        opp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(opp)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with unittest.mock.patch.object(opp, "_offline_cached", return_value=[]), unittest.mock.patch.object(
                opp, "client_name_scrub_failures", return_value=[]
            ), unittest.mock.patch.object(opp, "_upstream_changed_paths", return_value=["harness/runtime/foo.py"]) as up_mock, unittest.mock.patch.object(
                opp, "_docs_drift_failures", return_value=["docs_drift: unregistered env"]
            ) as drift_mock:
                failures = opp.overlay_pre_push_failures(root, None)
        up_mock.assert_called_once_with(root)
        drift_mock.assert_called_once_with(root, ["harness/runtime/foo.py"])
        self.assertEqual(["docs_drift: unregistered env"], failures)

    def test_934_pr_check_waiver_bound_to_sha_and_pr_number(self):
        """#934 W2: optional failing CI check waived only when headRefOid and prNumber match waiver file."""
        gp = load()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            waiver = root / ".chaos-engine-state" / "pr-check-waiver.json"
            waiver.parent.mkdir(parents=True)
            waiver.write_text(
                _json.dumps(
                    {
                        "headRefOid": "abc123",
                        "prNumber": 77,
                        "reason": "owner macOS timeout override",
                        "ownerApproved": True,
                        "checks": ["macos-runner"],
                    }
                ),
                encoding="utf-8",
            )
            chk = {"name": "macos-runner", "isRequired": False}
            other_chk = {"name": "linux-grid", "isRequired": False}
            state_dir = str(root / ".chaos-engine-state")
            self.assertTrue(gp._pr_check_waived(chk, {"headRefOid": "abc123", "number": 77, "stateDir": state_dir}))
            self.assertFalse(gp._pr_check_waived(chk, {"headRefOid": "def456", "number": 77, "stateDir": state_dir}))
            self.assertFalse(gp._pr_check_waived(chk, {"headRefOid": "abc123", "number": 78, "stateDir": state_dir}))
            self.assertFalse(gp._pr_check_waived(other_chk, {"headRefOid": "abc123", "number": 77, "stateDir": state_dir}))
            self.assertFalse(gp._pr_check_waived({"name": "macos-runner", "isRequired": True}, {"headRefOid": "abc123", "number": 77, "stateDir": state_dir}))


if __name__ == "__main__":
    unittest.main()
