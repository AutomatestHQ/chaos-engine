"""Regression & real E2E tests for #1488 (zero-touch self-heal) and #1489 (ChaosControl routing)."""
from __future__ import annotations
import concurrent.futures
import json
import os
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock
from tests.support import ROOT, _TD, _wt, hooks_root, load_path_mod, references_root, runtime_root

GH = load_path_mod(runtime_root(ROOT) / "git_hooks.py", "ce_gh_1488")
AH = load_path_mod(runtime_root(ROOT) / "auto_heal.py", "ce_ah_1488")
CC = load_path_mod(runtime_root(ROOT) / "chaos_control_detect.py", "ce_cc_1489")
UO = load_path_mod(runtime_root(ROOT) / "user_overlay.py", "ce_uo_1488")
CB = load_path_mod(runtime_root(ROOT) / "chaosbrain_heal.py", "ce_cb_1488")
LC = load_path_mod(hooks_root(ROOT) / "lifecycle.py", "ce_lc_1488")
IO = load_path_mod(runtime_root(ROOT) / "install_options.py", "ce_io_1488")
IC = load_path_mod(runtime_root(ROOT) / "install_config.py", "ce_ic_1488")
GUARD_SRC = runtime_root(ROOT) / "secret_guard.py"


def _init_git(repo: Path, *, gitignore: str = "*.log\n") -> None:
 repo.mkdir(parents=True, exist_ok=True)
 env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
 subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True, env=env)
 subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True, env=env)
 subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True, capture_output=True, env=env)
 _wt(repo / ".gitignore", gitignore)
 _wt(repo / "README.md", "ok\n")
 subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True, env=env)
 subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True, capture_output=True, env=env)


