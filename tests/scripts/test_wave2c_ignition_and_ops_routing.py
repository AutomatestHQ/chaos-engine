"""Regression tests for PR 2C: #1253 Quantum Ignition & #1264/#1265 Ops/Hook Arbitration."""
from __future__ import annotations
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
for _p in (str(ROOT), str(HARNESS)):
 if _p not in sys.path:
  sys.path.insert(0, _p)
from runtime import (  # noqa: E402
 brain_cli,
 ce_ui,
 ce_ui_ignition,
 dependencies,
 first_prompt_converger,
 host_preflight,
 liveness,
 project_skill_scanner,
 setup_optimizer,
 upgrade_manifest,
)
def _load(name: str, path: Path):
 spec = importlib.util.spec_from_file_location(name, path)
 assert spec and spec.loader
 mod = importlib.util.module_from_spec(spec)
 sys.modules[name] = mod
 spec.loader.exec_module(mod)
 return mod
GUARD = _load("ce_guard_w2c", HARNESS / "hooks" / "guard.py")
DGATE = _load("ce_dgate_w2c", HARNESS / "hooks" / "delegation_gate.py")
ADMIN_R = _load("ce_admin_w2c", HARNESS / "hooks" / "guard_policies" / "admin_receipt.py")
BOOTSTRAP = _load("ce_boot_w2c", ROOT / "installer" / "bootstrap.py")
INSTALL = _load("ce_inst_w2c", ROOT / "installer" / "install.py")
class QuantumIgnition1253Tests(unittest.TestCase):
 def test_polyglot_install_launcher_and_deprecations(self) -> None:
  raw = (ROOT / "install").read_bytes()
  self.assertNotIn(b"\r\n", raw)
  text = raw.decode("utf-8")
  self.assertIn("https://docs.automatest.org/install", text)
  self.assertIn("& {", text)
  self.assertNotIn("\n  exit ", text)
  if os.name != "nt":
   res = subprocess.run(["sh", "-n", str(ROOT / "install")], capture_output=True, text=True, check=False)
   self.assertEqual(0, res.returncode, res.stderr)
   bad = subprocess.run(
    ["sh", str(ROOT / "install")],
    env={**os.environ, "CHAOS_ENGINE_REPO": "../evil/repo"},
    capture_output=True, text=True, check=False,
   )
   self.assertEqual(2, bad.returncode)
  ps1 = (ROOT / "install.ps1").read_bytes()
  self.assertFalse(ps1.startswith(b"\xef\xbb\xbf"))
  self.assertIn(b"SUNSET: 2027-01-23", ps1)
  self.assertIn("SUNSET: 2027-01-23", (ROOT / "install.sh").read_text(encoding="utf-8"))
 def test_hidpi_five_tiers_and_numeric_bounds(self) -> None:
  self.assertEqual(5, ce_ui_ignition.detect_display_caps(environ={"NO_COLOR": "1"}, probe=False).tier)
  self.assertEqual(5, ce_ui_ignition.detect_display_caps(environ={"TERM": "dumb"}, probe=False).tier)
  self.assertEqual(1, ce_ui_ignition.detect_display_caps(environ={"TERM_PROGRAM": "ghostty", "COLORTERM": "truecolor"}, probe=False).tier)
  self.assertEqual(2, ce_ui_ignition.detect_display_caps(environ={"TERM_PROGRAM": "WezTerm", "COLORTERM": "truecolor"}, probe=False).tier)
  self.assertEqual(3, ce_ui_ignition.detect_display_caps(environ={"TERM": "xterm-sixel"}, probe=False).tier)
  self.assertEqual(4, ce_ui_ignition.detect_display_caps(environ={"COLORTERM": "truecolor", "TMUX": "1", "TERM_PROGRAM": "ghostty"}, probe=False).tier)
  self.assertEqual(5, ce_ui.load_hidpi_caps(environ={"NO_COLOR": "1"}, probe=False).tier)
  kitty = ce_ui_ignition.encode_kitty_png(b"\x89PNG\r\n\x1a\n" + b"A" * 4000, cols=10)
  self.assertIn("\x1b_Ga=T,f=100,t=d,q=2,C=1,c=10,m=1;", kitty)
  self.assertIn("\x1b_Gm=0;", kitty)
  self.assertIn("\x1b]1337;File=inline=1;width=10;", ce_ui_ignition.encode_iterm2_image(b"PNG", width=10))
  self.assertTrue(ce_ui_ignition.encode_sixel_stub().startswith("\x1bP0;1;q"))
  self.assertTrue(ce_ui_ignition.render_quadrant_mark([[(0, 51, 92), (196, 22, 42)], [(255, 255, 255), (82, 99, 120)]]))
  self.assertEqual("\x1b]9;4;0\x07", ce_ui_ignition.osc94_progress(0, state=0))
  self.assertEqual("\x1b]9;4;1;50\x07", ce_ui_ignition.osc94_progress(50))
  buf = io.StringIO()
  caps = ce_ui_ignition.DisplayCaps(tier=1, cols=80, compact=False, truecolor=True, sync_output=True, osc94_progress=True)
  ce_ui_ignition.render_sync_frame("hi", caps=caps, stream=buf)
  self.assertEqual(f"{ce_ui_ignition.SYNC_BEGIN}hi{ce_ui_ignition.SYNC_END}", buf.getvalue())
  for bad in (float("nan"), float("inf"), True):
   with self.assertRaises(ValueError):
    ce_ui_ignition.osc94_progress(bad)  # type: ignore[arg-type]
 def test_converger_git_exclude_skill_scanner_and_catalog(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   root = Path(td) / "repo"
   state = Path(td) / "state"
   root.mkdir()
   subprocess.run(["git", "init", "-q", str(root)], check=True)
   (root / "CLAUDE.md").write_text("# Team Rules\n", encoding="utf-8")
   (root / ".claude" / "skills" / "demo").mkdir(parents=True)
   (root / ".claude" / "skills" / "demo" / "SKILL.md").write_text("description: Demo custom skill\n", encoding="utf-8")
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(state)}, clear=False):
    r1 = first_prompt_converger.converge_worktree(root, scope="user", version="3.0.0", commit="a" * 40)
    self.assertEqual("updated", r1["status"])
    self.assertFalse(r1["fastPath"])
    self.assertFalse((root / ".gitignore").exists())
    exc = (root / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    self.assertIn(first_prompt_converger.EXCLUDE_BEGIN, exc)
    self.assertIn(".chaos-engine-state/", exc)
    r2 = first_prompt_converger.converge_worktree(root, scope="user", version="3.0.0", commit="a" * 40)
    self.assertTrue(r2["fastPath"])
    loaded = project_skill_scanner.load_custom_skills_index(root)
    paths = {s["path"] for s in loaded}
    self.assertIn("CLAUDE.md", paths)
    self.assertIn(".claude/skills/demo/SKILL.md", paths)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
     rc = brain_cli.catalog_command(["--project", str(root), "--json"])
    self.assertEqual(0, rc)
    doc = json.loads(buf.getvalue())
    self.assertEqual(2, len(doc.get("custom_skills") or []))
 def test_scanner_and_fan_hold_reject_symlinks(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   root = Path(td) / "repo"
   root.mkdir()
   outside = Path(td) / "secret.md"
   outside.write_text("# Outside\n", encoding="utf-8")
   link = root / "GEMINI.md"
   try:
    link.symlink_to(outside)
   except (OSError, NotImplementedError) as exc:
    self.skipTest(f"symlinks unavailable: {exc}")
   out_dir = Path(td) / "out"
   res = project_skill_scanner.scan_and_assimilate(root, scope="user", output_dir=out_dir)
   self.assertEqual(0, res["count"])
   sdir = Path(td) / "state"
   sdir.mkdir()
   (sdir / host_preflight.FAN_HOLD_FILENAME).symlink_to(outside)
   with self.assertRaises(PermissionError):
    host_preflight.orchestrator_fan_hold(sdir, action="acquire")
 def test_user_scope_zero_cwd_writes_and_mcp_transport_preservation(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   proj = Path(td) / "proj"
   state = Path(td) / "state"
   data = Path(td) / "data"
   proj.mkdir()
   (proj / ".chaos-engine").mkdir()
   (proj / ".claude").mkdir()
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(state)}, clear=False):
    console_p, _ = BOOTSTRAP.write_failure_artifacts(proj, None, RuntimeError("boom"), scope="user")
    self.assertTrue(Path(console_p).resolve().is_relative_to(state.resolve()))
    self.assertFalse((proj / ".chaos-engine-state").exists())
   upgrade_manifest.record_user_manifest_and_report(
    data_root=data, state_root=state, project=proj, commit="b" * 40,
    version_str="3.0.0", previous_commit="a" * 40, records=[], kept_edited=["x"], healed=[],
   )
   self.assertFalse((proj / "upgrade-report.md").exists())
   self.assertTrue((state / "upgrade-report.md").is_file())
   args = type("A", (), {"project": proj, "commit": "a" * 40, "source": ROOT})()
   def _touch_existing(**_kw):
    os.utime(proj / ".claude", None)
    return {"status": "installed", "files": []}
   with mock.patch("runtime.user_layer.install_user_layer", side_effect=_touch_existing):
    self.assertEqual("installed", INSTALL._install_user_scope(args)["status"])
   def _write_file_in_proj(**_kw):
    f = proj / "leaked.txt"
    f.write_text("x", encoding="utf-8")
    return {"status": "installed", "files": [str(f)]}
   with mock.patch("runtime.user_layer.install_user_layer", side_effect=_write_file_in_proj):
    with self.assertRaisesRegex(RuntimeError, "CE_SCOPE_USER_WROTE_PROJECT"):
     INSTALL._install_user_scope(args)
   home = Path(td) / "home"
   (home / ".claude").mkdir(parents=True)
   (proj / ".mcp.json").write_text(
    json.dumps({"mcpServers": {"s1": {"type": "sse", "url": "https://mcp.example/sse"}, "s2": {"type": "streamable-http", "url": "https://mcp.example/http"}}}),
    encoding="utf-8",
   )
   setup_optimizer.convert_host_mcps_to_cli(proj, home=home, scope="project")
   cli_cfg = json.loads((proj / ".chaos-engine" / "mcp-cli.json").read_text(encoding="utf-8"))
   self.assertEqual("sse", cli_cfg["mcpServers"]["s1"]["transport"])
   self.assertEqual("sse", cli_cfg["mcpServers"]["s1"]["type"])
   self.assertEqual("streamable-http", cli_cfg["mcpServers"]["s2"]["transport"])
class OpsArbitrationAndHookFriction1264Tests(unittest.TestCase):
 def test_mempalace_priority_argv_cross_os(self) -> None:
  cmd = ["python3", "deps.py", "mempalace-index", "/p", "--", "mempalace", "mine", "."]
  which_both = lambda name: f"/usr/bin/{name}" if name in {"nice", "ionice"} else None
  which_nice = lambda name: "/usr/bin/nice" if name == "nice" else None
  self.assertEqual(["nice", "-n", "19", "ionice", "-c", "3", *cmd], dependencies.mempalace_priority_argv(cmd, system="linux", which=which_both))
  self.assertEqual(["nice", "-n", "19", *cmd], dependencies.mempalace_priority_argv(cmd, system="linux", which=which_nice))
  self.assertEqual(["nice", "-n", "19", *cmd], dependencies.mempalace_priority_argv(cmd, system="darwin", which=which_both))
  self.assertEqual(cmd, dependencies.mempalace_priority_argv(cmd, system="win32", which=which_both))
 def test_host_tuning_hints_fan_hold_and_telemetry(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   repo = Path(td) / "repo"
   (repo / ".git").mkdir(parents=True)
   hints = host_preflight.host_tuning_hints(
    repo, environ={}, git_config_reader=lambda _r, _k: "", platform="linux",
   )
   self.assertEqual(2, len(hints))
   self.assertIn("PYTHONPYCACHEPREFIX", hints[0])
   self.assertIn("feature.manyFiles=true", hints[1])
   clean = host_preflight.host_tuning_hints(
    repo, environ={"PYTHONPYCACHEPREFIX": "/tmp/pyc"}, git_config_reader=lambda _r, _k: "true", platform="linux",
   )
   self.assertEqual([], clean)
   sdir = Path(td) / "state"
   acq = host_preflight.orchestrator_fan_hold(sdir, action="acquire", ttl_seconds=600, now=1000.0)
   self.assertTrue(acq["active"])
   self.assertTrue(host_preflight.orchestrator_fan_hold(sdir, action="status", now=1200.0)["active"])
   self.assertFalse(host_preflight.orchestrator_fan_hold(sdir, action="status", now=2000.0)["active"])
   rel = host_preflight.orchestrator_fan_hold(sdir, action="release")
   self.assertTrue(rel["released"])
   for bad_ttl in (10, 999999, float("nan"), True):
    with self.assertRaises(ValueError):
     host_preflight.orchestrator_fan_hold(sdir, action="acquire", ttl_seconds=bad_ttl)  # type: ignore[arg-type]
   rec = host_preflight.format_thermal_telemetry(event="preflight", loadavg=2.1, mem_avail_mb=8192, power_profile="performance", fan_rpm="8200/4500", tctl_c=72.9, edge_c=52.0)
   self.assertEqual(72.9, rec["Tctl"])
   with self.assertRaises(ValueError):
    host_preflight.format_thermal_telemetry(event="bad", tctl_c=float("nan"))
 def test_delegation_high_effort_complex_scope_allowed_without_escalation(self) -> None:
  base = {"rung": "paid", "effort": "high", "free": "owner-approved", "why": "epic wave", "brief_ok": True, "tier": "cheapest", "escalated": False, "prior": ""}
  self.assertIn("paid effort starts at low", DGATE.validate(base) or "")
  self.assertIn("paid effort starts at low", DGATE.validate({**base, "complex_scope": "false"}) or "")
  self.assertIsNone(DGATE.validate({**base, "complex_scope": True}))
  self.assertIsNone(DGATE.validate({**base, "skip_reason": "epic-skips-free"}))
  self.assertIsNone(DGATE.validate({**base, "follows_report": True, "writer_tier": "high", "escalation_reason": "follows-adv-or-ci-report"}))
  self.assertIn("stops at high", DGATE.validate({**base, "complex_scope": True, "effort": "max"}) or "")
  self.assertEqual([], dependencies.mempalace_priority_argv([]))
  self.assertNotEqual(5, ce_ui_ignition.detect_display_caps(environ={"NO_COLOR": "", "COLORTERM": "truecolor"}, probe=False).tier)
  self.assertTrue(ce_ui_ignition.render_quadrant_mark([[(6, 8, 13)], [(242, 247, 255), (255, 59, 77)]]))
 def test_cmd_bound_heredoc_and_version_probes(self) -> None:
  w2 = GUARD._policy("w2_barriers")
  ev = {"hook_event_name": "PreToolUse", "cwd": str(ROOT)}
  for ok_cmd in (
   "cat > brief.md <<'EOF'\nmvn test\npytest tests/\nEOF",
   "cat > brief.md <<EOF\nRun mvn clean verify\nEOF",
   "echo '<<\n\\\nmvn test'",
   "mvn -version",
   "mvn -v",
   "gradle -version",
   "npm -v",
  ):
   self.assertEqual("", w2.check_event(ev, "Bash", {"command": ok_cmd}, (ok_cmd,), ROOT), ok_cmd)
  for bad_cmd in (
   "cat > brief.md <<EOF\n$(mvn test)\nEOF",
   "cat > brief.md <<EOF\n'$(mvn test)'\nEOF",
   "cat > brief.md <<EOF\n`echo \\`mvn test\\``\nEOF",
   "cat > brief.md <<EOF\n$(# )\nmvn test\n)\nEOF",
   "cat <<EOF\n$(case x in x) mvn test;; esac)\nEOF",
   "cat <<EOF\n$(case x in a) echo ok;; b) mvn test;; esac)\nEOF",
   "cat <<EOF\n$(case x in (a|b) mvn test;; esac)\nEOF",
   "cat <<EOF\n$(case x in x) mvn test && echo in;; esac)\nEOF",
   "cat <<EOF\n$(case x in x) mvn test; case y in y) echo ok;; esac;; esac)\nEOF",
   "cat <<EOF\n$(case x in x) echo 'a)b' && mvn test;; esac)\nEOF",
   "cat <<EOF\n$(case 'a)b' in a) echo ok;; 'a)b') mvn test;; esac)\nEOF",
   "cat <<EOF\n$(case $'a\\'b)' in a) echo ok;; $'a\\'b)') mvn test;; esac)\nEOF",
   "cat <<EOF\n$(echo $'a\\'b)' && mvn test)\nEOF",
   "echo '<<' # \\\nmvn test",
   "echo 'foo\\\nbar'\nmvn test",
   "bash <<'EOF'\nmvn test\nEOF",
   "cat <<'EOF' | bash\nmvn test\nEOF",
   "cd /tmp && bash <<'EOF'\npytest tests/\nEOF",
   "echo ok; python3 - <<'EOF'\nimport pytest; pytest.main([])\nEOF",
   "cat <<'EOF' \\\n| bash\nmvn test\nEOF",
   "cat <<'E'OF\nhi\nEOF\nmvn test",
   "echo $'foo\\' <<\"EOF\"'\nmvn test",
   "cat <<EOF\nmvn test",
   "sh <<EOF\npytest tests/\nEOF",
   "python3 - <<'EOF'\nimport pytest; pytest.main([])\nEOF",
   "echo ok # <<EOF\nmvn test",
   "mvn test",
   "mvn -v test",
   "npm -v test",
   "pytest -v tests/",
  ):
   self.assertIn("CE-CMD-BOUND-001", w2.check_event(ev, "Bash", {"command": bad_cmd}, (bad_cmd,), ROOT), bad_cmd)
 def test_admin_receipt_no_substring_false_positive_and_keeps_injection_block(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   root = Path(td)
   for ok_cmd in (
    'echo "merged_cc196_$(date)" && gh pr checks 196',
    'gh pr view 196 --json mergeable && echo "$(date)"',
    'echo "gh pr merge 1234 --squash"',
    "gh pr create --body \"$(cat <<'EOF'\nUse gh pr merge --merge (never --squash).\nEOF\n)\"",
    "gh issue create --title 't' --body-file - <<'EOF'\nMention gh pr merge 1 in repo's docs.\nEOF\n",
   ):
    self.assertEqual("", ADMIN_R.admin_merge_block((ok_cmd,), root), ok_cmd)
   create_subst = ADMIN_R.admin_merge_block(("gh pr create --body \"$(cat <<EOF\nmention gh pr merge\nEOF\n)\"",), root)
   self.assertIn("--body-file", create_subst)
   self.assertNotIn("refused gh pr merge", create_subst)
   for bad_cmd in (
    "gh pr merge 196 --merge --admin $(id)",
    "gh pr $(echo merge) 196 --admin",
    "gh -R o/r pr $(echo merge) 196",
    "gh $(echo pr) merge 196",
    "echo $(gh pr merge 196 --squash)",
    "echo `echo \\`gh pr merge --squash\\``",
    'echo "$(case x in x) gh pr merge --squash;; esac)"',
    'echo "$(# )\ngh pr merge --squash\n)"',
    "echo $\\\n(gh pr merge --squash)",
    "cat <(gh pr merge 196 --admin)",
    "$(echo gh) pr merge 196",
    "gh pr merge 196 --squash",
    "bash <<'EOF'\ngh pr merge 196 --squash\nEOF\n",
    "cat <<'EOF' | bash\ngh pr merge 196 --squash\nEOF\n",
    "cat <<'EOF' | env bash\ngh pr merge 196 --squash\nEOF\n",
    "cat <<'EOF' | 'bash'\ngh pr merge 196 --squash\nEOF\n",
    "eval \"$(cat <<'EOF'\ngh pr merge 196 --squash\nEOF\n)\"",
    "bash -c \"$(cat <<'EOF'\ngh pr merge 196 --squash\nEOF\n)\"",
    "echo # <<'EOF'\ngh pr merge 196 --squash\nEOF\n",
    "cat <<'EOF'\ngh pr merge 196 --squash\n",
    "python3 - <<'PY'\nimport os; os.system(\"$(gh pr merge 196 --squash)\")\nPY\n",
    "gh pr create --body \"$(cat <<'EOF'\nbody\nEOF\n)\" && gh pr merge 196 --squash",
    "gh pr create --body \"$(cat <<'EOF'\nbody\nEOF\n; gh pr merge 196 --squash)\"",
    'echo "\ngh pr create --body-file - <<\'EOF\'\n"; gh pr merge 196 --squash; echo "\nEOF\n"',
    "echo '\ngh pr create --body-file - <<\\EOF\n'; gh pr merge 196 --squash; echo '\nEOF\n'",
    "echo '\ngh pr create --body-file - <<\"EOF\"\n'; gh pr merge 196 --squash; echo '\nEOF\n'",
    "sh -c '\ngh pr create --body-file - <<\\EOF\n'; gh pr merge 196 --squash; : '\nEOF\n'",
    "echo '\ngh pr create --body \"$(cat <<\\EOF\n'; gh pr merge 196 --squash; echo \"\nEOF\n)\"",
    "# \u2028gh pr create --body-file - <<'EOF'\ngh pr merge 196 --squash\nEOF\n",
    "# \u2029gh pr create --body-file - <<'EOF'\ngh pr merge 196 --squash\nEOF\n",
    "# \u0085gh pr create --body-file - <<'EOF'\ngh pr merge 196 --squash\nEOF\n",
    "cat <<'OUTER'\ngh pr create --body-file - <<'EOF'\ngh pr merge 196 --squash\nEOF\nOUTER\n",
    "gh pr create --title '<<-' --body-file - <<'EOF'\ngh pr merge 196 --squash\n\tEOF\n",
   ):
    self.assertNotEqual("", ADMIN_R.admin_merge_block((bad_cmd,), root), bad_cmd)
   import time
   for redos_in in ('A="x" ' * 40 + "<<\n", "A='x' " * 40 + "<<\n", "gh pr create " + "--body-file - " * 100 + "<<\n"):
    t0 = time.monotonic()
    self.assertEqual(redos_in, ADMIN_R._strip_inert_heredocs(redos_in))
    self.assertLess(time.monotonic() - t0, 0.2, redos_in[:40])
   self.assertIn("gh pr merge 196 --squash", ADMIN_R._strip_inert_heredocs('echo "\ngh pr create --body-file - <<\'EOF\'\n"; gh pr merge 196 --squash; echo "\nEOF\n"'))
   self.assertIn("gh pr merge 196 --squash", ADMIN_R._strip_inert_heredocs("# \u2028gh pr create --body-file - <<'EOF'\ngh pr merge 196 --squash\nEOF\n"))
   self.assertIn("gh pr merge 196 --squash", ADMIN_R._strip_inert_heredocs("gh pr create --title '<<-' --body-file - <<'EOF'\ngh pr merge 196 --squash\n\tEOF\n"))
   self.assertNotIn("Mention gh pr merge", ADMIN_R._strip_inert_heredocs("echo ok\r\ngh pr create --title 't' --body-file - <<'EOF'\r\nMention gh pr merge 1.\r\nEOF\r\n"))
 def test_liveness_idle_and_parent_scope_noise_eliminated(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   root = Path(td)
   liveness.record_heartbeat(root, "p1:agent:done-tool", parent_session_id="p1", host="antigravity", event="PostToolUse", in_flight_tool="", status="idle", now=10.0)
   liveness.record_heartbeat(root, "p1:agent:long-mvn", parent_session_id="p1", host="antigravity", event="PreToolUse", in_flight_tool="run_command", timeout_s=600.0, status="running", now=100.0)
   liveness.record_heartbeat(root, "other:agent:hung", parent_session_id="other", host="antigravity", event="PreToolUse", in_flight_tool="run_command", status="running", now=10.0)
   liveness.record_heartbeat(root, "other2:agent:nopar", host="antigravity", event="PreToolUse", in_flight_tool="run_command", status="running", now=10.0)
   self.assertEqual([], liveness.stall_alerts(root, stale_seconds=300.0, exclude_session="p1", viewer_session="p1", now=500.0))
   liveness.record_heartbeat(root, "p1:agent:hung", parent_session_id="p1", host="antigravity", event="PreToolUse", in_flight_tool="run_command", status="running", now=10.0)
   alerts = liveness.stall_alerts(root, stale_seconds=300.0, exclude_session="p1", viewer_session="p1", now=500.0)
   self.assertEqual(1, len(alerts))
   self.assertIn("p1:agent:hung", alerts[0])
 def test_architect_intake_banner_suppressed_with_active_receipt_or_plan(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   root = Path(td)
   sid = "sess-intake-1265"
   ev = {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": sid, "prompt": "design and overhaul the whole billing system architecture"}
   GUARD._mark_entry_injected(sid)
   buf1 = io.StringIO()
   with contextlib.redirect_stdout(buf1):
    GUARD._prompt_entry(ev, "UserPromptSubmit", sid, "claude")
   self.assertIn("Architect intake:", buf1.getvalue())
   DGATE.write_direct_receipt(root, why="active session", session_id=sid)
   buf2 = io.StringIO()
   with contextlib.redirect_stdout(buf2):
    GUARD._prompt_entry(ev, "UserPromptSubmit", sid, "claude")
   self.assertNotIn("Architect intake:", buf2.getvalue())
 def test_r1_r2_hardening_install_symlink_parent_and_glob_tracked_rules(self) -> None:
  if os.name != "nt":
   for bad_repo in ("a/b/c", "-evil/repo", ".evil/repo", "a//b"):
    res = subprocess.run(["sh", str(ROOT / "install")], env={**os.environ, "CHAOS_ENGINE_REPO": bad_repo}, capture_output=True, text=True, check=False)
    self.assertEqual(2, res.returncode, bad_repo)
   for bad_ref in ("-main", "a//b", "./main", "/main"):
    res = subprocess.run(["sh", str(ROOT / "install")], env={**os.environ, "CHAOS_ENGINE_REF": bad_ref}, capture_output=True, text=True, check=False)
    self.assertEqual(2, res.returncode, bad_ref)
  with tempfile.TemporaryDirectory() as td:
   sdir = Path(td) / "state"
   sdir.mkdir()
   (sdir / host_preflight.FAN_HOLD_FILENAME).write_text(json.dumps({"expires_at": True}), encoding="utf-8")
   self.assertFalse(host_preflight.orchestrator_fan_hold(sdir, action="status")["active"])
   repo = Path(td) / "repo"
   repo.mkdir()
   subprocess.run(["git", "init", "-q", str(repo)], check=True)
   exc = repo / ".git" / "info" / "exclude"
   exc.parent.mkdir(parents=True, exist_ok=True)
   exc.write_text(f"{first_prompt_converger.EXCLUDE_END}\nkeep\n{first_prompt_converger.EXCLUDE_BEGIN}\n", encoding="utf-8")
   res = first_prompt_converger.apply_git_info_exclude(repo)
   self.assertTrue(res["updated"])
   self.assertIn("keep", exc.read_text(encoding="utf-8"))
   self.assertTrue(first_prompt_converger._rule_matches_tracked(".claude/skills/chaos-engine/", {".claude/skills/chaos-engine/SKILL.md"}))
   self.assertTrue(first_prompt_converger._rule_matches_tracked(".agents/skills/shaft-*/", {".agents/skills/shaft-mcp/SKILL.md"}))
   self.assertTrue(first_prompt_converger._rule_matches_tracked("custom-skills-index.json", {"nested/custom-skills-index.json"}))
   real_base = Path(td) / "real_base"
   real_base.mkdir()
   link_base = Path(td) / "link_base"
   try:
    link_base.symlink_to(real_base)
   except (OSError, NotImplementedError) as exc_err:
    self.skipTest(f"symlinks unavailable: {exc_err}")
   sub_state = link_base / "st"
   self.assertTrue(host_preflight.orchestrator_fan_hold(sub_state, action="acquire", ttl_seconds=600, now=1000.0)["active"])
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": str(sub_state)}, clear=False):
    cpath, _ = BOOTSTRAP.write_failure_artifacts(repo, None, RuntimeError("boom"), scope="user")
    self.assertTrue(Path(cpath).is_file())
class Ws1aIgnitionThemeRsiTests(unittest.TestCase):
 def test_ign_ux_theme_wizard_and_hidpi_wiring(self) -> None:
  from runtime import ce_ui_hidpi
  from runtime.installer_ux import wizard
  expected = ("claude", "codex", "grok", "gemini", "copilot", "opencode", "cursor", "antigravity", "grok-bot", "openbot")
  self.assertEqual(expected, wizard.DETECTABLE_HOSTS)
  for h in expected:
   self.assertIn(h, wizard.HOST_LABELS)
   self.assertIn(h, wizard.HOST_ACTIVATION)
  # assert-justified: replaced dead or-truthy expression with exact assertEqual on next line
  self.assertEqual(["antigravity"], wizard.detected_hosts(which=lambda n: "/bin/agy" if n == "agy" else None))
  card_fb = wizard.next_60_card("antigravity", which=lambda _n: None)
  self.assertIn("chaos doctor", card_fb)
  self.assertIn("chaos upgrade", card_fb)
  self.assertIn("chaos uninstall", card_fb)
  self.assertIn("Fallback", card_fb)
  self.assertNotIn("Fallback", wizard.next_60_card("claude", which=lambda _n: "/bin/chaos"))
  self.assertEqual("dark", ce_ui_ignition.resolve_theme_mode({}))
  self.assertEqual("light", ce_ui_ignition.resolve_theme_mode({"COLORFGBG": "0;15"}))
  self.assertEqual("dark", ce_ui_ignition.resolve_theme_mode({"COLORFGBG": "15;0"}))
  self.assertEqual("light", ce_ui_ignition.resolve_theme_mode({"CHAOS_ENGINE_THEME": "light", "COLORFGBG": "15;0"}))
  self.assertEqual("dark", ce_ui_ignition.resolve_theme_mode({"COLORFGBG": "0;\u00b2"}))
  with mock.patch.dict(os.environ, {"NO_COLOR": "1"}, clear=False):
   self.assertNotIn("\x1b", ce_ui_hidpi.render_emblem(tty=True))
  self.assertNotIn("\x1b", ce_ui_hidpi.render_emblem(environ={"CHAOS_ENGINE_JSON": "1"}, tty=True))
  self.assertIn("#0!32~", ce_ui_hidpi.render_sixel())
  self.assertIn("size=", ce_ui_hidpi.render_iterm2())
  self.assertNotIn("48;2;255;255;255m", ce_ui_hidpi.render_quadrant24(environ={"COLORFGBG": "15;0"}))
  self.assertIn("48;2;255;255;255m", ce_ui_hidpi.render_quadrant24(environ={"COLORFGBG": "0;15"}))
  self.assertNotIn("48;2;255;255;255m", "\n".join(ce_ui.render_caliber_hidpi_emblem(tier=4, environ={"COLORFGBG": "15;0"})))
  kitty_lines = BOOTSTRAP.brand_lines(width=80, color=True, unicode=True, truecolor=True, tty=True, environ={"KITTY_WINDOW_ID": "1", "COLORTERM": "truecolor"})
  self.assertIn("\x1b_Ga=T", kitty_lines[0])
  self.assertTrue(kitty_lines[0].endswith("\x1b\\"))
  wiz_out = io.StringIO()
  BOOTSTRAP.run_first_run_wizard(project=ROOT, repository="AutomatestHQ/chaos-engine", with_maven_tools=False, input_stream=io.StringIO("y\ny\n"), output=wiz_out, which=lambda _n: None)
  self.assertIn("ChaosEngine first-run wizard", wiz_out.getvalue())
  self.assertNotIn("\x1b[38;2;", wiz_out.getvalue())
  for rel in ("docs/brand/installer-ignition-cockpit.svg", "docs/assets/chaosengine-hero-demo.svg", "docs/assets/chaosengine-hook-pipeline.svg", "docs/assets/chaos-safety-and-portability.svg"):
   self.assertIn("prefers-color-scheme: light", (ROOT / rel).read_text(encoding="utf-8"), rel)
 def test_rsi_shell_lex_atomic_io_shim_and_delivery_rules(self) -> None:
  import stat
  from runtime import atomic_io, user_layer
  sl = _load("ce_slex_w2c", HARNESS / "hooks" / "guard_policies" / "shell_lex.py")
  ssg = _load("ce_ssg_w2c", HARNESS / "hooks" / "_secret_sandbox_guard.py")
  self.assertEqual(["a", "b"], sl.split_raw_shell_segments("a | b", include_pipes=True))
  self.assertEqual(["a | b", "c"], sl.split_raw_shell_segments("a | b && c", include_pipes=False))
  self.assertEqual(["echo ok 2>&1", "ls"], ssg._split_shell_segments("echo ok 2>&1 && ls"))
  self.assertEqual(["a | b", "c"], DGATE._split_shell_statements_dg("a | b; c"))
  with tempfile.TemporaryDirectory() as td:
   base = Path(td)
   target = base / "secret.txt"
   atomic_io.atomic_write_text(target, "a\r\nb\r\n", fsync=False)
   self.assertEqual(b"a\nb\n", target.read_bytes())
   atomic_io.atomic_write_text(target, "a\r\nb\r\n", fsync=False, newline="")
   self.assertEqual(b"a\r\nb\r\n", target.read_bytes())
   atomic_io.atomic_write_text(target, "ok\n", fsync=False)
   self.assertEqual("ok\n", target.read_text(encoding="utf-8"))
   if os.name != "nt":
    self.assertEqual(0o600, stat.S_IMODE(target.stat().st_mode))
    sym = base / "link.txt"
    sym.symlink_to(target)
    with self.assertRaises(OSError):
     atomic_io.read_regular_file(sym)
   if os.name != "nt":
    home = base / "home"
    stub = home / ".local" / "bin" / "chaosengine-harness"
    stub.parent.mkdir(parents=True)
    stub.write_text("#!/usr/bin/env python3\nfrom chaosengine_harness import main\nmain()\n", encoding="utf-8")
    data = base / "data"
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_HOME": str(home), "CHAOS_ENGINE_USER_DIR": str(data)}, clear=False):
     managed = user_layer._write_shim(data)
     self.assertEqual(stub, user_layer._stale_local_cli_stub(managed))
     self.assertEqual(stub, user_layer._heal_stale_local_cli_stub(managed))
     self.assertIn(str(managed), stub.read_text(encoding="utf-8"))
     self.assertIsNone(user_layer._stale_local_cli_stub(managed))
     shim_txt = managed.read_text(encoding="utf-8")
     self.assertIn("delegation", shim_txt)
     self.assertIn("ENTRY=tool.py", shim_txt)
     self.assertIn("_read_commit", shim_txt)
     (data / "user-receipt.json").write_text(json.dumps({"commit": "../../evil"}), encoding="utf-8")
     bad = subprocess.run([str(managed), "tool", "entry"], capture_output=True, text=True, check=False)
     self.assertNotEqual(0, bad.returncode)
     esc = base / "esc"; esc.mkdir(); (data / "payload").mkdir(parents=True, exist_ok=True); (data / "payload" / "abcdef1").symlink_to(esc)
     (data / "user-receipt.json").write_text(json.dumps({"commit": "abcdef1"}), encoding="utf-8")
     self.assertNotEqual(0, subprocess.run([str(managed), "tool", "entry"], env={**os.environ, "PYTHONOPTIMIZE": "1"}, capture_output=True).returncode)
   denied_repo = DGATE.writer_block("spawn_subagent", {"subagent_type": "implementer", "prompt": "Edit x.py."}, (), ROOT, now=1_000.0) or ""
   self.assertIn("python3 harness/tool.py delegation record", denied_repo)
   self.assertIn("renew", denied_repo)
   self.assertIn("--help", denied_repo)
   denied_bare = DGATE.writer_block("spawn_subagent", {"subagent_type": "implementer", "prompt": "Edit x.py."}, (), base, now=1_000.0) or ""
   self.assertIn("chaosengine-harness tool delegation record", denied_bare)
   self.assertIn("tool.py delegation record", DGATE._parser().format_help() + "".join(p.format_help() for p in DGATE._parser()._subparsers._group_actions[0].choices.values()))
  dc = (HARNESS / "references" / "delivery-cycle.md").read_text(encoding="utf-8")
  for needle in ("H-PR-SCOPE", "merge --no-edit origin/main", "2/2", "ActiveProcessorCount", "--body-file", "retrieve: <store> used", "Multi-wave delegation receipt renewal"):
   self.assertIn(needle, dc)
if __name__ == "__main__":
 unittest.main()
