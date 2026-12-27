"""Regression tests for Wave 1B core (#1349, #1302, #1320, #1354, #1298)."""
from __future__ import annotations
import io, json, os, stat, subprocess, sys, unittest
from pathlib import Path
from unittest import mock
from tests.support import HARNESS, ROOT, _TD, _rt, load_mod
if str(HARNESS) not in sys.path: sys.path.insert(0, str(HARNESS))
from runtime import ce_ui_ignition, delete_guard, skill_bot_compat, skill_forge, skill_lint, token_economy  # noqa: E402
STATUS_MOD = load_mod("ce_headed_status_1349", ROOT / "scripts/agents/headed_session_status.py")
BOOT_MOD = load_mod("ce_boot_1320", ROOT / "installer/bootstrap.py")
SYNC_UI = load_mod("ce_sync_ui_1320", ROOT / "scripts/ci/sync_ce_ui.py")
URL_MOD = load_mod("ce_url_1354", ROOT / "scripts/ci/verify_advertised_install_commands.py")
CIT_MOD = load_mod("ce_cit_1298", ROOT / "scripts/ci/validate_skill_cli_citations.py")
LAUNCHER = ROOT / "scripts/agents/launch_headed_session.sh"
def _d(p: Path) -> Path:
  p.mkdir(parents=True, exist_ok=True); return p
def _w(p: Path, s: str) -> Path:
  p.parent.mkdir(parents=True, exist_ok=True); p.write_text(s, encoding="utf-8"); return p
def _write_fake_tmux(bin_dir: Path, state_dir: Path, *, ready: bool = True, show_brief: bool = True, alive: bool = True, existing: str = "") -> Path:
  p = _w(bin_dir / "tmux", f"""#!/usr/bin/env bash
set -eu
s="{state_dir.as_posix()}"
case "$1" in
  ls) printf '%s\\n' "{existing}" ;;
  new-session) touch "$s/created" ;;
  has-session) exit {"0" if alive else "1"} ;;
  capture-pane)
    printf '%s\\n' "$*" >> "$s/targets"
    {"echo 'always-approve'" if ready else "echo 'loading...'"}
    [ -f "$s/pasted" ] && {"cat \"$s/pasted\"" if show_brief else "echo 'swallowed'"} || true ;;
  load-buffer) shift; while [ $# -gt 1 ]; do shift; done; cp "$1" "$s/buf" ;;
  paste-buffer) cp "$s/buf" "$s/pasted" ;;
  send-keys) touch "$s/sent" ;;
esac
""")
  p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
  return p
