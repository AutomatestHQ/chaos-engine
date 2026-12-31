"""gh pr merge waits for successful checks and resolved review threads."""
from __future__ import annotations
from tests.support import ROOT, _mk, _rt, _wt  # noqa: E402
import io
import json as _json
import os
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout
from pathlib import Path
from runtime.repo_layout import ensure_import_path, hooks_root, references_root, skills_root  # noqa: E402
ensure_import_path(ROOT)
from tests.scripts.ce_installed_fixture import load_module  # noqa: E402
_OFFLINE_NAME = "Offline structure and syntax checks"
_INST_WF = "installer-contract"
_UBU_UPG = "ubuntu-latest upgrade empty"
_UBU_FRESH = "ubuntu-latest fresh empty"
_DEP_PY = "runtime/dependencies.py"
def _module_text(path: Path) -> str:
 parts = path.parent / f"{path.stem}_parts"
 chunks = [path.read_text(encoding="utf-8")]
 if parts.is_dir():
  chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
 return "".join(chunks)
def load():
 return load_module("ce_merge_gate", hooks_root(ROOT) / "guard.py")
def _chk(name: str, status: str = "COMPLETED", conclusion: str = "SUCCESS", **kw):
 return {"name": name, "status": status, "conclusion": conclusion, **kw}
def _cr(name: str, status: str = "COMPLETED", conclusion: str = "SUCCESS", *, required: bool = False, wf: str | None = None, **kw):
 node = {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion, "isRequired": required, **kw}
 if wf is not None:
  node["checkSuite"] = {"workflowRun": {"workflow": {"name": wf}}}
 return node
def _pr_view(pr_id: str, num: int, files, *, status: str = "UNSTABLE", repo: str = "acme/widgets", **kw):
 return {"id": pr_id, "url": f"https://github.com/{repo}/pull/{num}", "mergeStateStatus": status, "statusCheckRollup": [], "files": files, **kw}
def _docs(n: int = 100, prefix: str = "docs/file-"):
 return [{"path": f"{prefix}{i}.md"} for i in range(n)]
def _gql_files(nodes, *, has_next: bool = False, end_cursor: str | None = None, threads: bool = False, page_info=None):
 info = page_info if page_info is not None else ({"hasNextPage": has_next, **({"endCursor": end_cursor} if end_cursor else {})} if (has_next or end_cursor or threads) else None)
 files = {"nodes": nodes} if info is None else {"pageInfo": info, "nodes": nodes}
 pr = {"files": files}
 if threads:
  pr["reviewThreads"] = {"pageInfo": {"hasNextPage": False}, "nodes": []}
  pr["comments"] = {"pageInfo": {"hasNextPage": False}, "nodes": []}
 return {"data": {"repository": {"pullRequest": pr}}}
