"""Regression tests for #1298 RSI hardening (stores killpg/help/prune-missing, Delete Guard, shell_lex, hygiene)."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, _TD, load_mod, _rt, _wt  # noqa: E402
import json, os, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
from unittest import mock
def test_stores_refresh_registered_help_never_refreshes(capsys) -> None:
 tool = load_mod("ce_tool_1298", ROOT / "harness" / "tool.py")
 fake_stores = {"refresh_registered": mock.Mock(side_effect=AssertionError("must not run"))}
 with mock.patch.object(tool, "_load_stores", return_value=fake_stores):
  for flag in ("--help", "-h"):
   assert tool.stores_command(ROOT, ["refresh-registered", flag]) == 0
 assert "prune-missing" in capsys.readouterr().out
 fake_stores["refresh_registered"].assert_not_called()
def test_stores_prune_missing_dry_run_and_apply(tmp_path: Path, monkeypatch) -> None:
 stores = load_mod("ce_stores_1298", ROOT / "harness" / "runtime" / "stores.py")
 reg = tmp_path / "reg"; reg.mkdir()
 alive = tmp_path / "alive_user_store"; alive.mkdir()
 gone = tmp_path / "gone_wt"
 not_dir = tmp_path / "afile"; _wt(not_dir, "x")
 rec = reg / "repo.json"
 _wt(rec, json.dumps({"roots": [str(alive), str(gone), str(not_dir), "relative/keep"]}))
 monkeypatch.setattr(stores, "_registry_dir", lambda: reg)
 dry = stores.prune_missing_registered_roots(apply=False)
 assert dry["missing_count"] == 2 and dry["kept_count"] == 2 and dry["applied"] is False and dry["files_updated"] == 0 and dry["files_would_update"] == 1
 assert json.loads(_rt(rec))["roots"] == [str(alive), str(gone), str(not_dir), "relative/keep"]
 applied = stores.prune_missing_registered_roots(apply=True)
 assert applied["applied"] is True and applied["files_updated"] == 1
 assert json.loads(_rt(rec))["roots"] == [str(alive), "relative/keep"]
 rs = os.stat
 with mock.patch("os.stat", side_effect=lambda p, *a, **k: (_ for _ in ()).throw(PermissionError("EACCES")) if str(p) == str(alive) else rs(p, *a, **k)):
  assert stores.prune_missing_registered_roots(apply=False)["missing_count"] == 0
def test_stop_process_tree_sigterm_then_sigkill_and_parent_sigterm() -> None:
 if os.name == "nt":
  return
 stores = load_mod("ce_stores_sig_1298", ROOT / "harness" / "runtime" / "stores.py")
 sent: list[tuple[int, int]] = []
 fake_proc = mock.Mock(pid=4242)
 fake_proc.poll.return_value = 0  # leader exits early: group SIGKILL must still run
 with mock.patch("os.getpgid", return_value=4242), mock.patch("os.killpg", side_effect=lambda pg, sig: sent.append((pg, sig))), mock.patch("time.sleep"):
  stores.stop_process_tree(fake_proc, grace_seconds=0.01)
 assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
 sent.clear()
 with mock.patch("os.getpgid", return_value=9999), mock.patch("os.killpg", side_effect=lambda pg, sig: sent.append((pg, sig))):
  stores.stop_process_tree(fake_proc, grace_seconds=0.01)
 assert sent == [] and fake_proc.terminate.called
 child_code = (
  "import os, signal, subprocess, sys\n"
  f"sys.path.insert(0, {str(ROOT / 'harness')!r})\n"
  "from runtime import stores\n"
  "pidfile = sys.argv[1]\n"
  "inner = 'import os, pathlib, signal; pathlib.Path(' + repr(pidfile) + ').write_text(str(os.getpid())); signal.pause()'\n"
  "stores.run_until_stalled([sys.executable, '-c', inner], stall_seconds=60)\n"
 )
 ev = threading.Event()
 with _TD() as td:
  pf = Path(td) / "child.pid"
  parent = subprocess.Popen([sys.executable, "-c", child_code, str(pf)])
  deadline = time.monotonic() + 10.0
  while not pf.is_file() and time.monotonic() < deadline:
   ev.wait(0.05)
  assert pf.is_file(), "child did not start"
  child_pid = int(_rt(pf).strip())
  parent.send_signal(signal.SIGTERM)
  rc = parent.wait(timeout=10)
  assert rc != 0
  gone_deadline = time.monotonic() + 5.0
  while time.monotonic() < gone_deadline:
   try:
    os.kill(child_pid, 0)
   except ProcessLookupError:
    break
   ev.wait(0.05)
  else:
   os.kill(child_pid, signal.SIGKILL)
   raise AssertionError(f"orphan child {child_pid} survived parent SIGTERM")
def test_delete_guard_tracked_state_and_489_hint(tmp_path: Path) -> None:
 dg = load_mod("ce_dg_1298", ROOT / "harness" / "runtime" / "delete_guard.py")
 state_file = tmp_path / ".chaos-engine-state" / "direct-edits.jsonl"
 state_file.parent.mkdir(); _wt(state_file, "{}\n")
 code_file = tmp_path / "src.py"; _wt(code_file, "x=1\n")
 assert dg._remaining_non_ce_dirty(tmp_path, lines=[" M .chaos-engine-state/direct-edits.jsonl"], allow_tracked_ephemeral=True) == []
 assert dg._remaining_non_ce_dirty(tmp_path, lines=[" M .chaos-engine-state/direct-edits.jsonl"], allow_tracked_ephemeral=False) == [".chaos-engine-state/direct-edits.jsonl"]
 assert dg._remaining_non_ce_dirty(tmp_path, lines=[" M .chaos-engine-state/retrieve-justification.json"], allow_tracked_ephemeral=True) == []
 assert dg._remaining_non_ce_dirty(tmp_path, lines=[" M .chaos-engine-state/retrieve-usage.json"], allow_tracked_ephemeral=True) == []
 assert dg._remaining_non_ce_dirty(tmp_path, lines=[" M .chaos-engine-state/other.json"], allow_tracked_ephemeral=True) == [".chaos-engine-state/other.json"]
 # #1405: non-forced worktree remove with only tracked hook telemetry returns git restore hint
 wt = tmp_path / "wt ce"; wt.mkdir(); (wt / ".chaos-engine-state").mkdir()
 with (
  mock.patch.object(dg, "never_touch", return_value=""),
  mock.patch.object(dg, "_is_linked_worktree", return_value=True),
  mock.patch.object(dg, "_worktree_locked", return_value=False),
  mock.patch.object(dg, "_is_ce_store_snapshot_worktree", return_value=False),
  mock.patch.object(dg, "_git", return_value=mock.MagicMock(returncode=0, stdout="M  .chaos-engine-state/retrieve-usage.json\nMM .chaos-engine-state/direct-edits.jsonl\n")),
 ):
  hint = dg._worktree_remove_reason(wt, forced=False)
 assert f"git -C '{wt}'" in hint and "restore --source=HEAD --staged --worktree -- .chaos-engine-state/direct-edits.jsonl .chaos-engine-state/retrieve-usage.json" in hint and "never `rm -rf .chaos-engine-state/`" in hint
 assert dg._remaining_non_ce_dirty(tmp_path, lines=[" M src.py"], allow_tracked_ephemeral=True) == ["src.py"]
 assert dg._remaining_non_ce_dirty(tmp_path, lines=["A  .chaos-engine-state/new.jsonl"], allow_tracked_ephemeral=True) == [".chaos-engine-state/new.jsonl"]
 sym_wt = tmp_path / "sym_wt"; sym_wt.mkdir()
 (sym_wt / ".chaos-engine-state").symlink_to(state_file.parent)
 assert dg._remaining_non_ce_dirty(sym_wt, lines=[" M .chaos-engine-state/direct-edits.jsonl"], allow_tracked_ephemeral=True) == [".chaos-engine-state/direct-edits.jsonl"]
 with mock.patch.object(dg, "_git_session_cleanup_reason", return_value="refused `git worktree remove`: dirty"):
  reason, _ = dg.check("git worktree remove /tmp/wt", cwd=tmp_path)
 assert "Delete guard (#489)" in reason and "`tool.py delete-check --request-code" in reason
def test_guard_allows_readonly_python_after_hook_grep_and_blocks_write() -> None:
 guard = load_mod("ce_guard_1298", ROOT / "harness" / "hooks" / "guard.py")
 assert guard._is_safe_inspection_or_gh_command("grep -n foo harness/hooks/guard.py && python3 -c \"print('launch.py')\"")
 assert not guard._is_safe_inspection_or_gh_command("grep -n foo harness/hooks/guard.py && python3 -c \"open('harness/hooks/guard.py','w')\"")
 assert not guard._is_safe_inspection_or_gh_command("cat .claude/settings.json | gh api -X POST /repos/a/b/issues -F body=@-")
 assert not guard._is_safe_inspection_or_gh_command('cat ".claude/settings.json" | gh api -X POST /repos/a/b/issues -F body=@-')
 assert not guard._is_safe_inspection_or_gh_command('cat .claude/settings.json && gh api -X PUT "/repos/o/r/contents/.claude/settings.json" -f x=y')
 assert not guard._is_safe_inspection_or_gh_command('gh\tapi -X PUT "/repos/o/r/contents/.claude/settings.json" -f x=y')
def test_hygiene_walk_excludes_user_and_state(tmp_path: Path) -> None:
 hc = load_mod("ce_hc_1298", ROOT / "scripts" / "ci" / "hygiene_checks.py")
 (tmp_path / ".chaos-engine-user").mkdir(); _wt(tmp_path / ".chaos-engine-user" / "a.md", "x")
 (tmp_path / ".chaos-engine-state").mkdir(); _wt(tmp_path / ".chaos-engine-state" / "b.json", "{}")
 _wt(tmp_path / "ok.py", "x=1\n")
 assert hc._walk_files(tmp_path) == ["ok.py"]
def test_delegation_record_help_shows_example(capsys) -> None:
 dg = load_mod("ce_del_1298", ROOT / "harness" / "hooks" / "delegation_gate.py")
 try:
  dg.main(["record", "--help"])
 except SystemExit as exc:
  assert exc.code == 0
 assert "example: tool.py delegation record" in capsys.readouterr().out
def test_domain_technology_skips_non_git_home(tmp_path: Path, monkeypatch) -> None:
 sys.path.insert(0, str(ROOT / "harness"))
 from runtime import domain_technology
 monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(tmp_path))
 assert domain_technology._scan_manifest_paths(tmp_path) == []
 assert domain_technology._scan_manifest_paths(Path(tmp_path.anchor)) == []
def test_load_mod_rolls_back_sys_modules_on_failure(tmp_path: Path) -> None:
 bad = tmp_path / "boom.py"; _wt(bad, "raise ValueError('boom')\n")
 try:
  load_mod("_ce_boom_1298", bad)
 except ValueError:
  pass
 assert "_ce_boom_1298" not in sys.modules
