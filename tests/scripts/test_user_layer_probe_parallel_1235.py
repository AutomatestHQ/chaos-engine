"""Tests for #1235: parallel user-layer hook probes, --fast doctor check, and stale plan watch retirement."""
from __future__ import annotations
import argparse, importlib.util, io, json, os, subprocess, sys, tempfile, threading, time, unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock
_TD = tempfile.TemporaryDirectory
def _wt(p: Path, s: str) -> None: p.write_text(s, encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
  sys.path.insert(0, str(ROOT))
from harness.runtime import user_layer  # noqa: E402
from harness.runtime.repo_layout import installer_entry  # noqa: E402
def _load_install():
  name = "ce_install_1235_test"
  if name in sys.modules: return sys.modules[name]
  spec = importlib.util.spec_from_file_location(name, installer_entry(ROOT, "install.py"))
  assert spec is not None and spec.loader is not None
  mod = importlib.util.module_from_spec(spec)
  sys.modules[name] = mod
  spec.loader.exec_module(mod)
  return mod
INSTALL = _load_install()
def _make_payload(root: Path, commit: str = "a" * 40) -> tuple[Path, Path]:
  payload = root / "payload" / commit
  (payload / "hooks").mkdir(parents=True, exist_ok=True)
  launch = payload / "hooks" / "launch.py"
  for p, txt in ((launch, "# stub launcher\n"), (payload / "hooks" / "guard.py", "# stub guard\n"), (payload / "tool.py", "# stub tool\n"), (payload / "install.py", "# stub install\n")):
    _wt(p, txt)
  return payload, launch
def _ok_proc(stdin_text: str) -> subprocess.CompletedProcess[str]:
  doc = json.loads(stdin_text)
  cmd = str((doc.get("tool_input") or {}).get("command") or "")
  if "rm -rf" in cmd: return subprocess.CompletedProcess([], 0, stdout='{"decision":"deny"}\n', stderr="")
  return subprocess.CompletedProcess([], 0, stdout='{"decision":"allow"}\n', stderr="")
class ProbeUserHooksParallelTests(unittest.TestCase):
  def test_parallel_hosts_isolated_state_order_and_progress(self) -> None:
    hosts = ("claude", "codex", "gemini", "copilot", "opencode", "antigravity")
    with _TD() as td:
      payload, launch = _make_payload(Path(td))
      lock = threading.Lock()
      barrier = threading.Barrier(len(hosts), timeout=2.0)
      active = 0
      peak = 0
      seen_states: list[str] = []
      progress: list[str] = []
      def fake_run(argv, *, cwd, env, input, text, capture_output, check, timeout):
        nonlocal active, peak
        shape = Path(env["CHAOS_ENGINE_STATE_DIR"]).name
        with lock:
          active += 1
          peak = max(peak, active)
          seen_states.append(env["CHAOS_ENGINE_STATE_DIR"])
        try:
          if shape == "a_echo_with_id":
            barrier.wait()
          return _ok_proc(input)
        finally:
          with lock:
            active -= 1
      with mock.patch("subprocess.run", side_effect=fake_run):
        out = user_layer.probe_user_hooks(hosts, payload_root=payload, launch=launch, commit="a" * 40, max_workers=6, progress_cb=progress.append,)
      self.assertTrue(out["passed"], out)
      self.assertEqual(tuple(out["hosts"].keys()), hosts)
      self.assertEqual(out["commit"], "a" * 40)
      self.assertEqual(int(out["workers"]), 6)
      self.assertEqual(peak, len(hosts), f"expected all {len(hosts)} hosts running concurrently, peak={peak}")
      self.assertEqual(len(seen_states), 24)
      self.assertEqual(len(set(seen_states)), 24, "every (host, shape) probe must have isolated state dir")
      for host in hosts:
        row = out["hosts"][host]
        self.assertTrue(row["passed"])
        self.assertIn("durationMs", row)
        self.assertEqual(set(row["shapes"].keys()), {"a_echo_with_id", "b_echo_no_id", "c_doctor_no_id", "d_delete_guard"})
      self.assertTrue(any(f"probing hooks: {h} ok" in m for h in hosts for m in progress))
  def test_deterministic_failed_host_order_under_race(self) -> None:
    hosts = ("claude", "codex", "gemini", "copilot")
    with _TD() as td:
      payload, launch = _make_payload(Path(td))
      copilot_failed = threading.Event()
      codex_entered = threading.Event()
      def fake_run(argv, *, cwd, env, input, text, capture_output, check, timeout):
        host = argv[2]
        if host == "copilot":
          codex_entered.wait(timeout=2.0)
          copilot_failed.set()
          return subprocess.CompletedProcess([], 2, stdout="", stderr="fast fail copilot")
        if host == "codex":
          codex_entered.set()
          copilot_failed.wait(timeout=2.0)
          return subprocess.CompletedProcess([], 2, stdout="", stderr="slower fail codex")
        return _ok_proc(input)
      with mock.patch("subprocess.run", side_effect=fake_run):
        out = user_layer.probe_user_hooks(hosts, payload_root=payload, launch=launch, commit="a" * 40, max_workers=4,)
      self.assertFalse(out["passed"])
      self.assertEqual(out["failedHost"], "codex")
      self.assertEqual(out["failedShape"], "a_echo_with_id")
  def test_timeout_returns_without_hanging_and_handles_case_timeout(self) -> None:
    hosts = ("claude", "codex", "gemini")
    with _TD() as td:
      payload, launch = _make_payload(Path(td))
      def fake_case_timeout(argv, *, cwd, env, input, text, capture_output, check, timeout):
        raise subprocess.TimeoutExpired(argv, timeout)
      with mock.patch("subprocess.run", side_effect=fake_case_timeout):
        out = user_layer.probe_user_hooks(hosts, payload_root=payload, launch=launch, commit="a" * 40, max_workers=3, case_timeout=0.5,)
      self.assertFalse(out["passed"])
      self.assertEqual(out["failedHost"], "claude")
      self.assertEqual(out["failedShape"], "a_echo_with_id")
      release = threading.Event()
      def fake_slow(argv, *, cwd, env, input, text, capture_output, check, timeout):
        release.wait(timeout=2.0)
        return _ok_proc(input)
      try:
        with mock.patch("subprocess.run", side_effect=fake_slow):
          t0 = time.monotonic()
          out_to = user_layer.probe_user_hooks(hosts, payload_root=payload, launch=launch, commit="a" * 40, max_workers=3, timeout=0.15,)
          elapsed = time.monotonic() - t0
        self.assertFalse(out_to["passed"])
        self.assertTrue(out_to.get("timedOut"))
        self.assertEqual(out_to["failedShape"], "timeout")
        self.assertLess(elapsed, 0.8, f"timed-out probe hung for {elapsed:.2f}s")
      finally:
        release.set()
class DoctorFastReceiptTests(unittest.TestCase):
  def _setup_user_install(self, root: Path) -> tuple[dict[str, str], Path, Path, Path, str]:
    commit = "b" * 40
    home = root / "home"
    data = root / "data"
    state = root / "state"
    proj = root / "proj"
    for d in (home, data, state, proj):
      d.mkdir(parents=True, exist_ok=True)
    env = {"CHAOS_ENGINE_USER_HOME": str(home), "CHAOS_ENGINE_USER_DIR": str(data), "CHAOS_ENGINE_STATE_DIR": str(state)}
    with mock.patch.dict(os.environ, env, clear=False):
      user_layer.install_user_layer(home=home, project=proj, source=ROOT, commit=commit, hosts=("claude", "codex"), hooks=True, user_hooks=("claude", "codex"),)
    return env, data, state, proj, commit
  def test_doctor_fast_passes_without_reprobing_and_fails_closed_on_drift(self) -> None:
    with _TD() as td:
      env, data, _state, proj, commit = self._setup_user_install(Path(td))
      receipt_path = data / "user-receipt.json"
      orig_receipt = receipt_path.read_text(encoding="utf-8")
      with mock.patch.dict(os.environ, env, clear=False):
        with mock.patch.object(user_layer, "probe_user_hooks", side_effect=AssertionError("fast must not probe")):
          t0 = time.monotonic()
          doc = user_layer.doctor_user_scope(proj, probe_hooks=True, fast=True)
          elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 2.0)
        self.assertEqual(doc["components"]["hooks"]["status"], "healthy")
        self.assertEqual(doc["components"]["hooks"]["mode"], "fast")
        self.assertEqual(doc["components"]["identity:claude"]["identityState"], "probe-verified")
        def _mut(fn):
          bad = json.loads(orig_receipt)
          fn(bad)
          _wt(receipt_path, json.dumps(bad))
          return user_layer.doctor_user_scope(proj, fast=True)["components"]["hooks"]["status"]
        self.assertEqual(_mut(lambda b: b["hooksProbe"].__setitem__("passed", False)), "recovery-required")
        self.assertEqual(_mut(lambda b: b["hooksProbe"]["hosts"].pop("codex", None)), "recovery-required")
        self.assertEqual(_mut(lambda b: b["hooksProbe"].__setitem__("commit", "c" * 40)), "recovery-required")
        self.assertEqual(_mut(lambda b: b["hooksProbe"].__setitem__("probedAt", 0)), "recovery-required")
        self.assertEqual(_mut(lambda b: b["hashes"].__setitem__("../escape.py", "0" * 64)), "recovery-required")
        _wt(receipt_path, orig_receipt)
        launch = data / "current" / "launch.py"
        _wt(launch, launch.read_text(encoding="utf-8") + "\n# tampered\n")
        doc_tampered = user_layer.doctor_user_scope(proj, fast=True)
        self.assertEqual(doc_tampered["components"]["hooks"]["status"], "recovery-required")
        self.assertIn("hash mismatch", doc_tampered["components"]["hooks"]["detail"])
        self.assertTrue((data / "payload" / commit / "hooks" / "launch.py").is_file())
  def test_doctor_cli_parser_accepts_fast_and_forwards(self) -> None:
    parser = INSTALL.parser()
    args = parser.parse_args(["doctor", "--scope", "user", "--fast", "--json"])
    self.assertTrue(args.fast)
    with mock.patch("runtime.user_layer.doctor_user_scope", return_value={"status": "healthy", "scope": "user", "components": {}}) as doc_mock:
      INSTALL._command_result(args, [])
    doc_mock.assert_called_once()
    self.assertIs(doc_mock.call_args.kwargs.get("fast"), True)