def _gql_checks(nodes, *, has_next: bool = False):
 return {"data": {"repository": {"pullRequest": {"commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"pageInfo": {"hasNextPage": has_next}, "nodes": nodes}}}}]}}}}}
def ready(**overrides):
 snapshot = {"checks": [_chk("installer"), _chk(_OFFLINE_NAME)], "unresolved": 0, "hasNextPage": False, "mergeStateStatus": "CLEAN"}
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
  self.assertIn("CI checks have not finished", self.reason("gh pr merge 76 --merge", ready(checks=[])))
 def test_success_and_no_open_threads_allows_merge(self):
  self.assertEqual("", self.reason("gh pr merge 76 --merge", ready()))
 def test_unresolved_thread_blocks(self):
  self.assertIn("review comments are still open", self.reason("gh pr merge 76 --merge", ready(unresolved=1)))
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
  self.assertEqual("", self.reason("gh pr merge 76 --merge", ready(checks=[{"context": "ci", "state": "SUCCESS"}])))
  self.assertIn("has not finished", self.reason("gh pr merge 76 --merge", ready(checks=[{"context": "ci", "state": "PENDING"}])))
 def test_probe_exception_fails_closed(self):
  def boom(_target):
   raise RuntimeError("nope")
  reason = self.guard.merge_before_ready_reason("gh pr merge 76 --merge", probe=boom)
  self.assertIn("could not be read", reason)
 def test_missing_gh_fails_closed(self):
  self.assertIn("gh is missing", self.reason("gh pr merge 76 --merge", {"error": "gh is missing."}))
 def test_unread_thread_page_fails_closed(self):
  self.assertIn("could not be completely read", self.reason("gh pr merge 76 --merge", ready(hasNextPage=True)))
 def test_bool_unresolved_fails_closed(self):
  self.assertIn("could not be read", self.reason("gh pr merge 76 --merge", ready(unresolved=True)))
 def test_compound_merge_is_still_gated(self):
  self.assertIn("CI checks have not finished", self.reason("true && gh pr merge 76 --merge", ready(checks=[])))
 def test_piped_merge_cannot_skip_the_gate(self):
  reason = self.guard.merge_before_ready_reason("gh pr checks 76 | gh pr merge 76 --merge", probe=lambda _target: ready())
  self.assertIn("could not be read", reason)
 def test_repo_flag_keeps_the_pull_request_number(self):
  seen = []
  def probe(target):
   seen.append(target)
   return ready()
  self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge --repo ShaftHQ/chaos-engine 76 --merge", probe=probe))
  self.assertEqual(["76"], seen)
 def test_attached_repo_flag_keeps_the_pull_request_number(self):
  seen = []
  def probe(target):
   seen.append(target)
   return ready()
  self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge -R=ShaftHQ/chaos-engine 12 --merge", probe=probe))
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
  reason = self.guard.merge_before_ready_reason('gh pr merge 76 --body "unterminated', probe=lambda _target: ready())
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
  commands = ('gh pr merge 76 --merge --body "a && b"', "gh pr merge 76 --merge --body \"line1\nline2\"", "gh pr merge 76 --merge --body 'a; b'")
  for command in commands:
   seen = []
   def probe(target, seen=seen):
    seen.append(target)
    return pending
   reason = self.guard.merge_before_ready_reason(command, probe=probe)
   with self.subTest(command=command):
    self.assertEqual(["76"], seen)
    self.assertIn("installer has not finished", reason)
 def _run_403_case(self, session: str, pre_command: str):
  calls = []
  self.guard.live_merge_probe = lambda target: (calls.append(target), ready())[1]
  with _TD() as temporary:
   environment = {**os.environ, "TMPDIR": temporary, "TEMP": temporary}
   with mock.patch.dict(os.environ, environment):
    posted = self.guard._run_event(
          {
            "hook_event_name": "PostToolUse",
            "cwd": temporary,
            "tool_name": "Bash",
            "tool_input": {"command": "gh pr merge 99 --auto --merge"},
            "tool_response": {"status": "error", "exit_code": 1, "stderr": "GraphQL: Resource not accessible by integration (EnablePullRequestAutoMerge)\nHTTP 403\n"},
            "session_id": session,
          },
          "grok",
        )
    self.assertEqual(0, posted)
    captured = io.StringIO()
    with redirect_stdout(captured):
     blocked = self.guard._run_event({"hook_event_name": "PreToolUse", "cwd": temporary, "tool_name": "Bash", "tool_input": {"command": pre_command}, "session_id": session}, "grok")
  return blocked, captured.getvalue().casefold(), calls
 def test_recorded_403_blocks_before_the_merge_probe(self):
  blocked, text, calls = self._run_403_case("merge-gate-403", "gh pr merge 99 --auto --merge")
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
  blocked, text, calls = self._run_403_case("merge-gate-403-newline-body", multiline)
  self.assertNotEqual(0, blocked)
  self.assertIn("403", text)
  self.assertEqual([], calls)
 def test_backslash_continuation_still_hits_the_probe(self):
  pending = ready(checks=[{"name": "installer", "status": "IN_PROGRESS", "conclusion": ""}])
  commands = (("gh pr merge 99 --merge \\\n--auto", "99"), ('gh pr merge 76 --merge \\\n--body "long"', "76"), ("gh pr merge \\\n76 --merge", "76"))
  for command, number in commands:
   seen = []
   def probe(target, seen=seen):
    seen.append(target)
    return pending
   reason = self.guard.merge_before_ready_reason(command, probe=probe)
   with self.subTest(command=command):
    self.assertEqual([number], seen)
    self.assertIn("installer has not finished", reason)
  self.assertEqual(["gh pr merge 99 --merge --auto"], self.guard._merge_command_statements("gh pr merge 99 --merge \\\n--auto"))
  self.assertEqual(["echo \\\\", "gh pr merge 76 --merge"], self.guard._merge_command_statements("echo \\\\\ngh pr merge 76 --merge"))
  self.assertEqual(['gh pr merge 76 --merge --body "a\nb"'], self.guard._merge_command_statements('gh pr merge 76 --merge --body "a\nb"'))
def _required_green():
 return _chk(_OFFLINE_NAME, isRequired=True)
class InstallerContractMergeGateTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.guard = load()
 def _mrr(self, s):
  return self.guard.merge_readiness_reason(s)
 def test_installer_contract_paths_are_the_installer_surface(self):
  self.assertEqual(("install.py", "bootstrap.py", _DEP_PY, "install.sh", "install.ps1"), self.guard._INSTALLER_CONTRACT_PATHS)
 def test_failed_installer_cell_blocks_an_installer_diff(self):
  cell = _chk(_UBU_UPG, conclusion="FAILURE", isRequired=False)
  for files in ([_DEP_PY], [f"./{_DEP_PY}"], ["runtime\\dependencies.py"]):
   with self.subTest(files=files):
    reason = self._mrr(ready(checks=[_required_green(), cell], files=files, mergeStateStatus="UNSTABLE"))
    self.assertIn(_INST_WF, reason)
    self.assertIn(_UBU_UPG, reason)
    self.assertNotIn("UNSTABLE", reason)
 def test_workflow_name_blocks_an_installer_diff(self):
  reason = self._mrr(ready(checks=[_required_green(), _chk("build", conclusion="FAILURE", workflowName=_INST_WF, isRequired=False)], files=["install.py"]))
  self.assertIn(_INST_WF, reason)
  self.assertIn("build", reason)
 def test_pending_and_cancelled_installer_checks_block_installer_diffs(self):
  pending = _chk("macos-latest upgrade empty", status="IN_PROGRESS", conclusion="", isRequired=False)
  cancelled = _chk("windows-latest fresh empty", conclusion="CANCELLED", workflowName="Installer-Contract", isRequired=False)
  for files, check in ((["install.py"], pending), (["bootstrap.py"], pending), (["install.sh"], cancelled), (["install.ps1"], cancelled), ([{"path": "./install.py"}], pending)):
   with self.subTest(files=files, check=check["conclusion"] or check["status"]):
    reason = self._mrr(ready(checks=[_required_green(), check], files=files))
    self.assertIn(_INST_WF, reason)
    self.assertIn(check["name"], reason)
 def test_same_failed_cell_allows_a_docs_only_diff(self):
  snapshot = ready(checks=[_required_green(), _chk(_UBU_UPG, conclusion="FAILURE", workflowName=_INST_WF, isRequired=False)], files=["README.md"], mergeStateStatus="UNSTABLE")
  self.assertEqual("", self._mrr(snapshot))
 def test_skipped_installer_cell_on_a_docs_diff_stays_allowed(self):
  snapshot = ready(checks=[_required_green(), _chk(_UBU_FRESH, conclusion="SKIPPED", isRequired=False)], files=["docs/layout.md"])
  self.assertEqual("", self._mrr(snapshot))
 def test_non_installer_failure_still_does_not_block_an_installer_diff(self):
  snapshot = ready(checks=[_required_green(), _chk("codecov", conclusion="FAILURE", isRequired=False)], files=["install.py", _DEP_PY])
  self.assertEqual("", self._mrr(snapshot))
 def test_empty_check_list_still_blocks(self):
  self.assertIn("CI checks have not finished", self._mrr(ready(checks=[], files=["install.py"])))
  self.assertIn("CI checks have not finished", self._mrr(ready(checks=[])))
  self.assertIn("CI checks have not finished", self._mrr(ready(checks=[], repoHasWorkflows=True)))
 def test_ci_less_repo_empty_rollup_clean_allows_merge_802(self):
  self.assertEqual("", self._mrr(ready(checks=[], mergeStateStatus="CLEAN", repoHasWorkflows=False)))
  self.assertIn("BLOCKED", self._mrr(ready(checks=[], mergeStateStatus="BLOCKED", repoHasWorkflows=False)))
 def test_rollup_preserves_workflow_name_and_probe_reads_files(self):
  checks = self.guard.checks_from_rollup_contexts([
      _cr(_UBU_UPG, conclusion="FAILURE", wf=_INST_WF),
      _cr("build", required=True, workflowName="offline"),
      {"__typename": "StatusContext", "context": "ci", "state": "SUCCESS", "isRequired": True},
    ])
  self.assertEqual(_INST_WF, checks[0]["workflowName"])
  self.assertEqual("offline", checks[1]["workflowName"])
  self.assertNotIn("workflowName", checks[2])
  seen = []
  def fake(args):
   seen.append(list(args))
   if args[:2] == ["pr", "view"]:
    self.assertIn("files", args[args.index("--json") + 1])
    return _pr_view("PR_abc", 9, [{"path": _DEP_PY, "additions": 1, "deletions": 0}]), ""
   query = args[-1]
   if "reviewThreads" in query:
    self.assertIn("files(first: 100)", query)
    return _gql_files([{"path": "ignored-by-view.py"}], threads=True), ""
   self.assertIn("workflow { name }", query)
   self.assertIn("isRequired", query)
   return _gql_checks([_cr(_UBU_UPG, conclusion="FAILURE", wf=_INST_WF)]), ""
  self.guard._gh_json = fake
  snapshot = self.guard.live_merge_probe("9")
  self.assertIn(_DEP_PY, snapshot["files"])
  self.assertEqual(_INST_WF, snapshot["checks"][0]["workflowName"])
  reason = self._mrr(snapshot)
  self.assertIn(_INST_WF, reason)
  self.assertIn(_UBU_UPG, reason)
  self.assertTrue(seen)
 def test_skipped_installer_cell_on_installer_diff_stays_allowed(self):
  snapshot = ready(checks=[_required_green(), _chk(_UBU_FRESH, conclusion="SKIPPED", workflowName=_INST_WF, isRequired=False)], files=["install.py"])
  self.assertEqual("", self._mrr(snapshot))
 def test_incomplete_file_list_fails_closed_on_red_installer_contract(self):
  failed = _chk(_UBU_UPG, conclusion="FAILURE", workflowName=_INST_WF, isRequired=False)
  reason = self._mrr(ready(checks=[_required_green(), failed], files=["README.md"], filesComplete=False))
  self.assertIn(_INST_WF, reason)
  self.assertIn(_UBU_UPG, reason)
 def _paginated_fake(self, pr_id: str, num: int, page2_resp, check_nodes, *, page1_has_next=True, page1_cursor="CUR100", page1_nodes=None):
  def fake(args, *_a, **_k):
   if args[:2] == ["pr", "view"]:
    return _pr_view(pr_id, num, _docs()), ""
   query = args[-1]
   if "reviewThreads" in query:
    return _gql_files(_docs() if page1_nodes is None else page1_nodes, has_next=page1_has_next, end_cursor=page1_cursor, threads=True), ""
   if 'after: "CUR100"' in query:
    return page2_resp
   return _gql_checks(check_nodes), ""
  return fake
 def test_live_probe_paginates_pr_files_beyond_100_and_blocks(self):
  self.guard._gh_json = self._paginated_fake(
      "PR_big",
      201,
      (_gql_files([{"path": _DEP_PY}], has_next=False, end_cursor="CUR143"), ""),
      [_cr(_OFFLINE_NAME, required=True), _cr("windows-latest fresh shaft-dev", conclusion="FAILURE", wf=_INST_WF)],
    )
  snapshot = self.guard.live_merge_probe("201")
  self.assertTrue(snapshot["filesComplete"])
  self.assertIn(_DEP_PY, snapshot["files"])
  reason = self._mrr(snapshot)
  self.assertIn(_INST_WF, reason)
  self.assertIn("windows-latest fresh shaft-dev", reason)
 def test_live_probe_pagination_error_marks_files_incomplete_and_fails_closed(self):
  self.guard._gh_json = self._paginated_fake(
      "PR_trunc",
      202,
      (None, "gh timed out."),
      [_cr(_OFFLINE_NAME, required=True), _cr(_UBU_UPG, conclusion="FAILURE")],
    )
  snapshot = self.guard.live_merge_probe("202")
  self.assertFalse(snapshot["filesComplete"])
  reason = self._mrr(snapshot)
  self.assertIn(_INST_WF, reason)
  self.assertIn(_UBU_UPG, reason)
 def test_live_probe_page2_missing_or_null_has_next_page_fails_closed(self):
  for page2_info in ({}, {"hasNextPage": None}):
   with self.subTest(page2_info=page2_info):
    self.guard._gh_json = self._paginated_fake(
          "PR_p2",
          203,
          (_gql_files(_docs(prefix="docs/page2-"), page_info=page2_info), ""),
          [_cr(_OFFLINE_NAME, required=True), _cr(_UBU_UPG, conclusion="FAILURE")],
        )
    snapshot = self.guard.live_merge_probe("203")
    self.assertFalse(snapshot["filesComplete"])
    reason = self._mrr(snapshot)
    self.assertIn(_INST_WF, reason)
    self.assertIn(_UBU_UPG, reason)
 def test_live_probe_empty_graphql_with_100_view_files_fails_closed(self):
  self.guard._gh_json = self._paginated_fake(
      "PR_v100",
      204,
      None,
      [_cr(_OFFLINE_NAME, required=True), _cr(_UBU_UPG, conclusion="FAILURE")],
      page1_has_next=False,
      page1_cursor=None,
      page1_nodes=[],
    )
  snapshot = self.guard.live_merge_probe("204")
  self.assertFalse(snapshot["filesComplete"])
  reason = self._mrr(snapshot)
  self.assertIn(_INST_WF, reason)
  self.assertIn(_UBU_UPG, reason)
 def test_cancelled_installer_contract_empty_steps_is_pending_rerun_first_then_runner_problem(self):
  for attempt, needles, not_in in ((1, ("runner reclaim", "pending a rerun"), "is not successful"), (2, ("runner problem", "second empty-step cancel"), None)):
   snap = ready(files=[{"path": "install.py"}], filesComplete=True, checks=[_required_green(), _chk(_UBU_FRESH, conclusion="CANCELLED", workflowName=_INST_WF, isRequired=False, steps=[], runAttempt=attempt)])
   reason = self._mrr(snap)
   for needle in needles:
    self.assertIn(needle, reason)
   if not_in:
    self.assertNotIn(not_in, reason)
 def test_cancelled_installer_contract_with_steps_or_other_workflow_stays_not_successful(self):
  with_steps = ready(files=[{"path": "install.py"}], filesComplete=True, checks=[_required_green(), _chk(_UBU_FRESH, conclusion="CANCELLED", workflowName=_INST_WF, isRequired=False, steps=[{"name": "Checkout", "conclusion": "cancelled"}])])
  self.assertIn("is not successful", self._mrr(with_steps))
  self.assertIn("is not successful", self._mrr(ready(checks=[_chk(_OFFLINE_NAME, conclusion="CANCELLED", steps=[])])))
 def test_cancelled_installer_contract_empty_steps_with_stepCount_zero(self):
  reason = self._mrr(ready(files=[{"path": "install.py"}], checks=[_chk("ubuntu-latest fresh empty-count", conclusion="CANCELLED", workflowName=_INST_WF, stepCount=0)]))
  self.assertIn("runner reclaim", reason)
  self.assertIn("pending a rerun", reason)
 def test_cancelled_installer_contract_empty_steps_with_stepCount_positive_is_not_empty(self):
  reason = self._mrr(ready(files=[{"path": "install.py"}], checks=[_chk("ubuntu-latest fresh empty-contradiction", conclusion="CANCELLED", workflowName=_INST_WF, steps=[], stepCount=3)]))
  self.assertIn("is not successful", reason)
 def test_cancelled_installer_contract_missing_step_info_is_not_successful(self):
  reason = self._mrr(ready(files=[{"path": "install.py"}], checks=[_chk("ubuntu-latest fresh no-step-info", conclusion="CANCELLED", workflowName=_INST_WF)]))
  self.assertIn("is not successful", reason)
 def test_issue_704_runner_reclaim_waiver_allows_2x_empty_step_cancel_only(self):
  reclaim = _chk("windows-latest fresh empty", conclusion="CANCELLED", workflowName=_INST_WF, isRequired=False, steps=[], emptyStepCancelCount=2)
  waiver = {"kind": "runner-reclaim-waiver", "recordedBy": "owner", "ownerApproved": True, "reason": "2x reclaim", "prNumber": 704, "headRefOid": "deadbeef1234"}
  base_ok = _required_green()
  no_waiver = ready(url="https://github.com/ShaftHQ/chaos-engine/pull/704", headRefOid="deadbeef1234", files=[{"path": "install.py"}], filesComplete=True, checks=[base_ok, reclaim])
  self.assertIn("runner problem, not a failed test", self._mrr(no_waiver))
  self.assertEqual("", self._mrr(dict(no_waiver, runnerReclaimWaiver=waiver)))
  exec_cancel = dict(reclaim, name="ubuntu-latest upgrade", steps=[{"name": "Install", "conclusion": "cancelled"}], emptyStepCancelCount=2)
  self.assertIn("is not successful", self._mrr(dict(no_waiver, checks=[base_ok, reclaim, exec_cancel], runnerReclaimWaiver=waiver)))
  with _TD() as tmp:
   wf = Path(tmp) / "runner-reclaim-waiver.json"
   _wt(wf, _json.dumps(waiver))
   snap = dict(no_waiver, stateDir=tmp)
   self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge 704 --merge", probe=lambda *_a, **_k: dict(snap, checks=[base_ok])))
   self.assertFalse(_json.loads(_rt(wf)).get("consumedAt"))
   self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge 704 --merge", probe=lambda *_a, **_k: dict(snap, files=[{"path": "README.md"}])))
   self.assertFalse(_json.loads(_rt(wf)).get("consumedAt"))
   self.assertEqual("", self.guard.merge_before_ready_reason("gh pr merge 704 --merge", probe=lambda *_a, **_k: snap))
   self.assertTrue(_json.loads(_rt(wf)).get("consumedAt"))
   self.assertIn("second empty-step cancel", self._mrr(snap))
  for bad_snap in (
      dict(no_waiver, runnerReclaimWaiver=dict(waiver, prNumber=999)),
      dict({k: v for k, v in no_waiver.items() if k != "headRefOid"}, runnerReclaimWaiver=waiver),
      dict(no_waiver, runnerReclaimWaiver={k: v for k, v in waiver.items() if k != "prNumber"}),
      dict(no_waiver, runnerReclaimWaiver={k: v for k, v in waiver.items() if k != "headRefOid"}),
    ):
   self.assertIn("second empty-step cancel", self._mrr(bad_snap))
 def _job_fake(self, job_id: int, cancelled_node):
  def fake(args, *_rest, **_kwargs):
   if args[:2] == ["pr", "view"]:
    return _pr_view("PR_1", 205, [{"path": "install.py"}], status="CLEAN", repo="ShaftHQ/chaos-engine", baseRefName="main", reviewDecision=""), ""
   if args[:2] == ["api", f"repos/ShaftHQ/chaos-engine/actions/jobs/{job_id}"]:
    return {"id": job_id, "steps": [], "run_attempt": 1}, ""
   if "reviewThreads" in args[-1]:
    return _gql_files([{"path": "install.py"}], threads=True), ""
   return _gql_checks([_cr(_OFFLINE_NAME, required=True, databaseId=1001), cancelled_node]), ""
  return fake
 def test_live_merge_probe_fetches_job_steps_for_cancelled_installer_contract(self):
  self.guard._gh_json = self._job_fake(9901, _cr(_UBU_FRESH, conclusion="CANCELLED", databaseId=9901))
  snapshot = self.guard.live_merge_probe("205")
  self.assertEqual(205, snapshot.get("number"))
  self.assertEqual("https://github.com/ShaftHQ/chaos-engine/pull/205", snapshot.get("url"))
  reason = self._mrr(snapshot)
  self.assertIn("runner reclaim", reason)
  self.assertIn("pending a rerun", reason)
 def test_cancelled_installer_contract_with_unstarted_steps_counts_as_empty_reclaim(self):
  check = _chk(_UBU_FRESH, conclusion="CANCELLED", steps=[{"name": "Set up job", "started_at": None, "completed_at": None}])
  self.assertIn("runner reclaim", self._mrr(ready(files=[{"path": "install.py"}], checks=[check])))
 def test_live_merge_probe_falls_back_to_details_url_job_id(self):
  original_marked = self.guard._marked_required_checks
  details = "https://github.com/ShaftHQ/chaos-engine/actions/runs/1/job/98765"
  self.guard._gh_json = self._job_fake(98765, _cr(_UBU_FRESH, conclusion="CANCELLED", detailsUrl=details))
  self.guard._marked_required_checks = lambda *a, **k: (
      [_chk(_OFFLINE_NAME, databaseId=1001, isRequired=True), _chk(_UBU_FRESH, conclusion="CANCELLED", detailsUrl=details, isRequired=False)],
      "",
    )
  try:
   reason = self._mrr(self.guard.live_merge_probe("205"))
   self.assertIn("runner reclaim", reason)
   self.assertIn("pending a rerun", reason)
  finally:
   self.guard._marked_required_checks = original_marked
 def test_superseded_check_failure_allows_merge_when_latest_passes_823(self):
  rng = "Release-note governance"
  checks = [
      _cr(rng, required=True, wf=rng, databaseId=200, startedAt="2026-12-12T06:17:40Z", completedAt="2026-12-12T06:17:56Z"),
      _cr(rng, conclusion="FAILURE", required=True, wf=rng, databaseId=100, startedAt="2026-12-12T06:13:10Z", completedAt="2026-12-12T06:13:29Z"),
    ]
  collapsed = self.guard.checks_from_rollup_contexts(checks)
  self.assertEqual(1, len(collapsed))
  self.assertEqual("SUCCESS", collapsed[0]["conclusion"])
  self.assertEqual("", self._mrr(ready(checks=collapsed)))
  t0, t1 = "2026-12-12T06:13:29Z", "2026-12-12T06:17:56Z"
  self.assertEqual("", self._mrr(ready(checks=[_chk(rng, conclusion="FAILURE", completedAt=t0), _chk(rng, completedAt=t1)])))
  self.assertIn("is not successful", self._mrr(ready(checks=[_chk(rng, completedAt=t0), _chk(rng, conclusion="FAILURE", completedAt=t1)])))
  self.assertIn("has not finished", self._mrr(ready(checks=[_chk(rng, conclusion="FAILURE", completedAt=t0), _chk(rng, status="IN_PROGRESS", conclusion="", startedAt="2026-12-12T06:17:00Z", completedAt="0001-01-01T00:00:00Z")])))
  self.assertIn("has not finished", self._mrr(ready(checks=[_chk(rng, status="QUEUED", conclusion=""), _chk(rng, completedAt=t0)])))
  self.assertIn("has not finished", self._mrr(ready(checks=[_chk("CI", databaseId=100, completedAt="2026-12-12T06:15:00Z"), _chk("CI", status="IN_PROGRESS", conclusion="", databaseId=200, startedAt="2026-12-12T06:11:00Z")])))
  collapsed_ctx = self.guard._collapse_superseded_checks([
      {"context": "ci/external", "name": "", "state": "SUCCESS", "createdAt": "2026-12-12T06:20:00+02:00"},
      {"context": "ci/external", "name": None, "state": "FAILURE", "createdAt": "2026-12-12T04:10:00Z"},
    ])
  self.assertEqual(1, len(collapsed_ctx))
  self.assertEqual("SUCCESS", collapsed_ctx[0]["state"])
  distinct_wf = self.guard._collapse_superseded_checks([
      _chk("lint", conclusion="FAILURE", workflowName="WF-A", completedAt="2026-12-12T06:00:00Z"),
      _chk("lint", workflowName="WF-B", completedAt="2026-12-12T06:01:00Z"),
    ])
  self.assertEqual(2, len(distinct_wf))
  req_kept = self.guard._collapse_superseded_checks([_chk("Req", conclusion="FAILURE", isRequired=True, completedAt="2026-12-12T06:00:00Z"), _chk("Req", completedAt="2026-12-12T06:05:00Z")])
  self.assertIs(True, req_kept[0].get("isRequired"))
  nonreq_not_copied = self.guard._collapse_superseded_checks([_chk("Unmarked", conclusion="FAILURE", isRequired=False, completedAt="2026-12-12T06:00:00Z"), _chk("Unmarked", completedAt="2026-12-12T06:05:00Z")])
  self.assertNotIn("isRequired", nonreq_not_copied[0])
  reclaim_snap = ready(checks=[_chk("CI", conclusion="CANCELLED", completedAt="2026-12-12T06:00:00Z", steps=[]), _chk("CI", completedAt="2026-12-12T06:05:00Z")])
  self.assertFalse(self.guard._snapshot_has_confirmed_reclaim(reclaim_snap))
  import inspect
  src = inspect.getsource(self.guard._marked_required_checks)
  for field in ("startedAt", "completedAt", "createdAt"):
   self.assertIn(field, src)
class WatchPrChecksTests(unittest.TestCase):
 """Tests for scripts/agents/watch_pr_checks.py via subprocess.run mocking."""
 @classmethod
 def setUpClass(cls):
  cls.wpc = load_module("watch_pr_checks", ROOT / "scripts" / "agents" / "watch_pr_checks.py")
 def _fake_gh(self, *, shas=("abc123",), states=None, checks=(), merged=(False,), check_rc=0, check_stderr="", recorded=None):
  si, ci, mi = [0], [0], [0]
  def fake(cmd, *, capture_output=False, text=False, timeout=None):
   if recorded is not None:
    recorded.append(list(cmd))
   if cmd[:3] == ["gh", "pr", "view"]:
    if "isMerged" in cmd:
     val = merged[min(mi[0], len(merged) - 1)]
     mi[0] += 1
     return mock.MagicMock(returncode=0, stdout=_json.dumps({"isMerged": val}), stderr="")
    if "headRefOid" in cmd:
     sha = shas[min(si[0], len(si) - 1)]
     si[0] += 1
     return mock.MagicMock(returncode=0, stdout=_json.dumps({"headRefOid": sha} if sha else {}), stderr="")
   if cmd[:3] == ["gh", "pr", "checks"]:
    if check_rc:
     return mock.MagicMock(returncode=check_rc, stdout="", stderr=check_stderr)
    payload = [{"name": "ci", "state": states[min(ci[0], len(states) - 1)], "bucket": ""}] if states else checks
    ci[0] += 1
    return mock.MagicMock(returncode=0, stdout=_json.dumps(payload), stderr="")
   return mock.MagicMock(returncode=1, stdout="", stderr="gh error")
  return fake
 def _run_main(self, *, pr_number="42", head_sha="abc123", checks=None, is_merged=False, until_merged=False, digest=False, interval=1, max_polls=1, sleep_fn=None) -> int:
  fake = self._fake_gh(shas=(head_sha,), checks=[] if checks is None else checks, merged=(is_merged,))
  with mock.patch("watch_pr_checks.subprocess.run", side_effect=fake):
   return self.wpc.main(["--pr", pr_number], _sleep=sleep_fn or (lambda n: None), _max_polls=max_polls)
 def test_green_exit_zero(self):
  self.assertEqual(0, self._run_main(checks=[{"name": "ci", "state": "SUCCESS", "bucket": ""}]))
 def test_red_exits_non_zero(self):
  self.assertEqual(1, self._run_main(checks=[{"name": "ci", "state": "FAILURE", "bucket": ""}]))
 def test_sha_change_skips_classification(self):
  with mock.patch("watch_pr_checks.subprocess.run", side_effect=self._fake_gh(shas=("abc123", "def456"), states=("FAILURE", "SUCCESS"))):
   self.assertEqual(0, self.wpc.main(["--pr", "42"], _sleep=lambda n: None, _max_polls=2))
 def test_gh_error_does_not_exit_zero(self):
  with mock.patch("watch_pr_checks.subprocess.run", side_effect=self._fake_gh(check_rc=1, check_stderr="rate limit exceeded")):
   self.assertEqual(1, self.wpc.main(["--pr", "42"], _sleep=lambda n: None, _max_polls=1))
 def test_closed_pr_not_merged_exits_non_zero(self):
  self.assertEqual(1, self._run_main(checks=[{"name": "ci", "state": "PENDING", "bucket": ""}], is_merged=False))
 def test_until_merged_exits_zero_after_merge(self):
  with mock.patch("watch_pr_checks.subprocess.run", side_effect=self._fake_gh(states=("SUCCESS",), merged=(True, False))):
   self.assertEqual(0, self.wpc.main(["--pr", "42", "--until-merged"], _sleep=lambda n: None, _max_polls=3))
 def test_until_merged_exits_non_zero_when_timeout(self):
  self.assertEqual(1, self._run_main(checks=[{"name": "ci", "state": "FAILURE", "bucket": ""}], is_merged=False, until_merged=True, max_polls=1))
 def test_digest_prints_on_first_green(self):
  with mock.patch("watch_pr_checks.subprocess.run", side_effect=self._fake_gh(states=("SUCCESS",))), mock.patch("watch_pr_checks.sys.stdout") as mock_stdout:
   self.wpc.main(["--pr", "42", "--digest"], _sleep=lambda n: None, _max_polls=1)
  output = "".join(str(call[0][0]) for call in mock_stdout.write.call_args_list)
  self.assertIn("GREEN", output)
  self.assertIn("abc123", output)
 def test_no_second_json_appended(self):
  """_gh_json must not append a second --json flag."""
  captured_cmds: list[list[str]] = []
  with mock.patch("watch_pr_checks.subprocess.run", side_effect=self._fake_gh(recorded=captured_cmds)):
   self.wpc.main(["--pr", "42"], _sleep=lambda n: None, _max_polls=1)
  for cmd in captured_cmds:
   for idx in [i for i, a in enumerate(cmd) if a == "--json"]:
    self.assertNotEqual(cmd[idx + 1] if idx + 1 < len(cmd) else "", "--json", f"--json appended twice in command: {cmd}")
 def test_interval_le_zero_raises_value_error(self):
  with self.assertRaises(ValueError):
   self.wpc.default_max_polls(0)
  with self.assertRaises(ValueError):
   self.wpc.default_max_polls(-1)
 def test_one_poll_no_sleep_network(self):
  """Verify the loop uses injected sleep and poll cap, no real network."""
  poll_count = [0]
  with mock.patch("watch_pr_checks.subprocess.run", side_effect=self._fake_gh(states=("FAILURE",))):
   exit_code = self.wpc.main(["--pr", "42"], _sleep=lambda n: poll_count.__setitem__(0, poll_count[0] + 1), _max_polls=1)
  self.assertEqual(1, exit_code)
  self.assertEqual(poll_count[0], 1)
 def test_overlay_pre_push_hoists_docs_drift_when_paths_omitted(self):
  opp = load_module("ce_opp_855", ROOT / "scripts/ci/overlay_pre_push.py", register=False)
  with _TD() as td:
   root = Path(td)
   with mock.patch.object(opp, "_offline_cached", return_value=[]), mock.patch.object(opp, "client_name_scrub_failures", return_value=[]), mock.patch.object(opp, "_upstream_changed_paths", return_value=["harness/runtime/foo.py"]) as up_mock, mock.patch.object(opp, "_docs_drift_failures", return_value=["docs_drift: unregistered env"]) as drift_mock:
    failures = opp.overlay_pre_push_failures(root, None)
  up_mock.assert_called_once_with(root)
  drift_mock.assert_called_once_with(root, ["harness/runtime/foo.py"])
  self.assertEqual(["docs_drift: unregistered env"], failures)
 def test_934_pr_check_waiver_bound_to_sha_and_pr_number(self):
  """#934 W2: optional failing CI check waived only when headRefOid and prNumber match waiver file."""
  gp = load()
  with _TD() as td:
   root = Path(td)
   waiver = root / ".chaos-engine-state" / "pr-check-waiver.json"
   _mk(waiver.parent)
   _wt(waiver, _json.dumps({"headRefOid": "abc123", "prNumber": 77, "reason": "owner macOS timeout override", "ownerApproved": True, "checks": ["macos-runner"]}))
   chk, other_chk = {"name": "macos-runner", "isRequired": False}, {"name": "linux-grid", "isRequired": False}
   state_dir = str(root / ".chaos-engine-state")
   self.assertTrue(gp._pr_check_waived(chk, {"headRefOid": "abc123", "number": 77, "stateDir": state_dir}))
   self.assertFalse(gp._pr_check_waived(chk, {"headRefOid": "def456", "number": 77, "stateDir": state_dir}))
   self.assertFalse(gp._pr_check_waived(chk, {"headRefOid": "abc123", "number": 78, "stateDir": state_dir}))
   self.assertFalse(gp._pr_check_waived(other_chk, {"headRefOid": "abc123", "number": 77, "stateDir": state_dir}))
   self.assertFalse(gp._pr_check_waived({"name": "macos-runner", "isRequired": True}, {"headRefOid": "abc123", "number": 77, "stateDir": state_dir}))
class StarvedMacOSAdvisoryMergeGateTests(unittest.TestCase):
 """D4-C (#1464): required-checks-aware merge gate + Standing Owner Rule #1 starved advisory macos-* grace."""
 @classmethod
 def setUpClass(cls):
  cls.guard = load()
 def _mrr(self, snapshot):
  return self.guard.merge_readiness_reason(snapshot)
 def test_1464_required_checks_green_advisory_macos_starved_allowed(self):
  req = _chk("Linux CI", isRequired=True)
  for chk in (
   _chk("iOS macOS-15 Zero-Secret xtool .ipa Build & Verify (#113)", conclusion="CANCELLED", isRequired=False),
   _chk("Core macos-15-intel", conclusion="TIMED_OUT", isRequired=False),
   _chk("macos-15 build", status="QUEUED", conclusion="", isRequired=False),
   _chk("macos-latest test", status="IN_PROGRESS", conclusion="", isRequired=False),
  ):
   with self.subTest(check=chk["name"], state=chk["conclusion"] or chk["status"]):
    self.assertEqual("", self._mrr(ready(checks=[req, chk], mergeStateStatus="UNSTABLE")))
 def test_1464_no_required_checks_linux_windows_green_advisory_macos_starved_allowed(self):
  base = [_chk("Linux C++20 Build", isRequired=False), _chk("Android APK Build", isRequired=False), _chk("Windows CI", isRequired=False)]
  starved = (
   _chk("iOS macOS-15 Zero-Secret xtool .ipa Build & Verify (#113)", conclusion="CANCELLED", isRequired=False),
   _chk("iOS macOS-15 Zero-Secret xtool .ipa Build & Verify (#113)", conclusion="TIMED_OUT", isRequired=False),
   _chk("macos-15 build", status="QUEUED", conclusion="", isRequired=False),
   _chk("macos-15 build", status="WAITING", conclusion="", isRequired=False),
   _chk("macos-15 build", status="PENDING", conclusion="", isRequired=False),
   _chk("macos-15 build", status="REQUESTED", conclusion="", isRequired=False),
   _chk("macos-15-intel", status="IN_PROGRESS", conclusion="", isRequired=False),
   {"context": "ci/macos-15", "state": "PENDING", "isRequired": False},
   {"context": "ci/macos-latest", "state": "EXPECTED", "isRequired": False},
  )
  for chk in starved:
   with self.subTest(check=chk):
    self.assertEqual("", self._mrr(ready(checks=[*base, chk], mergeStateStatus="UNSTABLE")))
 def test_1464_non_macos_failure_or_pending_still_refused(self):
  macos_starved = _chk("iOS macOS-15 Build", conclusion="CANCELLED", isRequired=False)
  for bad in (
   _chk("Linux CI", conclusion="FAILURE", isRequired=False),
   _chk("Windows CI", status="IN_PROGRESS", conclusion="", isRequired=False),
   _chk("Linux CI", status="QUEUED", conclusion="", isRequired=False),
   _chk("Windows CI", conclusion="CANCELLED", isRequired=False),
   _chk("Linux CI", conclusion="TIMED_OUT", isRequired=False),
  ):
   with self.subTest(bad=bad):
    reason = self._mrr(ready(checks=[_chk("Android CI", isRequired=False), bad, macos_starved]))
    self.assertIn(bad["name"], reason)
 def test_1464_required_or_failed_macos_still_refused(self):
  linux_ok = _chk("Linux CI", isRequired=False)
  req_linux = _chk("Linux CI", isRequired=True)
  for snap in (
   ready(checks=[req_linux, _chk("macos-15", conclusion="FAILURE", isRequired=True)]),
   ready(checks=[req_linux, _chk("macos-15", conclusion="CANCELLED", isRequired=True)]),
   ready(checks=[req_linux, _chk("macos-15", conclusion="TIMED_OUT", isRequired=True)]),
   ready(checks=[req_linux, _chk("macos-15", status="QUEUED", conclusion="", isRequired=True)]),
   ready(checks=[linux_ok, _chk("iOS macOS-15 Build", conclusion="FAILURE", isRequired=False)]),
   ready(checks=[linux_ok, _chk("macos-15", conclusion="ACTION_REQUIRED", isRequired=False)]),
   ready(checks=[linux_ok, _chk("macos-15", conclusion="STARTUP_FAILURE", isRequired=False)]),
   ready(checks=[linux_ok, _chk("macos-15", conclusion="STALE", isRequired=False)]),
   ready(checks=[linux_ok, {"context": "ci/macos-15", "state": "FAILURE", "isRequired": False}]),
   ready(checks=[linux_ok, {"context": "ci/macos-15", "state": "ERROR", "isRequired": False}]),
  ):
   with self.subTest(check=snap["checks"][1]):
    self.assertNotEqual("", self._mrr(snap))
 def test_1464_unmarked_zero_non_macos_combined_installer_empty_unresolved_refused(self):
  linux_ok = _chk("Linux CI", isRequired=False)
  unmarked = self._mrr(ready(checks=[_chk("Linux CI"), _chk("macos-15", conclusion="CANCELLED")]))
  self.assertIn("unmarked check", unmarked)
  only_macos = self._mrr(ready(checks=[_chk("macos-15", conclusion="CANCELLED", isRequired=False)]))
  self.assertIn("no passing non-macOS check yet", only_macos)
  skipped_linux = self._mrr(ready(checks=[_chk("Linux CI", conclusion="SKIPPED", isRequired=False), _chk("macos-15", conclusion="CANCELLED", isRequired=False)]))
  self.assertIn("no passing non-macOS check yet", skipped_linux)
  for name in (
   "ubuntu-latest + macos-15", "windows-macos-15", "android-macos-15", "notmacos-15",
   "macos-15-ubuntu24", "ubuntu24-macos-15", "macos-15 (ubuntu22.04)", "macos-15-windows2022",
   "macos-15 win11", "macos-15 linux64", "macos-15-and-manylinux", "macos-15 android34",
   "macos-15 freebsd", "macos-15 wasm", "macos-15 cros",
   "lint-macos-config", "test-macos-parser", "verify-macos-plist-schema", "docs / macos-install-guide", "macos-release-notes",
  ):
   with self.subTest(name=name):
    self.assertIn(name, self._mrr(ready(checks=[linux_ok, _chk(name, conclusion="CANCELLED", isRequired=False)])))
  self.assertIn("macos-15", self._mrr(ready(checks=[linux_ok, _chk("macos-15", conclusion="CANCELLED", workflowName="Linux CI", isRequired=False)])))
  self.assertEqual("", self._mrr(ready(checks=[linux_ok, _chk("macos-15", conclusion="CANCELLED", workflowName="Linux & macOS CI", isRequired=False)])))
  self.assertNotEqual("", self._mrr(ready(checks=[linux_ok, _chk("macos-15", status="QUEUED", conclusion="", state="UNKNOWN", isRequired=False)])))
  self.assertFalse(self.guard._snapshot_has_confirmed_reclaim(ready(checks=[linux_ok, _chk("macos-15", conclusion="CANCELLED", isRequired=False)])))
  inst_macos = _chk("macos-latest upgrade empty", conclusion="CANCELLED", workflowName=_INST_WF, isRequired=False)
  self.assertIn(_INST_WF, self._mrr(ready(checks=[linux_ok, inst_macos], files=["install.py"])))
  self.assertIn("CI checks have not finished", self._mrr(ready(checks=[])))
  self.assertIn("review comments are still open", self._mrr(ready(checks=[linux_ok, _chk("macos-15", conclusion="CANCELLED", isRequired=False)], unresolved=1)))
 def test_1464_live_probe_head_oid_drift_and_missing_oid_fail_closed(self):
  def _make_fake(pages):
   idx = [0]
   def fake(args, *_a, **_k):
    if args[:2] == ["pr", "view"]:
     return _pr_view("PR_121", 121, [{"path": "README.md"}], status="UNSTABLE", repo="AutomatestHQ/chaos-vr", headRefOid="5ac3785d"), ""
    if "reviewThreads" in args[-1]:
     return _gql_files([{"path": "README.md"}], threads=True), ""
    oid, has_next, cursor = pages[min(idx[0], len(pages) - 1)]
    idx[0] += 1
    page_info = {"hasNextPage": has_next, **({"endCursor": cursor} if cursor else {})}
    commit = {"statusCheckRollup": {"contexts": {"pageInfo": page_info, "nodes": [_cr("Linux CI", required=False)]}}}
    if oid is not None:
     commit["oid"] = oid
    return {"data": {"repository": {"pullRequest": {"commits": {"nodes": [{"commit": commit}]}}}}}, ""
   return fake
  old = self.guard._gh_json
  try:
   for label, pages, needle in (
    ("mismatch_p1", [("9999dead", False, "")], "PR head commit changed"),
    ("missing_p1", [(None, False, "")], "PR head commit could not be verified"),
    ("empty_p1", [("", False, "")], "PR head commit could not be verified"),
    ("drift_p2", [("5ac3785d", True, "C1"), ("deadbeef", False, "")], "PR head commit changed"),
    ("missing_p2", [("5ac3785d", True, "C1"), ("", False, "")], "PR head commit could not be verified"),
   ):
    with self.subTest(case=label):
     self.guard._gh_json = _make_fake(pages)
     self.assertIn(needle, self._mrr(self.guard.live_merge_probe("121")))
  finally:
   self.guard._gh_json = old
 def test_1464_delivery_cycle_documents_starved_macos_grace(self):
  cycle = _rt(references_root(ROOT) / "delivery-cycle.md")
  self.assertIn("Standing Owner Rule #1", cycle)
  self.assertIn("macos-*", cycle)
  self.assertIn("isRequired: false", cycle)
 def test_1464_subprocess_e2e_guard_pretooluse_with_fake_gh(self):
  """Real subprocess PreToolUse E2E through guard.py + fake gh binary on PATH."""
  fake_gh_code = (
   f"#!{sys.executable}\n"
   "import json, os, sys\n"
   "cfg = json.loads(open(os.environ['CE_E2E_SCENARIO'], encoding='utf-8').read())\n"
   "argv = sys.argv[1:]\n"
   "files = cfg.get('files', [{'path': 'README.md'}])\n"
   "if argv[:2] == ['pr', 'view']:\n"
   " print(json.dumps({'id': 'PR_121', 'url': 'https://github.com/AutomatestHQ/chaos-vr/pull/121', 'mergeStateStatus': cfg.get('mergeStateStatus', 'UNSTABLE'), 'baseRefName': 'main', 'reviewDecision': '', 'headRefOid': '5ac3785d', 'files': files, 'statusCheckRollup': cfg.get('restRollup', [])}))\n"
   " sys.exit(0)\n"
   "q = argv[-1] if argv else ''\n"
   "if 'reviewThreads' in q:\n"
   " threads = [{'id': 'T1', 'isResolved': False, 'path': 'README.md', 'line': 1, 'comments': {'nodes': [{'author': {'__typename': 'User', 'login': 'rev'}, 'body': 'fix'}]}}]*cfg.get('unresolved', 0)\n"
   " print(json.dumps({'data': {'repository': {'pullRequest': {'files': {'pageInfo': {'hasNextPage': False}, 'nodes': files}, 'reviewThreads': {'pageInfo': {'hasNextPage': False}, 'nodes': threads}, 'comments': {'pageInfo': {'hasNextPage': False}, 'nodes': []}}}}}))\n"
   " sys.exit(0)\n"
   "if cfg.get('gqlCheckError'):\n"
   " sys.exit(1)\n"
   "ctx = {'pageInfo': {'hasNextPage': False}, 'nodes': cfg['nodes']}\n"
   "commit = {'statusCheckRollup': {'contexts': ctx}}\n"
   "if 'commitOid' not in cfg or cfg['commitOid'] is not None:\n"
   " commit['oid'] = cfg.get('commitOid', '5ac3785d')\n"
   "print(json.dumps({'data': {'repository': {'pullRequest': {'commits': {'nodes': [{'commit': commit}]}}}}}))\n"
  )
  guard_py = str(hooks_root(ROOT) / "guard.py")
  linux_ok = _cr("Linux C++20 & Brand Check", required=False)
  android_ok = _cr("Android APK Check", required=False)
  cases = [
   ("allow_starved_advisory_macos", {"nodes": [linux_ok, android_ok, _cr("iOS macOS-15 Zero-Secret xtool .ipa Build & Verify (#113)", conclusion="CANCELLED", required=False)]}, 0, ""),
   ("refuse_failed_macos", {"nodes": [linux_ok, android_ok, _cr("iOS macOS-15 Zero-Secret xtool .ipa Build & Verify (#113)", conclusion="FAILURE", required=False)]}, 2, "is not successful"),
   ("refuse_pending_linux", {"nodes": [_cr("Linux C++20", status="IN_PROGRESS", conclusion="", required=False), _cr("iOS macOS-15", conclusion="CANCELLED", required=False)]}, 2, "has not finished"),
   ("refuse_required_macos_cancelled", {"nodes": [_cr("Linux C++20", required=True), _cr("iOS macOS-15", conclusion="CANCELLED", required=True)]}, 2, "is not successful"),
   ("refuse_unresolved_thread", {"unresolved": 1, "nodes": [linux_ok, _cr("iOS macOS-15", conclusion="CANCELLED", required=False)]}, 2, "review comments are still open"),
   ("refuse_head_oid_drift", {"commitOid": "deadbeef", "nodes": [linux_ok, _cr("iOS macOS-15", conclusion="CANCELLED", required=False)]}, 2, "PR head commit changed"),
   ("refuse_missing_head_oid", {"commitOid": None, "nodes": [linux_ok, _cr("iOS macOS-15", conclusion="CANCELLED", required=False)]}, 2, "PR head commit could not be verified"),
   ("refuse_unmarked_rest_fallback", {"gqlCheckError": True, "restRollup": [_chk("Linux C++20"), _chk("iOS macOS-15", conclusion="CANCELLED")], "nodes": []}, 2, "unmarked check"),
   ("refuse_installer_diff_macos", {"files": [{"path": "install.py"}], "nodes": [linux_ok, _cr("macos-latest upgrade empty", conclusion="CANCELLED", wf=_INST_WF, required=False)]}, 2, _INST_WF),
  ]
  with _TD() as td:
   tmp = Path(td)
   bin_dir = tmp / "bin"
   _mk(bin_dir)
   gh_py = bin_dir / "gh"
   _wt(gh_py, fake_gh_code)
   gh_py.chmod(0o755)
   if os.name == "nt":
    _wt(bin_dir / "gh.cmd", f'@"{sys.executable}" "%~dp0gh" %*\r\n')
   work = tmp / "repo"
   _mk(work)
   for label, scenario, want_rc, needle in cases:
    with self.subTest(case=label):
     sc_path = tmp / f"{label}.json"
     _wt(sc_path, _json.dumps(scenario))
     env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}", "CE_E2E_SCENARIO": str(sc_path), "CHAOS_ENGINE_STATE_DIR": str(tmp / f"state-{label}"), "CHAOS_ENGINE_HOST": "grok"}
     payload = _json.dumps({"hook_event_name": "PreToolUse", "cwd": str(work), "session_id": f"e2e-1464-{label}", "tool_name": "Bash", "tool_input": {"command": "gh pr merge 121 --merge --match-head-commit 5ac3785d"}})
     res = subprocess.run([sys.executable, guard_py], input=payload, cwd=str(work), env=env, capture_output=True, text=True, timeout=30, check=False)
     self.assertEqual(want_rc, res.returncode, f"{label}: stdout={res.stdout!r} stderr={res.stderr!r}")
     if needle:
      self.assertIn(needle, res.stdout + res.stderr)
 def test_1471_runs_on_and_job_labels_macos_without_name_token(self):
  """#1471: CodeQL SAST (swift) with labels=['macos-15'] or runsOn='macos-15' waived only when advisory+starved."""
  linux_ok = _chk("Linux CI", isRequired=False)
  for chk in (
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, labels=["macos-15"]),
   _chk("CodeQL SAST (swift)", status="IN_PROGRESS", conclusion="", isRequired=False, labels=["macos-15"]),
   _chk("CodeQL SAST (swift)", conclusion="CANCELLED", isRequired=False, labels=["macos-15"]),
   _chk("CodeQL SAST (swift)", conclusion="TIMED_OUT", isRequired=False, runsOn="macos-15"),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, runs_on=["macos-15-intel"]),
  ):
   with self.subTest(check=chk):
    self.assertEqual("", self._mrr(ready(checks=[linux_ok, chk], mergeStateStatus="UNSTABLE")))
  for bad in (
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, labels=["ubuntu-latest"]),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, labels=["ubuntu-latest", "macos-15"]),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, labels=["self-hosted", "macos-15"]),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, labels=["macos-15", "custom-pool"]),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, labels=["macos-15", 123]),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, labels=["${{ matrix.os }}", "macos-15"]),
   _chk("CodeQL SAST (swift)", conclusion="FAILURE", isRequired=False, labels=["macos-15"]),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=True, labels=["macos-15"]),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", labels=["macos-15"]),
   _chk("ubuntu + swift", status="QUEUED", conclusion="", isRequired=False, labels=["macos-15"]),
   _chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", workflowName="Linux CI", isRequired=False, labels=["macos-15"]),
  ):
   with self.subTest(bad=bad):
    self.assertNotEqual("", self._mrr(ready(checks=[linux_ok, bad], mergeStateStatus="UNSTABLE")))
  self.assertIn("no passing non-macOS check yet", self._mrr(ready(checks=[_chk("CodeQL SAST (swift)", status="QUEUED", conclusion="", isRequired=False, labels=["macos-15"])])))
  self.assertIn(_INST_WF, self._mrr(ready(checks=[linux_ok, _chk("swift upgrade empty", conclusion="CANCELLED", workflowName=_INST_WF, isRequired=False, labels=["macos-15"])], files=["install.py"])))
 def test_1471_live_probe_and_subprocess_e2e_fetches_job_labels(self):
  """#1471: live_merge_probe & real guard.py subprocess fetch /actions/jobs/{id} labels and block spoofing."""
  orig_gh = self.guard._gh_json
  try:
   for job_resp, want_allow in (
    ({"id": 7701, "name": "CodeQL SAST (swift)", "head_sha": "c975620d", "labels": ["macos-15"]}, True),
    ({"id": 7701, "name": "CodeQL SAST (swift)", "head_sha": "deadbeef", "labels": ["macos-15"]}, False),
    ({"id": 7701, "name": "Other MacOS Job", "head_sha": "c975620d", "labels": ["macos-15"]}, False),
    ({"id": 7701, "name": "CodeQL SAST (swift)", "head_sha": "c975620d", "labels": ["ubuntu-latest"]}, False),
    (None, False),
   ):
    def fake(args, *_a, _resp=job_resp, **_k):
     if args[:2] == ["pr", "view"]:
      return _pr_view("PR_129", 129, [{"path": "ios-player/App.swift"}], status="UNSTABLE", repo="AutomatestHQ/chaos-vr", headRefOid="c975620d"), ""
     if args[:2] == ["api", "repos/AutomatestHQ/chaos-vr/actions/jobs/7701"]:
      return (_resp, "") if _resp is not None else (None, "gh error")
     if "reviewThreads" in args[-1]:
      return _gql_files([{"path": "ios-player/App.swift"}], threads=True), ""
     doc = _gql_checks([_cr("Linux CI", required=False, databaseId=7700), _cr("CodeQL SAST (swift)", status="QUEUED", conclusion="", required=False, wf="Security & CodeQL SAST", databaseId=7701)])
     doc["data"]["repository"]["pullRequest"]["commits"]["nodes"][0]["commit"]["oid"] = "c975620d"
     return doc, ""
    self.guard._gh_json = fake
    snap = self.guard.live_merge_probe("129")
    reason = self._mrr(snap)
    if want_allow:
     self.assertEqual("", reason)
    else:
     self.assertIn("CodeQL SAST (swift)", reason)
   def fake_spoof_url(args, *_a, **_k):
    if args[:2] == ["pr", "view"]:
     return _pr_view("PR_129", 129, [{"path": "README.md"}], status="UNSTABLE", repo="AutomatestHQ/chaos-vr", headRefOid="c975620d"), ""
    if args[:2] == ["api", "repos/AutomatestHQ/chaos-vr/actions/jobs/7701"]:
     return {"id": 7701, "name": "CodeQL SAST (swift)", "head_sha": "c975620d", "labels": ["macos-15"]}, ""
    if "reviewThreads" in args[-1]:
     return _gql_files([{"path": "README.md"}], threads=True), ""
    doc = _gql_checks([_cr("Linux CI", required=False, databaseId=7700), _cr("CodeQL SAST (swift)", status="QUEUED", conclusion="", required=False, detailsUrl="https://evil.example/other/repo/actions/runs/1/job/7701")])
    doc["data"]["repository"]["pullRequest"]["commits"]["nodes"][0]["commit"]["oid"] = "c975620d"
    return doc, ""
   self.guard._gh_json = fake_spoof_url
   self.assertIn("CodeQL SAST (swift)", self._mrr(self.guard.live_merge_probe("129")))
  finally:
   self.guard._gh_json = orig_gh
  fake_gh = (
   f"#!{sys.executable}\n"
   "import json, os, sys\n"
   "cfg = json.loads(open(os.environ['CE_E2E_1471'], encoding='utf-8').read())\n"
   "a = sys.argv[1:]\n"
   "if a[:2] == ['pr', 'view']:\n"
   " print(json.dumps(cfg['view'])); sys.exit(0)\n"
   "if a[:2] == ['api', 'repos/AutomatestHQ/chaos-vr/actions/jobs/7701']:\n"
   " if cfg.get('jobErr'): sys.exit(1)\n"
   " print(json.dumps({'id': 7701, 'name': 'CodeQL SAST (swift)', 'head_sha': 'c975620d', 'labels': cfg['labels']})); sys.exit(0)\n"
   "if 'reviewThreads' in (a[-1] if a else ''):\n"
   " print(json.dumps(cfg['threads'])); sys.exit(0)\n"
   "print(json.dumps(cfg['checks']))\n"
  )
  guard_py = str(hooks_root(ROOT) / "guard.py")
  chk_doc = _gql_checks([_cr("CodeQL SAST (python)", required=False, wf="Security & CodeQL SAST", databaseId=7700), _cr("CodeQL SAST (swift)", status="QUEUED", conclusion="", required=False, wf="Security & CodeQL SAST", databaseId=7701)])
  chk_doc["data"]["repository"]["pullRequest"]["commits"]["nodes"][0]["commit"]["oid"] = "c975620d"
  base_cfg = {"view": _pr_view("PR_129", 129, [{"path": "README.md"}], status="UNSTABLE", repo="AutomatestHQ/chaos-vr", baseRefName="main", reviewDecision="", headRefOid="c975620d"), "threads": _gql_files([{"path": "README.md"}], threads=True), "checks": chk_doc}
  with _TD() as td:
   tmp = Path(td); bdir = tmp / "bin"; work = tmp / "repo"; _mk(bdir); _mk(work)
   gh_py = bdir / "gh"; _wt(gh_py, fake_gh); gh_py.chmod(0o755)
   if os.name == "nt":
    _wt(bdir / "gh.cmd", f'@"{sys.executable}" "%~dp0gh" %*\r\n')
   for lbl, extra, want_rc in (("macos_label", {"labels": ["macos-15"]}, 0), ("ubuntu_label", {"labels": ["ubuntu-latest"]}, 2), ("job_api_err", {"jobErr": True}, 2)):
    sc = tmp / f"{lbl}.json"; _wt(sc, _json.dumps({**base_cfg, **extra}))
    env = {**os.environ, "PATH": f"{bdir}{os.pathsep}{os.environ.get('PATH', '')}", "CE_E2E_1471": str(sc), "CHAOS_ENGINE_STATE_DIR": str(tmp / f"st-{lbl}"), "CHAOS_ENGINE_HOST": "grok"}
    payload = _json.dumps({"hook_event_name": "PreToolUse", "cwd": str(work), "session_id": f"e2e-1471-{lbl}", "tool_name": "Bash", "tool_input": {"command": "gh pr merge 129 --merge --match-head-commit c975620d"}})
    res = subprocess.run([sys.executable, guard_py], input=payload, cwd=str(work), env=env, capture_output=True, text=True, timeout=30, check=False)
    self.assertEqual(want_rc, res.returncode, f"{lbl}: out={res.stdout!r} err={res.stderr!r}")
if __name__ == "__main__":
 unittest.main()