class Wave1BCoreTests(unittest.TestCase):
  def test_1349_launcher_delivers_brief_and_handles_timeout_and_missing(self) -> None:
    if os.name == "nt": self.skipTest("POSIX launcher test")
    with _TD() as td:
      t = Path(td); wd = _d(t / "work"); st = _d(t / "st"); bd = _d(t / "bin")
      brief = _w(t / "brief.md", "\r\n  \r\nShip Wave 1B task cleanly\r\nDo not leak secrets.\r\n")
      _write_fake_tmux(bd, st, ready=True, show_brief=True)
      env = {**os.environ, "PATH": f"{bd}:{os.environ.get('PATH', '')}"}
      r = subprocess.run(["bash", str(LAUNCHER), "--no-terminal", "--desktop-lock", str(t / "desk.lock"), "--load1", "0.1", "--cores", "8", "--poll", "0", "--verify-wait", "0", "--timeout", "5", "demo.v1", str(wd), str(brief)], capture_output=True, text=True, env=env, check=False)
      self.assertEqual(0, r.returncode, r.stderr); self.assertIn("BRIEF_DELIVERED: gs-demo.v1", r.stdout); self.assertTrue((st / "sent").is_file()); self.assertIn("=gs-demo.v1", _rt(st / "targets"))
      r_nan = subprocess.run(["bash", str(LAUNCHER), "--no-terminal", "--load1", "NaN", "--cores", "8", "x", str(wd), str(brief)], capture_output=True, text=True, env=env, check=False)
      self.assertEqual(2, r_nan.returncode)
      r_dot = subprocess.run(["bash", str(LAUNCHER), "--no-terminal", "--load1", "0.1", "--cores", "8", "..", str(wd), str(brief)], capture_output=True, text=True, env=env, check=False)
      self.assertEqual(2, r_dot.returncode)
      _write_fake_tmux(bd, _d(t / "st_dead"), alive=False)
      r_dead = subprocess.run(["bash", str(LAUNCHER), "--no-terminal", "--load1", "0.1", "--cores", "8", "--timeout", "60", "dead", str(wd), str(brief)], capture_output=True, text=True, env=env, check=False)
      self.assertEqual(1, r_dead.returncode); self.assertIn("SESSION_EXITED", r_dead.stderr)
      _write_fake_tmux(bd, _d(t / "st2"), ready=False)
      r2 = subprocess.run(["bash", str(LAUNCHER), "--no-terminal", "--load1", "0.1", "--cores", "8", "--poll", "0", "--timeout", "0", "slow", str(wd), str(brief)], capture_output=True, text=True, env=env, check=False)
      self.assertEqual(1, r2.returncode); self.assertIn("LAUNCH_TIMEOUT: gs-slow", r2.stderr)
      _write_fake_tmux(bd, _d(t / "st3"), ready=True, show_brief=False)
      r3 = subprocess.run(["bash", str(LAUNCHER), "--no-terminal", "--load1", "0.1", "--cores", "8", "--poll", "0", "--verify-wait", "0", "--timeout", "5", "lost", str(wd), str(brief)], capture_output=True, text=True, env=env, check=False)
      self.assertEqual(2, r3.returncode); self.assertIn("BRIEF_NOT_SEEN: gs-lost", r3.stderr)
  def test_1349_launcher_load_and_session_cap_preflight(self) -> None:
    if os.name == "nt": self.skipTest("POSIX launcher test")
    with _TD() as td:
      t = Path(td); wd = _d(t / "work"); st = _d(t / "st"); bd = _d(t / "bin")
      brief = _w(t / "b.md", "Hello\n"); _write_fake_tmux(bd, st, existing="gs-a\ngs-b\ngs-c")
      env = {**os.environ, "PATH": f"{bd}:{os.environ.get('PATH', '')}"}
      r1 = subprocess.run(["bash", str(LAUNCHER), "--no-terminal", "--load1", "12.0", "--cores", "4", "x", str(wd), str(brief)], capture_output=True, text=True, env=env, check=False)
      self.assertEqual(3, r1.returncode); self.assertIn("LOAD_HIGH", r1.stderr)
      env_cap = {**env, "CE_MAX_HEADED_SESSIONS": "3"}
      r2 = subprocess.run(["bash", str(LAUNCHER), "--no-terminal", "--load1", "0.5", "--cores", "8", "x", str(wd), str(brief)], capture_output=True, text=True, env=env_cap, check=False)
      self.assertEqual(4, r2.returncode); self.assertIn("CAP_REACHED", r2.stderr)
  def test_1349_delete_guard_literal_hint_and_dynamic_refusal(self) -> None:
    with _TD() as td:
      proj = Path(td); victim = _w(proj / "tmp.txt", "ok")
      self.assertEqual("", delete_guard.block_reason(f"rm -f -- {victim.as_posix()}", cwd=proj, project=proj))
      for cmd in ("rm -rf $TARGET", "rm -rf $(echo /tmp/x)", "rm -rf `echo /tmp/x`", "printf '/tmp/x\\n' | xargs rm -rf"):
        reason = delete_guard.block_reason(cmd, cwd=proj, project=proj)
        self.assertIn("Expand paths to literal absolute paths and retry.", reason, cmd)
  def test_1349_headed_status_and_playbook_docs(self) -> None:
    with _TD() as td:
      t = Path(td); rdir = _d(t / "reports"); sf = t / "state.json"
      _w(rdir / "alpha.md", "# Session Report: alpha\n- State: BLOCKED: linkedin 2fa prompt\n")
      panes = {"gs-alpha": "working", "gs-beta": "idle"}
      STATUS_MOD.inspect_sessions(sessions=["gs-alpha", "gs-beta"], pane_reader=panes.get, reports_dir=rdir, state_file=sf, now=1000.0, load_info={"load1": 1.0, "cores": 8, "high_load": False})
      rep = STATUS_MOD.inspect_sessions(sessions=["gs-alpha", "gs-beta"], pane_reader=panes.get, reports_dir=rdir, state_file=sf, stale_minutes=10.0, now=1700.0, load_info={"load1": 1.0, "cores": 8, "high_load": False})
      by_s = {r["session"]: r for r in rep["sessions"]}
      self.assertTrue(by_s["gs-alpha"]["possibly_stuck"]); self.assertIn("linkedin 2fa prompt", by_s["gs-alpha"]["blocked"])
      self.assertTrue(by_s["gs-beta"]["possibly_stuck"]); self.assertGreaterEqual(by_s["gs-beta"]["unchanged_minutes"], 11.0)
      hi = STATUS_MOD.inspect_sessions(sessions=["gs-beta"], pane_reader=panes.get, reports_dir=rdir, state_file=sf, stale_minutes=10.0, now=1800.0, load_info={"load1": 16.0, "cores": 8, "high_load": True})
      self.assertFalse(hi["sessions"][0]["possibly_stuck"])
      _w(sf, json.dumps({"gs-alpha": {"hash": "abc", "since": "not-a-float"}}))
      bad_rep = STATUS_MOD.inspect_sessions(sessions=["gs-../escape", "gs-alpha"], pane_reader=lambda _s: "", reports_dir=rdir, state_file=sf, now=2000.0, load_info={"load1": 1.0, "cores": 8, "high_load": False})
      self.assertFalse(bad_rep["sessions"][0]["report_exists"])
    doc = _rt(HARNESS / "references/headed-session-orchestration.md")
    for needle in ("DevToolsActivePort", "BLOCKED:", "CE_MAX_HEADED_SESSIONS", "CE_DESKTOP_LOCK", "reports/<name>.md"):
      self.assertIn(needle, doc)
    self.assertIn("Literal-path recipe", _rt(HARNESS / "references/workflows/07-delete-guard.md"))
  def test_1302_store_drift_export_bot_cli_and_deprecated_pointer(self) -> None:
    bot_cli = load_mod("ce_check_bot_1302", ROOT / "scripts/ci/check_bot_compat.py")
    with _TD() as td:
      t = Path(td); store = _d(t / "flat-store"); sd = _d(store / "renamed-dir")
      _w(sd / "SKILL.md", '---\nname: job-search\ndescription: "Use when tracking job search applications cleanly. Do NOT use for resumes."\n---\n# Job\nSafe.\n')
      _w(sd / "qa.yaml", "v: 1\n"); _w(sd / "references/QA.yaml", "v: 2\n"); _w(sd / "SKILL.md.abc.tmp", "x"); _w(sd / ".x.stage.1/qa.yaml", "staged\n")
      dr = skill_bot_compat.check_store_drift(sd)
      self.assertFalse(dr["ok"]); self.assertEqual(1, len(dr["duplicates"])); self.assertEqual("diverged", dr["duplicates"][0]["status"]); self.assertIn("SKILL.md.abc.tmp", dr["tmp_files"]); self.assertIn(".x.stage.1", dr["tmp_files"])
      self.assertTrue(skill_bot_compat._link_escapes_skill(sd.resolve(), sd / "SKILL.md", "FILE:///etc/passwd"))
      self.assertEqual([sd.resolve()], bot_cli.discover_skill_dirs(store))
      (sd / "qa.yaml").unlink(); (sd / "SKILL.md.abc.tmp").unlink(); (sd / ".x.stage.1/qa.yaml").unlink(); (sd / ".x.stage.1").rmdir()
      bad_buf = io.StringIO()
      with mock.patch("sys.stdout", bad_buf):
        self.assertNotEqual(0, skill_forge.main(["export-bot", "../bad", "--dest", str(t / "x")]))
      dst = t / "exported"; buf = io.StringIO()
      with mock.patch("sys.stdout", buf):
        rc = skill_forge.main(["export-bot", str(sd), "--dest", str(dst), "--commit", "abc123"])
      self.assertEqual(0, rc, buf.getvalue())
      out = json.loads(buf.getvalue()); self.assertEqual("job-search-pipeline", out["provenance"]["slug"])
      self.assertTrue((dst / "references/PROVENANCE.json").is_file())
      lbuf = io.StringIO()
      with mock.patch("sys.stdout", lbuf):
        lrc = skill_lint.main([str(dst), "--bot-compat"])
      self.assertEqual(0, lrc, lbuf.getvalue())
    self.assertIn("deprecated: true", _rt(ROOT / "addons/artcraft-suite/skills/video-restore-relight/SKILL.md"))
    self.assertIn("bot-runtime-contract.md", _rt(HARNESS / "runtime/grok_bot_skill/SKILL.md"))
  def test_1320_cockpit_presenter_version_transition_and_hidpi_sync(self) -> None:
    self.assertEqual(0, ce_ui_ignition.map_operation_to_cockpit_stage("Check project"))
    self.assertEqual(1, ce_ui_ignition.map_operation_to_cockpit_stage("Download source"))
    self.assertEqual(2, ce_ui_ignition.map_operation_to_cockpit_stage("Install core"))
    self.assertEqual(3, ce_ui_ignition.map_operation_to_cockpit_stage("Verify install"))
    self.assertEqual("Already up to date (2.20261226.1)", ce_ui_ignition.format_version_transition("2.20261226.1", "2.20261226.1"))
    self.assertEqual("Upgrade 2.20261223.22 -> 2.20261226.1", ce_ui_ignition.format_version_transition("2.20261223.22", "2.20261226.1"))
    self.assertEqual("Downgrade 2.20261226.1 -> 2.20261223.22", ce_ui_ignition.format_version_transition("2.20261226.1", "2.20261223.22"))
    self.assertEqual("Downgrade v2.1.0 -> 2.0.0", ce_ui_ignition.format_version_transition("v2.1.0", "2.0.0"))
    self.assertEqual("Upgrade v2.0.0 -> 2.1.0", ce_ui_ignition.format_version_transition("v2.0.0", "2.1.0"))
    self.assertEqual("Already up to date (2.1.0)", ce_ui_ignition.format_version_transition("v2.1.0", "2.1.0"))
    self.assertEqual("Downgrade V2.1.0 -> V2.0.0", ce_ui_ignition.format_version_transition("V2.1.0", "V2.0.0"))
    sanitized = ce_ui_ignition.clamp_notice_lines("ok \x1b[31mred\x1b[0m \x1b]0;ttl\x07\x1b]52;c;ab\x1b\\\x07\x9b31mclean\x9b0m\x1bPdrop\x1b\\\x1b_apc\x1b\\\x9d0;t\x9c\x90dcs\x9c\x1b(B\x1bc\x1b]0;unclosed", cols=80)
    self.assertEqual(["ok red clean"], sanitized)
    self.assertEqual(["lean"], ce_ui_ignition.clamp_notice_lines("\x9bclean", cols=80))
    self.assertTrue(all(len(ln) <= 19 for ln in ce_ui_ignition.clamp_notice_lines("one two three four five six", cols=20)))
    wrapped = ce_ui_ignition.clamp_notice_lines("Chaos Engine install notice https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install now", cols=52)
    self.assertTrue(any(ln.startswith("https://") for ln in wrapped))
    self.assertTrue(all(len(ln) <= 51 or ln.startswith("https://") for ln in wrapped))
    cjk=ce_ui_ignition.clamp_notice_lines("日本語テスト 日本語テスト 🚀🚀🚀🚀",cols=20)
    self.assertGreater(len(cjk),1);self.assertTrue(all(ce_ui_ignition._cell_width(ln)<=19 for ln in cjk))
    self.assertEqual(2,ce_ui_ignition._cell_width("⚠️"));self.assertEqual(4,ce_ui_ignition._cell_width("⚠️❤️"))
    summary = ce_ui_ignition.render_cockpit_summary(2, current_stage=1, transition="Upgrade 1 -> 2", cols=54, unicode=False)
    self.assertTrue(any("Stage 2/4" in ln for ln in summary))
    rep = BOOT_MOD.InstallReporter(stream=io.StringIO(), environ={"TERM": "xterm-256color"})
    rep.note_version_transition("2.20261223.22", "2.20261226.1")
    self.assertEqual("Upgrade 2.20261223.22 -> 2.20261226.1", rep.version_transition)
    rep.note_version_transition("2.20261226.1", "2.20261223.22")
    self.assertEqual("Downgrade 2.20261226.1 -> 2.20261223.22", rep.version_transition)
    rep.note_version_transition("v2.1.0", "2.1.0")
    self.assertEqual("Already up to date (2.1.0)", rep.version_transition)
    rep.note_version_transition("vv2.1.0", "2.0.0")
    self.assertEqual("Upgrade vv2.1.0 -> 2.0.0", rep.version_transition)
    self.assertEqual((4, "Verify"), rep._cockpit_stage("Verify backup"))
    self.assertEqual("13.0 MiB", rep._byte_size(13660008, compact=True))
    self.assertTrue(SYNC_UI.HIDPI_SOURCE.is_file()); self.assertTrue(SYNC_UI.matches())
  def test_1354_1298_readme_urls_citations_and_user_payload_doctor(self) -> None:
    targets = [ROOT / "README.md", ROOT / "llms.txt", *sorted((ROOT / "docs").rglob("*.md"))]
    rep = URL_MOD.scan_files_for_unverified_urls(targets)
    self.assertTrue(rep["ok"], rep["findings"])
    _, subs = CIT_MOD.load_cli_registries(ROOT)
    self.assertIn("prune-missing", subs["stores"]); self.assertIn("record", subs["delegation"]); self.assertIn("export-bot", subs["skill"])
    self.assertNotIn("entries", subs["brain"]); self.assertIn("retrieve", subs["brain"]); self.assertIn("catalog", subs["brain"])
    with _TD() as td:
      cit_root = Path(td)
      _w(cit_root / "harness" / "tool.py", "")
      _w(cit_root / "harness" / "skills" / "demo" / "SKILL.md", "````markdown\n```\n`tool.py bogus-nested`\n```\n~~~\n`tool.py bogus-tilde`\n~~~\n````\n`tool.py real-bad`\n")
      with mock.patch.object(CIT_MOD, "load_cli_registries", return_value=({"ok"}, {})):
        res = CIT_MOD.citation_findings(cit_root)
      self.assertEqual(1, len(res), res); self.assertIn("real-bad", res[0])
      _w(cit_root / "harness" / "skills" / "demo" / "SKILL.md", "```inline``` `tool.py after-inline`\n")
      with mock.patch.object(CIT_MOD, "load_cli_registries", return_value=({"ok"}, {})):
        res2 = CIT_MOD.citation_findings(cit_root)
      self.assertEqual(1, len(res2), res2); self.assertIn("after-inline", res2[0])
      _w(cit_root / "harness" / "skills" / "demo" / "SKILL.md", "    ```\n`tool.py indented-after`\n")
      with mock.patch.object(CIT_MOD, "load_cli_registries", return_value=({"ok"}, {})):
        res3 = CIT_MOD.citation_findings(cit_root)
      self.assertEqual(1, len(res3), res3); self.assertIn("indented-after", res3[0])
    with _TD() as td:
      pay = Path(td)
      for rel in token_economy.CORE_CARDS.values(): _w(pay / rel, _rt(HARNESS / rel))
      for rel in token_economy.ETHICS_TEXT_SHA256: _w(pay / rel, _rt(HARNESS / rel))
      for s in ("tool.py", "hooks/guard.py", "runtime/delete_guard.py"): _w(pay / s, "# ok\n")
      _w(pay / "references/harness-map.md", "# Harness map (dispositioned)\n\nBy harness_map.py (5 tracked harness files).\n")
      fake_hm = type("HM", (), {"MAP": "references/harness-map.md", "mapped_files": staticmethod(lambda _r: [("T", f"f{i}") for i in range(4)]), "_listed_source": staticmethod(lambda b, _r: b / "identity.md")})
      with mock.patch.object(token_economy, "HERE", pay), mock.patch.object(token_economy, "_load", return_value=fake_hm):
        self.assertEqual("pass", token_economy.doctor_check(pay)[0])
      (pay / "hooks/guard.py").unlink()
      with mock.patch.object(token_economy, "HERE", pay), mock.patch.object(token_economy, "_load", return_value=fake_hm):
        self.assertEqual("fail", token_economy.doctor_check(pay)[0])
if __name__ == "__main__":
  unittest.main()