class StalePlanWatchRetirementTests(unittest.TestCase):
  def test_extract_stale_payload_commit_cross_os(self) -> None:
    old = "5a82ec5011abffc129a05c16a3360489bd11f725"
    new = "16a0a2fa94716d43a6ae6b0f5459efde091620f3"
    self.assertEqual(
      INSTALL._extract_stale_payload_commit(
      f"python3 /home/u/.local/share/chaos-engine/payload/{old}/tool.py plan watch --latest",
      new, "/home/u/.local/share/chaos-engine/payload",), old,)
    win_cmd = f'py.exe "C:\\Users\\Jane Doe\\AppData\\Local\\chaos-engine\\payload\\{old}\\tool.py" plan watch --latest'
    with mock.patch.object(INSTALL.os, "name", "nt"):
      self.assertEqual(INSTALL._extract_stale_payload_commit(win_cmd, new, r"C:\Users\Jane Doe\AppData\Local\chaos-engine\payload",), old,)
    self.assertIsNone(
      INSTALL._extract_stale_payload_commit(
      f"python3 /home/u/.local/share/chaos-engine/payload/{new}/tool.py plan watch --latest",
      new[:12], "/home/u/.local/share/chaos-engine/payload",))
    self.assertIsNone(
      INSTALL._extract_stale_payload_commit(
      f"python3 /other/chaos-engine/payload/{old}/tool.py plan watch --latest",
      new, "/home/u/.local/share/chaos-engine/payload",))
    self.assertIsNone(
      INSTALL._extract_stale_payload_commit(
      f"python3 /home/u/.local/share/chaos-engine/payload/{old}/tool.py doctor",
      new, "/home/u/.local/share/chaos-engine/payload",))
  def test_retire_stale_plan_watchers_and_upgrade_wiring(self) -> None:
    from runtime import plan_pane, proc_utils
    old = "5a82ec5011abffc129a05c16a3360489bd11f725"
    new = "16a0a2fa94716d43a6ae6b0f5459efde091620f3"
    with _TD() as td:
      root = Path(td)
      proj, data, state = root / "proj", root / "data", root / "state"
      panes = proj / ".chaos-engine-state" / "plan-panes"
      for d in (panes, data, state): d.mkdir(parents=True, exist_ok=True)
      expected_root = str(data.resolve() / "payload")
      tabs = []
      for i, extra in ((1, {"proc_start": "tok1"}), (2, {}), (3, {}), (4, {"proc_start": "oldtok"}), (5, {})):
        p = panes / f"tab{i}.json"
        _wt(p, json.dumps({"pid": i * 11111, "key": f"tmux:%{i}", "project": str(proj), **extra}))
        tabs.append(p)
      stale_same_tab, stale_other_tab, current_pid, recycled_pid, stubborn_pid = tabs
      terminated: list[tuple[int, bool]] = []
      reopened: list[Path] = []
      dead: set[int] = set()
      def fake_alive(pid):
        return pid in {11111, 22222, 33333, 44444, 55555} and pid not in dead
      def fake_cmd(pid):
        commit = new if pid == 33333 else old
        return f"python3 {expected_root}/{commit}/tool.py plan watch --latest"
      def fake_term(pid, *, tree=True, timeout=2.0):
        terminated.append((pid, tree))
        if pid != 55555:
          dead.add(pid)
        return pid != 55555
      def fake_tok(pid):
        return "newtok" if pid == 44444 else "tok1"
      def fake_reopen(path, *, restart=False):
        reopened.append(Path(path))
        return "launched"
      with (
        mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(state)}, clear=False),
        mock.patch.object(proc_utils, "is_protected_pid", return_value=False),
        mock.patch.object(proc_utils, "pid_alive", side_effect=fake_alive),
        mock.patch.object(proc_utils, "process_cmdline", side_effect=fake_cmd),
        mock.patch.object(proc_utils, "terminate_process", side_effect=fake_term),
        mock.patch.object(proc_utils, "pid_start_token", side_effect=fake_tok),
        mock.patch.object(plan_pane, "resolve_terminal_key", return_value="tmux:%1"), mock.patch.object(plan_pane, "reopen_watch_pane", side_effect=fake_reopen),):
        res = INSTALL._retire_stale_plan_watchers(proj, new, data_root=data, user_scope=True)
      self.assertEqual([r["pid"] for r in res["retired"]], [11111, 22222])
      self.assertEqual([r["pid"] for r in res["restarted"]], [11111])
      self.assertEqual([r["pid"] for r in res["remaining"]], [55555])
      self.assertEqual(terminated, [(11111, False), (22222, False), (55555, False)])
      self.assertEqual(reopened, [proj])
      self.assertFalse(stale_same_tab.exists())
      self.assertFalse(stale_other_tab.exists())
      self.assertTrue(current_pid.exists())
      self.assertTrue(recycled_pid.exists())
      self.assertTrue(stubborn_pid.exists())
      args = argparse.Namespace(project=proj, _user_scope=True, commit=new)
      with (
        mock.patch.object(INSTALL, "_apply_install_config"),
        mock.patch.object(INSTALL, "_instruction_replace", return_value=None),
        mock.patch.object(INSTALL, "_install_user_scope", return_value={"status": "dry-run", "commit": new}), mock.patch.object(INSTALL, "_retire_stale_plan_watchers") as ret_mock,):
        dry_out = INSTALL._run_guided_upgrade(args)
      self.assertEqual(dry_out["userLayer"], "dry-run")
      ret_mock.assert_not_called()
      fake_stale = {"retired": [{"pid": 11111, "commit": old}], "restarted": [], "remaining": [{"pid": 55555, "commit": old}]}
      with (
        mock.patch.object(INSTALL, "_apply_install_config"),
        mock.patch.object(INSTALL, "_instruction_replace", return_value=None),
        mock.patch.object(INSTALL, "_install_user_scope", return_value={"status": "installed", "commit": new}), mock.patch.object(INSTALL, "_retire_stale_plan_watchers", return_value=fake_stale) as ret_mock,):
        upg_out = INSTALL._run_guided_upgrade(args)
      ret_mock.assert_called_once()
      self.assertEqual(upg_out["stalePlanWatchers"], fake_stale)
      stderr = io.StringIO()
      cli_args = INSTALL.parser().parse_args(["upgrade", "--project", str(proj)])
      with (redirect_stderr(stderr), mock.patch.object(INSTALL, "_run_guided_upgrade", return_value={"status": "installed", "stalePlanWatchers": fake_stale}),):
        INSTALL._command_result(cli_args, [])
      err = stderr.getvalue()
      self.assertIn("retired stale plan watch PID(s) 11111", err)
      self.assertIn("still running: 55555", err)
if __name__ == "__main__":
  unittest.main()