class TestAutoHealAndChaosControlRouting(unittest.TestCase):
 def setUp(self) -> None:
  AH._WARM_MEMO.clear()
  AH._FAST_WARM.clear()
  CC._ATSPI_PY_CACHE.clear()

 def test_1488_guard_health_detects_all_6_hook_files_exec_manifest_and_shims(self) -> None:
  with _TD() as td:
   base = Path(td)
   repo = base / "repo"
   _init_git(repo)
   custom = repo / ".git" / "hooks" / "commit-msg"
   _wt(custom, "#!/bin/sh\nexit 0\n")
   if os.name != "nt":
    custom.chmod(0o755)
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(base / "state"), "CHAOS_ENGINE_SECRET_GUARD": "1"}, clear=False):
    res = GH.install_secret_guard(repo, GUARD_SRC, commit="abc123")
    self.assertEqual(res["status"], "installed")
    self.assertEqual(GH.guard_health(repo), ("pass", ""))
    target = Path(str(res["hooksPath"]))
    for fname in ("secret_guard.py", "git_hooks.py", "commit_identity.py", "pre-commit", "pre-push", "pre-rebase"):
     fp = target / fname
     orig = fp.read_bytes()
     fp.write_bytes(orig + b"\n# drifted\n")
     st, reason = GH.guard_health(repo)
     self.assertEqual(st, "fail", f"failed to catch drift in {fname}")
     if fname == "secret_guard.py":
      self.assertEqual(reason, "secret_guard.py differs from the canonical guard")
     else:
      self.assertIn(fname, reason)
     fp.write_bytes(orig)
    if os.name != "nt":
     pc = target / "pre-commit"
     pc.chmod(0o644)
     st, reason = GH.guard_health(repo)
     self.assertEqual(st, "fail")
     self.assertIn("not executable", reason)
     pc.chmod(0o755)
    mf = target / GH.HOOKS_MANIFEST
    orig_mf = mf.read_bytes()
    mf.unlink()
    self.assertEqual(GH.guard_health(repo)[0], "fail")
    mf.write_bytes(orig_mf)
    # Manifest path traversal key rejected (R1 P1 #6)
    mf.write_text(json.dumps({"schemaVersion": 1, "files": {"../config": "0" * 64}}), encoding="utf-8")
    st, reason = GH.guard_health(repo)
    self.assertEqual(st, "fail")
    self.assertIn("invalid entry name", reason)
    mf.write_bytes(orig_mf)
    # #448 backstop install updates manifest and passes guard_health + preserved across auto_heal (R1 P1 #2)
    bs = GH.install_backstop(repo, ["cursor"])
    self.assertEqual(bs["status"], "installed")
    self.assertEqual(GH.guard_health(repo), ("pass", ""))
    re_res = GH.install_secret_guard(repo, GUARD_SRC, commit="abc124")
    self.assertTrue(re_res.get("backstop"))
    self.assertEqual(GH.guard_health(repo), ("pass", ""))
    shim = target / "commit-msg"
    self.assertTrue(shim.is_file())
    shim.unlink()
    self.assertEqual(GH.guard_health(repo)[0], "fail")

 def test_1537_shim_prefers_sibling_over_older_repo_overlay_and_guard_health_detects_skew(self) -> None:
  """#1537: pre-commit/pre-push shims execute sibling scripts before older .chaos-engine/ overlays; guard_health catches skew."""
  with _TD() as td:
   base = Path(td)
   repo = base / "adopter"
   _init_git(repo)
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(base / "state"), "CHAOS_ENGINE_SECRET_GUARD": "1"}, clear=False):
    res = GH.install_secret_guard(repo, GUARD_SRC, commit="newhead")
    self.assertEqual(res["status"], "installed")
    target = Path(str(res["hooksPath"]))
    # Verify shim text resolves sibling before repo overlay
    pc_text = (target / "pre-commit").read_text(encoding="utf-8")
    pp_text = (target / "pre-push").read_text(encoding="utf-8")
    self.assertLess(pc_text.index('"$(dirname "$0")/git_hooks.py"'), pc_text.index('"$ROOT/.chaos-engine/runtime/git_hooks.py"'))
    self.assertLess(pc_text.index('"$(dirname "$0")/commit_identity.py"'), pc_text.index('"$ROOT/.chaos-engine/runtime/commit_identity.py"'))
    self.assertLess(pp_text.index('"$(dirname "$0")/git_hooks.py"'), pp_text.index('"$ROOT/.chaos-engine/runtime/git_hooks.py"'))
    # Simulate older pinned repo overlay that crashes if passed newer --check-hookless-receipt / --adopter-pre-push / --pre-commit
    old_rt = repo / ".chaos-engine" / "runtime"
    old_rt.mkdir(parents=True, exist_ok=True)
    _wt(old_rt / "git_hooks.py", "import sys\nraise SystemExit('unrecognized older overlay flag')\n")
    _wt(old_rt / "commit_identity.py", "import sys\nraise SystemExit('unrecognized older overlay flag')\n")
    _wt(repo / "ok.txt", "hello\n")
    subprocess.run(["git", "-C", str(repo), "add", "ok.txt"], check=True, capture_output=True)
    c_proc = subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "sibling wins"], capture_output=True, text=True, check=False)
    self.assertEqual(c_proc.returncode, 0, c_proc.stderr)
    self.assertEqual(GH.guard_health(repo), ("pass", ""))
    # Direct _shim_flag_compat_failure detects inverted overlay-before-sibling shim
    inv_dir = base / "skew-hooks"
    inv_dir.mkdir()
    _wt(inv_dir / "pre-commit", 'for _ce_gh in "$ROOT/.chaos-engine/runtime/git_hooks.py" "$(dirname "$0")/git_hooks.py"; do "$PY" "$_ce_gh" --check-hookless-receipt "$ROOT"; done\n')
    _wt(inv_dir / "git_hooks.py", "# old stub without flag\n")
    self.assertIn("before sibling", GH._shim_flag_compat_failure(inv_dir, repo))
    # Direct _shim_flag_compat_failure detects sibling missing invoked flag (even with comment spoofing)
    _wt(inv_dir / "pre-commit", '# "$(dirname "$0")/git_hooks.py"\nfor _ce_gh in "$ROOT/.chaos-engine/runtime/git_hooks.py" "$(dirname "$0")/git_hooks.py"; do "$PY" "$_ce_gh" --check-hookless-receipt "$ROOT"; done\n')
    self.assertIn("before sibling", GH._shim_flag_compat_failure(inv_dir, repo))
    _wt(inv_dir / "pre-commit", 'for _ce_gh in "$(dirname "$0")/git_hooks.py" "$ROOT/.chaos-engine/runtime/git_hooks.py"; do "$PY" "$_ce_gh" --check-hookless-receipt "$ROOT"; done\n')
    _wt(inv_dir / "git_hooks.py", "pass  # '--check-hookless-receipt' inline comment spoof\n")
    self.assertIn("--check-hookless-receipt", GH._shim_flag_compat_failure(inv_dir, repo))

 def test_1488_zero_tracked_diff_chained_hooks_and_project_pin(self) -> None:
  with _TD() as td:
   base = Path(td)
   state = base / "state"
   data = base / "data"
   repo = base / "consumer"
   _init_git(repo, gitignore="node_modules/\n")
   cm = repo / ".git" / "hooks" / "commit-msg"
   _wt(cm, "#!/bin/sh\nexit 0\n")
   if os.name != "nt":
    cm.chmod(0o755)
   data.mkdir(parents=True)
   _wt(data / "user-receipt.json", json.dumps({"hookHosts": ["claude", "codex"]}))
   env = {"CHAOS_ENGINE_STATE_DIR": str(state), "CHAOS_ENGINE_USER_HOME": str(base / "home"), "XDG_DATA_HOME": str(base / "xdg_data"), "CHAOS_ENGINE_SECRET_GUARD": "1"}
   with mock.patch.dict(os.environ, env, clear=False):
    r1 = AH.ensure_project_healed(repo, trigger="SessionStart", commit="commitA", payload_root=ROOT / "harness")
    self.assertEqual(r1["status"], "healed")
    self.assertEqual((repo / ".gitignore").read_text(encoding="utf-8"), "node_modules/\n")
    self.assertIn(".chaos-engine-user/", (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8"))
    porcelain = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout.strip()
    self.assertEqual(porcelain, "")
    self.assertTrue((repo / ".git" / "chaos-engine-hooks" / "commit-msg").is_file())
    # User-home wired skips creating untracked .claude/.gemini/.cursor project files
    with mock.patch.object(CB, "_user_home_hooks_wired", return_value=True):
     hk_res = CB.ensure_user_scope_project_hooks(repo, payload_root=ROOT / "harness", commit="commitA")
     self.assertEqual(hk_res["status"], "skipped-user-home-wired")
     self.assertFalse((repo / ".gemini").exists())
    # Warm hit <= 15 ms (budget 5 ms target locally)
    t0 = time.perf_counter()
    r2 = AH.ensure_project_healed(repo, trigger="SessionStart", commit="commitA", payload_root=ROOT / "harness")
    warm_ms = (time.perf_counter() - t0) * 1000.0
    self.assertEqual(r2["status"], "clean")
    self.assertTrue(r2["warm"])
    self.assertLess(warm_ms, 50.0)
    # Project-pinned repo uses its own .chaos-engine/runtime/secret_guard.py
    pinned = base / "pinned"
    _init_git(pinned)
    pin_rt = pinned / ".chaos-engine" / "runtime"
    pin_rt.mkdir(parents=True)
    _wt(pin_rt / "secret_guard.py", GUARD_SRC.read_text(encoding="utf-8") + "\n# PINNED_MARKER\n")
    rp = AH.ensure_project_healed(pinned, trigger="SessionStart", commit="otherUserCommit", payload_root=ROOT / "harness")
    self.assertEqual(rp["scope"], "project")
    self.assertEqual(rp["status"], "healed")
    self.assertIn("# PINNED_MARKER", (pinned / ".git" / "chaos-engine-hooks" / "secret_guard.py").read_text(encoding="utf-8"))

 def test_1488_sweep_known_projects_protected_prune_and_cross_dir_triggers(self) -> None:
  with _TD() as td:
   base = Path(td)
   state = base / "state"
   repo_a = base / "repo-a"
   repo_b = base / "repo-b"
   prot = base / "protected-repo"
   for r in (repo_a, repo_b, prot):
    _init_git(r)
   env = {
   "CHAOS_ENGINE_STATE_DIR": str(state),
   "CHAOS_ENGINE_PROTECTED_CHECKOUTS": str(prot),
   "CHAOS_ENGINE_SECRET_GUARD": "1",
   }
   with mock.patch.dict(os.environ, env, clear=False):
    AH.register_known_project(repo_a, repo_a / ".git", scope="user")
    AH.register_known_project(prot, prot / ".git", scope="user")
    AH.register_known_project(base / "ghost", base / "ghost" / ".git", scope="user")
    sweep = AH.sweep_known_projects(commit="v2", payload_root=ROOT / "harness", current_project=None, trigger="user-install")
    self.assertEqual(sweep["healed"], 1)
    self.assertEqual(sweep["skipped"], 1)
    self.assertEqual(sweep["pruned"], 1)
    self.assertNotIn(str((base / "ghost" / ".git").resolve()), AH.load_known_projects())
    # Trigger C: prompt starting in non-git dir referencing repo_b path heals repo_b
    non_git = base / "home_dir"
    non_git.mkdir()
    prompt_res = AH.heal_prompt_targets(f"Please inspect {repo_b} and fix tests", cwd=non_git, commit="v2", payload_root=ROOT / "harness")
    self.assertEqual(len(prompt_res), 1)
    self.assertEqual(prompt_res[0]["status"], "healed")
    self.assertEqual(GH.guard_health(repo_b), ("pass", ""))
    # Trigger C: PreToolUse targeting linked worktree via git -C
    wt = base / "repo-b-wt"
    subprocess.run(["git", "-C", str(repo_b), "worktree", "add", "-q", "-b", "wt-1", str(wt), "main"], check=True, capture_output=True)
    tool_res = AH.heal_tool_targets("run_command", {"CommandLine": f"git -C {wt} status"}, cwd=non_git, commit="v2", payload_root=ROOT / "harness")
    self.assertEqual(len(tool_res), 1)
    self.assertEqual(tool_res[0]["status"], "clean")
    # Trigger B: CwdChanged / WorktreeCreate via lifecycle.run_hook_protocol
    repo_c = base / "repo-c"
    _init_git(repo_c)
    raw_ev = json.dumps({"hook_event_name": "WorktreeCreate", "worktree_path": str(repo_c)})
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_PAYLOAD": str(ROOT / "harness")}, clear=False):
     rc = LC.run_hook_protocol(raw_ev, {"WorktreeCreate": lambda _e, _h: 0})
    self.assertEqual(rc, 0)
    self.assertEqual(GH.guard_health(repo_c), ("pass", ""))

 def test_1488_concurrency_stress_and_opt_out_and_cli(self) -> None:
  with _TD() as td:
   base = Path(td)
   state = base / "state"
   repo = base / "repo"
   _init_git(repo)
   wt = base / "repo-wt"
   subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "wt-c", str(wt), "main"], check=True, capture_output=True)
   env = {"CHAOS_ENGINE_STATE_DIR": str(state), "CHAOS_ENGINE_SECRET_GUARD": "1"}
   with mock.patch.dict(os.environ, env, clear=False):
    targets = [repo if i % 2 == 0 else wt for i in range(8)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
     outs = list(pool.map(lambda p: AH.ensure_project_healed(p, trigger="stress", commit="v3", payload_root=ROOT / "harness", force=True), targets))
    self.assertTrue(all(o["status"] == "healed" for o in outs), outs)
    self.assertEqual(GH.guard_health(repo), ("pass", ""))
    # Opt-out switches + --no-auto-self-heal leaves CHAOS_ENGINE_SECRET_GUARD untouched (R1 P1 #1)
    self.assertIn("self_heal.auto", IO.BY_KEY)
    self.assertTrue(IO.BY_KEY["self_heal.auto"].default)
    import argparse
    p = argparse.ArgumentParser()
    IO.add_install_flags(p, entry="install")
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_SECRET_GUARD": "1"}, clear=False):
     ns = p.parse_args(["--no-auto-self-heal"])
     self.assertTrue(ns.no_auto_self_heal)
     resolved_cfg = IC.resolve_config(repo, args=ns, environ={"CHAOS_ENGINE_SECRET_GUARD": "1"})
     self.assertFalse(resolved_cfg.values["self_heal.auto"])
     self.assertTrue(resolved_cfg.values["git_hooks.secret_guard"])
     self.assertEqual(os.environ.get("CHAOS_ENGINE_SECRET_GUARD"), "1")
    # apply_ignore(user_scope_only=True) never mutates .gitignore even when exclude is None (R1 P1 #3)
    nongit = base / "nongit_user"
    nongit.mkdir()
    _wt(nongit / ".gitignore", "keep\n")
    UO.apply_ignore(nongit, commit=False, user_scope_only=True)
    self.assertEqual((nongit / ".gitignore").read_text(encoding="utf-8"), "keep\n")
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_AUTO_SELF_HEAL": "0"}, clear=False):
     self.assertFalse(AH.auto_self_heal_enabled(repo))
     self.assertEqual(AH.ensure_project_healed(repo, trigger="SessionStart")["status"], "skipped-disabled")
    _wt(repo / ".chaos-engine.toml", "[self_heal]\nauto = false\n")
    self.assertFalse(AH.auto_self_heal_enabled(repo))
    # CLI --all-known --check --json + unknown flag returns exit 2 (R1 P1 #4)
    self.assertEqual(AH.self_heal_cli(repo, ["--all-known", "--check", "--json"], GUARD_SRC), 0)
    self.assertEqual(AH.self_heal_cli(repo, ["--bogus-flag"], GUARD_SRC), 2)

 def test_1489_chaos_control_detection_routing_atspi_and_safety(self) -> None:
  with _TD() as td:
   base = Path(td)
   state = base / "state"
   bin_dir = base / "bin"
   bin_dir.mkdir()
   cc_bin = bin_dir / ("chaos-control.cmd" if os.name == "nt" else "chaos-control")
   _wt(cc_bin, "@echo off\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n")
   if os.name != "nt":
    cc_bin.chmod(0o755)
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(state)}, clear=False):
    # Absent binary
    absent = CC.detect_chaos_control(environ={"PATH": str(base / "empty")}, home=base / "nohome")
    self.assertFalse(absent["installed"])
    self.assertEqual(CC.session_hint(absent), "")
    self.assertEqual(CC.select_browser_route(absent, requires_user_auth=True)["route"], "unavailable")

    # Installed + active (live_attach=False -> native-os, NEVER isolated for auth!)
    doc_native = json.dumps({
    "checks": [{"name": "systemd_service", "status": "pass"}, {"name": "browser_and_shaft_readiness", "live_browser_attach_ready": False}],
    "readiness": {"live_browser_attach_ready": False},
    })
    dev_txt = "  - [desktop] rog (linux) role=primary subslot=rog status=active\n"

    def fake_run(argv, **_kw):
     if "doctor" in argv:
      return mock.MagicMock(returncode=0, stdout=doc_native, stderr="")
     if "devices" in argv:
      return mock.MagicMock(returncode=0, stdout=dev_txt, stderr="")
     return mock.MagicMock(returncode=0, stdout="", stderr="")

    cap_native = CC.detect_chaos_control(environ={"PATH": str(bin_dir)}, home=base, runner=fake_run)
    self.assertTrue(cap_native["installed"])
    self.assertTrue(cap_native["active"])
    self.assertEqual(cap_native["desktop_nickname"], "rog")
    self.assertEqual(cap_native["preferred_mode"], "native-os")
    self.assertEqual(CC.session_hint(cap_native), "desktop-control: chaos-control(rog, native-os)")
    self.assertEqual(CC.select_browser_route(cap_native, requires_user_auth=True)["route"], "native_os_live_profile")
    self.assertEqual(CC.select_browser_route(cap_native, requires_user_auth=False, explicit_isolated=True)["route"], "isolated")
    # Warm cache hit
    cap_cached = CC.detect_chaos_control(environ={"PATH": str(bin_dir)}, home=base, runner=fake_run)
    self.assertTrue(cap_cached["cached"])
    # live_attach=True selects Mode 1
    cap_live = {**cap_native, "live_attach_ready": True, "preferred_mode": "live_attach"}
    self.assertEqual(CC.select_browser_route(cap_live, requires_user_auth=True)["route"], "live_attach")
    # Auth workflow never downgrades to isolated even if native_os_ready=False
    cap_no_native = {**cap_native, "live_attach_ready": False, "native_os_ready": False}
    self.assertEqual(CC.select_browser_route(cap_no_native, requires_user_auth=True)["route"], "unavailable")
    # CC-ROUTE-03: AT-SPI2 Python resolution keeps ChaosEngine managed shim AFTER gi-capable Python
    ce_bin = base / "home" / ".local" / "share" / "chaos-engine" / "bin"
    sys_bin = base / "sysbin"
    ce_bin.mkdir(parents=True)
    sys_bin.mkdir(parents=True)
    sys_py = sys_bin / "python3"
    _wt(sys_py, "#!/bin/sh\nexit 0\n")
    if os.name != "nt":
     sys_py.chmod(0o755)
    raw_path = os.pathsep.join([str(ce_bin), str(sys_bin)])
    built_env = CC.build_chaos_control_env(
    {"PATH": raw_path},
    chaos_control_home=base / "no_venv_home",
    runner=lambda argv, **_kw: mock.MagicMock(returncode=(0 if str(sys_py) in argv[0] else 1)),
    )
    self.assertEqual(built_env.get("CHAOS_CONTROL_ATSPI_PYTHON"), str(sys_py))
    parts = built_env["PATH"].split(os.pathsep)
    self.assertLess(parts.index(str(sys_bin)), parts.index(str(ce_bin)))
    # CC-ROUTE-05: policy safety guards + traversal/dotted-op/whitespace-lease bypass defense (R1 P1 #5)
    bad_act = CC.validate_browser_action_policy(
    {"op": "browser.export-cookies", "solve_captcha": True, "app": "1Password", "target_path": "/secret/repo/sub/../a", "mutating": True, "approval_lease_id": "   "},
    blocked_apps=("1password",),
    protected_checkouts=("/secret/repo",),
    )
    self.assertFalse(bad_act["ok"])
    for code in ("LIVE_PROFILE_COOKIE_EXPORT_FORBIDDEN", "AUTH_OR_CAPTCHA_HANDOFF_REQUIRED", "BLOCKED_APP_FORBIDDEN", "PROTECTED_CHECKOUT_FORBIDDEN", "SINGLE_APPROVAL_LEASE_REQUIRED"):
     self.assertIn(code, bad_act["violations"])
    ok_act = CC.validate_browser_action_policy({"op": "desktop.observe", "app": "firefox", "mutating": True, "approval_lease_id": "lease-1"}, blocked_apps=("1password",))
    self.assertTrue(ok_act["ok"])
    # On-demand routing reference registered (+0 B L1)
    self.assertTrue((references_root(ROOT) / "chaos-control-browser-routing.md").is_file())
    self.assertIn("chaos-control-browser-routing.md", (references_root(ROOT) / "level-1-catalog.md").read_text(encoding="utf-8"))

 def test_1488_1489_adv_r2_regressions(self) -> None:
  """Adv R2 regressions: lock exception propagation, per-repo opt-out, --help side-effect, protected parity, CC env/clock/ops."""
  with _TD() as td:
   base = Path(td)
   state = base / "state"
   data = base / "data"
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(state), "XDG_DATA_HOME": str(data)}, clear=False):
    # R2 P1: _advisory_lock and _repo_hook_lock propagate caller exceptions without RuntimeError
    with self.assertRaises(ValueError):
     with AH._advisory_lock(state / "t.lock"):
      raise ValueError("boom-ah")
    repo = base / "repo"
    _init_git(repo)
    with self.assertRaises(ValueError):
     with GH._repo_hook_lock(repo / ".git"):
      raise ValueError("boom-gh")
    # R2 P2 #2: per-repo [self_heal] auto = false respected in sweep, prompt, and tool triggers
    opted = base / "opted-out-repo"
    _init_git(opted)
    _wt(opted / ".chaos-engine.toml", "[self_heal]\nauto = false\n")
    AH.register_known_project(opted, opted / ".git", scope="user", commit="c1", status="seen")
    sw = AH.sweep_known_projects(commit="c1", payload_root=ROOT, current_project=repo, max_workers=2)
    by_proj = {Path(r["project"]).resolve(): r for r in sw["results"]}
    self.assertEqual(by_proj[opted.resolve()]["status"], "skipped-disabled")
    self.assertFalse((opted / ".git" / "chaos-engine-hooks").exists())
    p_res = AH.heal_prompt_targets(f"fix {opted}", cwd=repo, commit="c1", payload_root=ROOT)
    self.assertTrue(any(Path(r["project"]).resolve() == opted.resolve() and r["status"] == "skipped-disabled" for r in p_res))
    t_res = AH.heal_tool_targets("read_file", {"Path": str(opted / "README.md")}, cwd=repo, commit="c1", payload_root=ROOT)
    self.assertEqual(t_res[0]["status"], "skipped-disabled")
    # R2 P2 #3: tool.py self-heal --help has zero side effects on hooks
    bare_repo = base / "help-only"
    _init_git(bare_repo)
    proc_help = subprocess.run([sys.executable, str(ROOT / "harness" / "tool.py"), "self-heal", "--project", str(bare_repo), "--help"], capture_output=True, text=True, check=False)
    self.assertEqual(proc_help.returncode, 0)
    self.assertFalse((bare_repo / ".git" / "chaos-engine-hooks").exists())
    # R2 P2 #4: _FAST_WARM invalidates when CHAOS_ENGINE_USER_PAYLOAD upgrades to a new payload dir
    AH._WARM_MEMO.clear()
    AH._FAST_WARM.clear()
    for tag in ("p1", "p2"):
     rdir = base / tag / "runtime"
     rdir.mkdir(parents=True, exist_ok=True)
     for fn in ("secret_guard.py", "git_hooks.py", "commit_identity.py"):
      (rdir / fn).write_bytes((runtime_root(ROOT) / fn).read_bytes())
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_PAYLOAD": str(base / "p1")}, clear=False):
     AH.ensure_project_healed(repo, trigger="session-start")
     w1 = AH.ensure_project_healed(repo, trigger="session-start")
     self.assertTrue(w1.get("warm"))
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_PAYLOAD": str(base / "p2")}, clear=False):
     w2 = AH.ensure_project_healed(repo, trigger="session-start")
     self.assertFalse(w2.get("warm"))
     self.assertEqual(w2["status"], "healed")
    # R2 P2 #6: protected checkouts report skipped-protected in known_projects_parity_report
    prot = base / "protected-client-repo"
    _init_git(prot)
    AH.register_known_project(prot, prot / ".git", scope="user", commit="c1", status="seen")
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_PROTECTED_CHECKOUTS": str(prot)}, clear=False):
     rep = AH.known_projects_parity_report(commit="c1", payload_root=ROOT)
    prot_rows = [r for r in rep["projects"] if Path(r["project"]).resolve() == prot.resolve()]
    self.assertEqual(prot_rows[0]["status"], "skipped-protected")
    # R2 P2 #7: base_env CHAOS_ENGINE_USER_DIR, clock jump guard, colon/slash op normalization
    custom_ce = base / "custom-ce" / "bin"
    custom_ce.mkdir(parents=True)
    self.assertTrue(CC._is_ce_managed_python_dir(str(custom_ce), environ={"CHAOS_ENGINE_USER_DIR": str(base / "custom-ce")}))
    bad_ops = CC.validate_browser_action_policy({"op": "browser:export-cookies"})
    self.assertIn("LIVE_PROFILE_COOKIE_EXPORT_FORBIDDEN", bad_ops["violations"])
    bad_ops2 = CC.validate_browser_action_policy({"op": "browser/solve_captcha"})
    self.assertIn("AUTH_OR_CAPTCHA_HANDOFF_REQUIRED", bad_ops2["violations"])


if __name__ == "__main__":
 unittest.main()
