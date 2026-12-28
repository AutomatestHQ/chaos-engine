"""#623: one shell retrieve nudge, benign commands pass, Tier-A still denies."""
from __future__ import annotations
from tests.support import ROOT, _TD, load_mod, _rt, _wt
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock
def _load(name: str, relative: str):
 path = ROOT / relative; return load_mod(name, path)
def _read(gate, project: Path, command: str, session_id):
 return gate.file_read_block_reason(project=project, event_name="PreToolUse", tool_name="Bash", tool_input={"command": command}, commands=(command,), session_id=session_id, )
class RetrieveSoftNudgeTest(unittest.TestCase):
 def setUp(self):
  self.tmp = _TD()
  self.project = Path(self.tmp.name)
  _wt(self.project / "a.py", "a\n")
  _wt(self.project / "b.py", "b\n")
  self.gate = _load("ce_issue_623_retrieve", "harness/hooks/retrieve_justification.py", )
 def tearDown(self):
  self.tmp.cleanup()
 def test_shell_blocks_once_then_passes(self):
  command = "cat a.py b.py"
  first = _read(self.gate, self.project, command, "s623")
  self.assertIsNotNone(first)
  self.assertIn("next command will pass through", first)
  self.assertIsNone(_read(self.gate, self.project, command, "s623"))
  self.assertIsNone(_read(self.gate, self.project, "cat a.py", "one-file"))
 def test_retrieved_session_passes_with_missing_id(self):
  self.gate._mark_session(self.project, "grok-host", retrieved=True)
  self.assertIsNone(_read(self.gate, self.project, "cat a.py b.py", None))
 def test_benign_shell_never_blocks(self):
  with mock.patch.object(self.gate, "project_index_state", return_value="ok"):
   for command in ("git diff HEAD | head -n 80", "pkill -f llama-server", "ps aux | grep qwen", "git log -n 5", ):
    with self.subTest(command=command):
     self.assertIsNone(_read(self.gate, self.project, command, "benign"))
 def test_delete_guard_stays_hard_deny(self):
  delete = _load("ce_issue_623_delete", "harness/runtime/delete_guard.py")
  repo = self.project / "repo"
  repo.mkdir()
  subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, capture_output=True)
  _wt(repo / "u.txt", "u\n")
  home = self.project / "home"
  home.mkdir()
  command = f"rm -rf {repo}"
  with mock.patch.object(delete, "DEFAULT_ALLOW", ()), mock.patch.dict(os.environ, {"HOME": str(home), "XDG_STATE_HOME": str(home / "state")}):
   first = delete.block_reason(command, self.project, self.project)
   second = delete.block_reason(command, self.project, self.project)
  self.assertIn("Delete guard", first)
  self.assertEqual(first, second)
  self.assertNotIn("pass through", first)
 def test_issue_766_antigravity_conversation_id_session_fallback(self):
  import json
  clean_env = {
 key: value
 for key, value in os.environ.items()
 if key not in {"CHAOS_ENGINE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"}
 }
  with mock.patch.dict(os.environ, {**clean_env, "ANTIGRAVITY_CONVERSATION_ID": "ag-conv-766"}, clear=True):
   self.assertEqual("ag-conv-766", self.gate._session_key(None))
   self.assertEqual("ag-conv-766", self.gate._session_key(""))
   self.assertEqual("ag-conv-766", self.gate._receipt_session({}, ""))
   self.gate.record_store_outcome(self.project, "graphify", "skipped", "q", "", "no-index")
   payload = json.loads(_rt(self.project / ".chaos-engine-state" / "retrieve-justification.json"))
   self.assertTrue((payload.get("sessions") or {}).get("ag-conv-766", {}).get("retrieved"))
   self.assertIsNone(self.gate.session_retrieve_gap(self.project, "ag-conv-766"))
  with mock.patch.dict(
 os.environ,
 {**clean_env, "CHAOS_ENGINE_SESSION_ID": "ce-sid-1", "ANTIGRAVITY_CONVERSATION_ID": "ag-conv-766"},
 clear=True,
 ):
   self.assertEqual("ce-sid-1", self.gate._session_key(None))
  user_paths = _load("ce_issue_766_user_paths", "harness/runtime/user_paths.py")
  with mock.patch.dict(sys.modules, {"runtime.user_paths": user_paths, "user_paths": user_paths}):
   plan_model = _load("ce_issue_766_plan_model", "harness/runtime/plan_model.py")
   task_ledger = _load("ce_issue_766_task_ledger", "harness/runtime/task_ledger.py")
   with mock.patch.dict(os.environ, {**clean_env, "ANTIGRAVITY_CONVERSATION_ID": "ag-conv-766"}, clear=True):
    self.assertEqual("ag-conv-766", user_paths.resolve_env_session_id())
    self.assertEqual("ag-conv-766", plan_model._resolve_session_id())
    tasks_dir = self.project / "tasks"
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TASKS_DIR": str(tasks_dir)}):
     row = task_ledger.record("ag-task", "plan")
    self.assertEqual("ag-conv-766", row.get("session_id"))
  with mock.patch.dict(sys.modules):
   sys.modules.pop("runtime.user_paths", None)
   sys.modules.pop("user_paths", None)
   standalone_ledger = _load("ce_issue_766_task_ledger_standalone", "harness/runtime/task_ledger.py")
   with mock.patch.dict(os.environ, {**clean_env, "ANTIGRAVITY_CONVERSATION_ID": "ag-conv-standalone"}, clear=True):
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TASKS_DIR": str(self.project / "tasks2")}):
     row2 = standalone_ledger.record("ag-task-2", "plan")
    self.assertEqual("ag-conv-standalone", row2.get("session_id"))
  tool_mod = _load("ce_issue_766_tool", "harness/tool.py")
  retrieve_rt = _load("ce_issue_766_retrieve_rt", "harness/runtime/retrieve.py")
  installed = ROOT / "harness"
  with _TD() as td2:
   p2 = Path(td2)
   state_dir = p2 / ".chaos-engine-state"
   state_dir.mkdir(parents=True)
   _wt(p2 / "src.py", "x = 1\n")
   rj = state_dir / "retrieve-justification.json"
   _wt(rj, json.dumps({"schemaVersion": 1, "awaitingReceipt": "stale-sid", "sessions": {}}))
   with mock.patch.dict(os.environ, {**clean_env, "ANTIGRAVITY_CONVERSATION_ID": "ag-conv-rt"}, clear=True):
    with mock.patch.object(tool_mod, "_resolve_invocation_project", return_value=(p2, "git")):
     tool_mod._record_store_output(installed, "graphify", "src.py:1\n")
    rj_data = json.loads(_rt(rj))
    self.assertTrue((rj_data.get("sessions") or {}).get("ag-conv-rt", {}).get("retrieved"))
   _wt(rj, json.dumps({"schemaVersion": 1, "awaitingReceipt": "stale-sid", "sessions": {}}))
   with mock.patch.dict(os.environ, {**clean_env, "ANTIGRAVITY_CONVERSATION_ID": "ag-conv-rt2"}, clear=True):
    retrieve_rt._record_store_outcome(p2, "graphify", "skipped", "q", "", "no-index")
    rj_data2 = json.loads(_rt(rj))
    self.assertTrue((rj_data2.get("sessions") or {}).get("ag-conv-rt2", {}).get("retrieved"))
 def test_issue_790_find_primaries_and_gh_run_download_forensics(self):
  cmd_tmp = "gh run download 48618193613 -R ShaftHQ/SHAFT_ENGINE -D /tmp/gh-8316 && find /tmp/gh-8316 -maxdepth 3 -type f -name '*.txt'"
  with mock.patch.object(self.gate, "project_index_state", return_value="ok"):
   self.assertIsNone(_read(self.gate, self.project, cmd_tmp, "s790-tmp"))
   self.assertIsNotNone(_read(self.gate, self.project, "find . -type f", "s790-dot"))
   self.assertIsNotNone(_read(self.gate, self.project, "find src -type f", "s790-src"))
   self.assertEqual([], self.gate._find_start_paths(["-type", "f", "-maxdepth", "3"]))
   self.assertEqual(["/tmp/gh-8316"], self.gate._find_start_paths(["-L", "/tmp/gh-8316", "-maxdepth", "3", "-type", "f"]))
 def test_issue_789_cross_repo_target_resolves_target_repo_retrieve_state(self):
  with _TD() as td:
   base = Path(td)
   repo_a = base / "repoA"
   repo_b = base / "repoB"
   (repo_a / ".git").mkdir(parents=True)
   (repo_b / ".chaos-engine").mkdir(parents=True)
   _wt(repo_b / ".chaos-engine" / "install.py", "# install\n")
   _wt(repo_b / ".chaos-engine" / "tool.py", "# tool\n")
   (repo_b / "src").mkdir(parents=True)
   target_b = repo_b / "src" / "foo.py"
   _wt(target_b, "x = 1\n")
   resolved = self.gate.target_project_root(repo_a, {"file_path": str(target_b)}, ())
   self.assertEqual(repo_b.resolve(), resolved)
   self.gate.record_store_outcome(repo_a, "graphify", "used", "q", "README.md:1", "hits", session_id="s789")
   blocked = self.gate.impact_edit_block_reason(
 project=resolved,
 event_name="PreToolUse",
 tool_name="Edit",
 session_id="s789",
 tool_input={"file_path": str(target_b)},
 )
   self.assertIsNotNone(blocked)
   self.gate.record_store_outcome(repo_b, "graphify", "used", "foo", "src/foo.py:1", "hits", session_id="s789")
   cleared = self.gate.impact_edit_block_reason(
 project=resolved,
 event_name="PreToolUse",
 tool_name="Edit",
 session_id="s789",
 tool_input={"file_path": str(target_b)},
 )
   self.assertIsNone(cleared)
 def test_issue_790_downloads_job_log_does_not_exempt_quoted_search(self):
  import json
  with _TD() as td:
   project = Path(td)
   (project / "src").mkdir()
   _wt(project / "src" / "x.py", "x = 1\n")
   (project / "graphify-out").mkdir()
   (project / "graphify-out" / "graph.json").write_text(
 json.dumps({"nodes": [{"id": "src/x.py", "source_file": "src/x.py"}]}),
 encoding="utf-8",
 )
   reason = self.gate.file_read_block_reason(
 project=project,
 event_name="PreToolUse",
 tool_name="Bash",
 tool_input={"command": 'rg "gh run download" src/'},
 commands=('rg "gh run download" src/',),
 session_id="s790-quote",
 )
   self.assertIsNotNone(reason)
   reason2 = self.gate.file_read_block_reason(
 project=project,
 event_name="PreToolUse",
 tool_name="Bash",
 tool_input={"command": "gh run download 123 -D /tmp/logdir && rg secret"},
 commands=("gh run download 123 -D /tmp/logdir && rg secret",),
 session_id="s790-empty-rg",
 )
   self.assertIsNotNone(reason2)
   allowed_pipe = self.gate.file_read_block_reason(
 project=project,
 event_name="PreToolUse",
 tool_name="Bash",
 tool_input={"command": "gh run view 123 --log | grep Error"},
 commands=("gh run view 123 --log | grep Error",),
 session_id="s790-piped-grep",
 )
   self.assertIsNone(allowed_pipe)
 def test_cross_root_impact_receipt_and_user_layer_git_root(self):
  with _TD() as td:
   base = Path(td)
   ws = base / "workspace"
   ws.mkdir()
   (ws / ".chaos-engine-state").mkdir()
   episodes = base / "ai" / "episodes"
   (episodes / ".chaos-engine-state").mkdir(parents=True)
   ep_file = episodes / "ep1" / "meta.json"
   ep_file.parent.mkdir(parents=True)
   _wt(ep_file, "{}\n")
   self.gate.record_store_outcome(ws, "graphify", "used", "q", "meta.json", "hits", session_id="s-xroot")
   cleared = self.gate.impact_edit_block_reason(
 project=episodes,
 event_name="PreToolUse",
 tool_name="Edit",
 session_id="s-xroot",
 tool_input={"file_path": str(ep_file)},
 workspace_root=ws,
 )
   self.assertIsNone(cleared)
   other_repo = base / "other-repo"
   (other_repo / ".git").mkdir(parents=True)
   other_file = other_repo / "app.py"
   _wt(other_file, "x = 1\n")
   blocked = self.gate.impact_edit_block_reason(
 project=other_repo,
 event_name="PreToolUse",
 tool_name="Edit",
 session_id="s-xroot",
 tool_input={"file_path": str(other_file)},
 workspace_root=ws,
 )
   self.assertIsNotNone(blocked)
   self.assertIn(f"--repo {other_repo.resolve()}", blocked or "")
   with unittest.mock.patch.dict(
 os.environ,
 {"CHAOS_ENGINE_HOOK_LAYER": "user", "CHAOS_ENGINE_PROJECT_DIR": str(ws)},
 clear=False,
 ):
    resolved = self.gate.target_project_root(ws, {"file_path": str(other_file)}, ())
    self.assertEqual(other_repo.resolve(), resolved)
 def test_with_repo_flag_handles_windows_backslash_paths(self) -> None:
  win_proj = Path(r"C:\Users\runner\repo")
  ws = Path(r"C:\Users\runner\other")
  out = self.gate._with_repo_flag(
 "run retrieve --store graphify --question q before editing",
 win_proj,
 ws,
 )
  self.assertIn("--repo", out)
  self.assertIn("runner", out)
 def test_948_subagent_inherits_parent_retrieve_across_external_deliverables(self) -> None:
  with _TD() as td:
   base = Path(td)
   ws = base / "workspace"
   (ws / ".git").mkdir(parents=True)
   episodes = base / "ai" / "episodes"
   (episodes / ".chaos-engine-state").mkdir(parents=True)
   ep_file = episodes / "ep1" / "new_script.py"
   self.assertEqual(episodes.resolve(), self.gate.project_root(ep_file))
   self.gate.record_store_outcome(ws, "graphify", "used", "q", "ep1", "hits", session_id="s-parent")
   child_sid = "s-parent:agent:cafe1234"
   self.assertIsNone(
 self.gate.impact_edit_block_reason(
 project=episodes,
 event_name="PreToolUse",
 tool_name="write_file",
 session_id=child_sid,
 tool_input={"file_path": str(ep_file)},
 workspace_root=ws,
 )
 )
   with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_PARENT_SESSION_ID": "s-parent"}, clear=False):
    self.assertIsNotNone(
 self.gate.impact_edit_block_reason(
 project=episodes,
 event_name="PreToolUse",
 tool_name="write_file",
 session_id="s-stranger",
 tool_input={"file_path": str(ep_file)},
 workspace_root=ws,
 )
 )
    self.assertIsNone(
 self.gate.impact_edit_block_reason(
 project=episodes,
 event_name="PreToolUse",
 tool_name="write_file",
 session_id="child-conv:agent:ag1",
 tool_input={"file_path": str(ep_file)},
 workspace_root=ws,
 is_subagent=True,
 parent_session_id="s-parent",
 )
 )
 def test_issue_1394_external_user_memory_exempt_and_repo_fail_closed(self):
  with _TD() as td:
   base = Path(td)
   fake_home = base / "home"
   repo = fake_home / "work" / "proj"
   (repo / ".git").mkdir(parents=True)
   (repo / "src").mkdir()
   (repo / "memory").mkdir()
   _wt(repo / "src" / "a.py", "a = 1\n")
   _wt(repo / "src" / "b.py", "b = 2\n")
   _wt(repo / "memory" / "local.md", "local\n")
   mem_dir = fake_home / ".claude" / "projects" / "my-slug" / "memory"
   mem_dir.mkdir(parents=True)
   mem_note = mem_dir / "retro.md"
   custom_mem = base / "custom-mem" / "note.md"
   with mock.patch.dict(
    os.environ,
    {"CHAOS_ENGINE_USER_HOME": str(fake_home), "CHAOS_ENGINE_MEMORY_DIR": str(base / "custom-mem")},
    clear=False,
   ), mock.patch.object(self.gate, "project_index_state", return_value="ok"):
    # External user-memory writes via Write/Edit are exempt (repo project and $HOME project)
    for proj in (repo, fake_home):
     for raw_path in ("~/.claude/projects/my-slug/memory/retro.md", str(mem_note), "C:/Users/dev/.claude/projects/my-slug/memory/retro.md"):
      self.assertIsNone(self.gate.impact_edit_block_reason(project=proj, event_name="PreToolUse", tool_name="Write", session_id="s1394", tool_input={"file_path": raw_path}))
    self.assertIsNone(self.gate.impact_edit_block_reason(project=repo, event_name="PreToolUse", tool_name="Write", session_id="s1394", tool_input={"file_path": str(custom_mem)}))
    # External user-memory writes/reads via Bash heredoc, python -c, and Grep/Glob are exempt
    cat_heredoc = "cat <<'EOF' > ~/.claude/projects/my-slug/memory/retro.md\nMore details\nFind root cause\nEOF"
    self.assertIsNone(_read(self.gate, repo, cat_heredoc, "s1394-cat"))
    py_win = "python3 -c \"open('C:/Users/dev/.claude/projects/my-slug/memory/a.md','w'); open('C:/Users/dev/.claude/projects/my-slug/memory/b.md','w')\""
    self.assertIsNone(_read(self.gate, repo, py_win, "s1394-pyw"))
    py_tilde = "python3 -c \"open('~/.claude/projects/my-slug/memory/a.md','w'); open('~/.claude/projects/my-slug/memory/b.md','w')\""
    self.assertIsNone(_read(self.gate, repo, py_tilde, "s1394-pyt"))
    self.assertIsNone(self.gate.file_read_block_reason(project=repo, event_name="PreToolUse", tool_name="Grep", tool_input={"path": "~/.claude/projects/my-slug/memory/", "pattern": "retro"}, commands=(), session_id="s1394-grep"))
    # Repo-internal writes and reads remain 100% fail-closed
    self.assertIsNotNone(self.gate.impact_edit_block_reason(project=repo, event_name="PreToolUse", tool_name="Write", session_id="s1394-in", tool_input={"file_path": str(repo / "src" / "a.py")}))
    self.assertIsNotNone(self.gate.impact_edit_block_reason(project=repo, event_name="PreToolUse", tool_name="Write", session_id="s1394-in2", tool_input={"file_path": str(repo / "memory" / "local.md")}))
    self.assertIsNotNone(_read(self.gate, repo, "cat src/a.py src/b.py", "s1394-bin"))
    self.assertIsNotNone(_read(self.gate, repo, "python3 -c \"open('src/a.py'); open('src/b.py')\"", "s1394-pyin"))
    self.assertIsNotNone(_read(self.gate, repo, "find ~ -name '*.py'", "s1394-anc"))
    # R1 adversarial bypass regressions: comment/quoted heredoc, unquoted $(...), traversal, quoted '>', subdir
    self.assertIsNotNone(_read(self.gate, repo, "# cat <<'EOF'\ncat src/a.py src/b.py", "s1394-cmt"))
    self.assertIsNotNone(_read(self.gate, repo, "cat <<EOF > /dev/null\n$(cat src/a.py src/b.py)\nEOF", "s1394-sub"))
    self.assertIsNotNone(_read(self.gate, repo, "cat src/a.py \">\" src/b.py", "s1394-qred"))
    self.assertIsNotNone(_read(self.gate, repo, "find ~/.claude/memory/../.. -name '*.py'", "s1394-trav"))
    self.assertIsNotNone(self.gate.impact_edit_block_reason(project=repo / "src", event_name="PreToolUse", tool_name="Write", session_id="s1394-subd", tool_input={"file_path": str(fake_home / ".claude" / "memory" / ".." / ".." / "work" / "proj" / "src" / "a.py")}))
    self.assertIsNotNone(self.gate.impact_edit_block_reason(project=Path("C:/Users/dev/repo"), event_name="PreToolUse", tool_name="Write", session_id="s1394-wtrv", tool_input={"file_path": "C:/Users/dev/.claude/memory/../../repo/a.py"}))
    # R2 adversarial bypass regressions: nested/quoted $(), outer sh <<OUTER, multiline python3 -c
    self.assertIsNotNone(_read(self.gate, repo, "cat <<EOF > /dev/null\n$(echo \")\"; cat src/a.py src/b.py)\nEOF", "s1394-r2-q"))
    self.assertIsNotNone(_read(self.gate, repo, "cat <<EOF > /dev/null\n$(python3 -c \"open('src/a.py'); open('src/b.py')\")\nEOF", "s1394-r2-py"))
    self.assertIsNotNone(_read(self.gate, repo, "cat <<EOF > /dev/null\n$(cat $(echo src/a.py) src/b.py)\nEOF", "s1394-r2-nest"))
    self.assertIsNotNone(_read(self.gate, repo, "python3 -c \"\ncat <<'EOF'\nopen('src/a.py')\nopen('src/b.py')\nEOF\n\"", "s1394-r2-ml"))
    self.assertIsNotNone(_read(self.gate, repo, "sh <<OUTER\ncat <<'EOF'\n$(cat src/a.py src/b.py)\nEOF\nOUTER", "s1394-r2-out"))
