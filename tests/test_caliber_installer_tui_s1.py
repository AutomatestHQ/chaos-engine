# SPDX-License-Identifier: MIT
"""100% branch-coverage unit tests for Slice 1 (CAL-INS-CE-S1): Caliber v2.1 Reactive Installer TUI."""
from __future__ import annotations

import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "harness") not in sys.path:
 sys.path.insert(0, str(ROOT / "harness"))
if str(ROOT / "installer") not in sys.path:
 sys.path.insert(0, str(ROOT / "installer"))

from hooks._part_loader import load_module
import caliber_ascii_banner as banner
from runtime import ce_ui

_SGR_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class CaliberInstallerTuiS1Tests(unittest.TestCase):
 def test_truecolor_full_wordmark_and_zero_krypton_sapphire(self) -> None:
  cfg_dark = banner.BannerConfig(
   brand="Chaos Engine", columns=120, mode="block", theme="dark",
   stdout_is_tty=True, colorterm="truecolor", animate=True, animation_duration_s=0.6,
  )
  rendered = banner.render_banner(cfg_dark)
  self.assertTrue(rendered.startswith(banner.DEC_SYNC_START))
  self.assertTrue(rendered.endswith(banner.DEC_SYNC_END))
  self.assertIn("\x1b[38;2;196;22;42m", rendered)
  self.assertNotIn("0;85;150", rendered)
  plain_lines = _SGR_RE.sub("", rendered).splitlines()
  self.assertGreaterEqual(max(len(line) for line in plain_lines), 50)
  self.assertTrue(all(len(line) <= 119 for line in plain_lines))

  cfg_light = banner.BannerConfig(
   brand="Chaos Engine", columns=80, mode="block", theme="light",
   stdout_is_tty=True, colorterm="truecolor",
  )
  out80 = banner.render_banner(cfg_light)
  self.assertIn("Chaos Engine | Caliber v2.1 | tier=2", _SGR_RE.sub("", out80))
  self.assertTrue(all(len(line) <= 79 for line in _SGR_RE.sub("", out80).splitlines()))

  cfg_pipe = banner.BannerConfig(
   brand="Chaos Engine", columns=80, stdout_is_tty=False, has_dev_tty=False, colorterm="truecolor",
  )
  out_pipe = banner.render_banner(cfg_pipe)
  self.assertNotIn("\x1b[", out_pipe)
  self.assertIn("[Chaos Engine]", out_pipe)

 def test_progress_bar_elide_middle_path_and_osc94_states(self) -> None:
  bar_uni = ce_ui.render_caliber_progress_bar(5, 10, width=10, unicode=True, color=True, truecolor=True, dark_bg=True)
  self.assertIn("50%", bar_uni)
  self.assertIn("█" * 5, bar_uni)
  bar_asc = ce_ui.render_caliber_progress_bar(10, 10, width=10, unicode=False, color=False)
  self.assertEqual(bar_asc, "[##########] 100%")

  long_p = "/Users/alexandria/workspace/enterprise-monorepo/.chaos-engine-state/install-trace.json"
  elided = ce_ui.elide_middle_path(long_p, 42, unicode=True)
  self.assertLessEqual(len(elided), 42)
  self.assertTrue(elided.endswith("install-trace.json"))

  self.assertEqual(ce_ui.caliber_osc94_progress(None, enabled=True), "\x1b]9;4;0\x07")
  self.assertEqual(ce_ui.caliber_osc94_progress(45, enabled=True), "\x1b]9;4;1;45\x07")
  self.assertEqual(ce_ui.caliber_osc94_progress(45, enabled=True, state="error"), "\x1b]9;4;2;45\x07")
  self.assertEqual(ce_ui.caliber_osc94_progress(0, enabled=True, state="indeterminate"), "\x1b]9;4;3\x07")
  self.assertEqual(ce_ui.caliber_osc94_progress(50, enabled=False), "")

 def test_bootstrap_report_all_10_hosts_zero_emdash_and_54col_mobile(self) -> None:
  bmod = load_module("ce_boot_s1_verify", ROOT / "installer" / "bootstrap.py")
  all_ten = {
   "claude": True, "codex": True, "grok": True, "gemini": True,
   "copilot": True, "antigravity": True, "cursor": True, "opencode": True,
   "grok-bot": True, "openbot": True,
  }
  with tempfile.TemporaryDirectory() as td:
   proj = Path(td) / "demo-workspace-with-a-very-long-directory-name"
   proj.mkdir(parents=True)
   rep_user = bmod.format_install_report(
    project=proj, doctor_status="ok", healthy=10, total=10,
    commit="4a3a58175ddbc9cbba6bed68ed62d99044f9ed04",
    clients=all_ten, repository="AutomatestHQ/chaos-engine",
    source_label="AutomatestHQ/chaos-engine@main", elapsed="3.1s",
    color=True, intensity=True, unicode=True, width=80, scope="user",
   )
   plain_80 = _SGR_RE.sub("", rep_user)
   self.assertNotIn("\u2014", plain_80)
   for host_id in all_ten:
    self.assertIn(f"{host_id} (active)", plain_80, f"Missing host in Hosts summary: {host_id}")

   rep_54 = bmod.format_install_report(
    project=proj, doctor_status="ok", healthy=10, total=10,
    commit="4a3a58175ddbc9cbba6bed68ed62d99044f9ed04",
    clients=all_ten, repository="AutomatestHQ/chaos-engine",
    source_label="AutomatestHQ/chaos-engine@main", elapsed="3.1s",
    color=False, intensity=False, unicode=True, width=54, scope="project",
   )
   self.assertNotIn("aos-engine-state", rep_54)
   self.assertIn("install-trace.json", rep_54)

   rep_rec = bmod.format_install_report(
    project=proj, doctor_status="recovery-required", healthy=8, total=10,
    commit="4a3a58175ddbc9cbba6bed68ed62d99044f9ed04",
    clients={"claude": True}, repository="AutomatestHQ/chaos-engine",
    source_label="AutomatestHQ/chaos-engine@main", elapsed="1.9s",
    unicode=True, width=80, blockers=[{"name": "hooks", "reason": "broken", "fixNext": "heal"}],
   )
   self.assertNotIn("\u2014", rep_rec)
   self.assertIn("1 blocking check(s) failed", rep_rec)



 def _load_bootstrap_mod(self):
  import importlib.util as _ilu
  root = Path(__file__).resolve().parents[1]
  spec = _ilu.spec_from_file_location("ce_bootstrap_mob_ins", root / "installer" / "bootstrap.py")
  assert spec and spec.loader
  mod = _ilu.module_from_spec(spec)
  spec.loader.exec_module(mod)
  return mod

 def test_mobile_69col_tmux_log_mode_clamps_every_line_and_shows_live_wait_status(self) -> None:
  import io as _io
  mod = self._load_bootstrap_mod()
  buf = _io.StringIO()
  env = {
   "TERM": "tmux-256color",
   "TMUX": "/tmp/tmux-1000/default,123,0",
   "COLORTERM": "truecolor",
   "COLUMNS": "69",
  }
  steps = (
   "Check project",
   "Resolve source",
   "Download source",
   "Plan changes",
   "Back up",
   "Install core",
   "Install tools",
   "Activate clients",
   "Verify installation",
   "Optimize",
   "Clean up",
  )
  rep = mod.InstallReporter(stream=buf, environ=env)
  rep._width = lambda: 69
  rep._tty = True
  rep.cursor = False
  rep.scope = "user"
  rep.user_scope = True
  rep.announce(Path("/tmp/work"), "AutomatestHQ/chaos-engine", "main")
  for i, op in enumerate(steps):
   rem = steps[i + 1 :]
   rep.start(op, remaining=rem)
   if op == "Check project":
    rep.note_substep(op, "scope=user")
   elif op == "Plan changes":
    rep.note_substep(op, "+7 new, 26 mod, -1 del")
   elif op == "Install core":
    rep.note_substep(op, "probing hooks: antigravity ok (6/6, 3682ms)")
    rep.step_details[op] = "6/6 hooks ok (3682ms)"
   rep.complete(op, remaining=rem)
   if op == "Resolve source":
    rep.note_commit("bd400ddd8552f2f292d144d6a94429365a999f5f")
  raw_out = buf.getvalue()
  self.assertIn("WAIT", mod.strip_ansi_and_controls(raw_out))
  final_lines: list[str] = []
  for raw_ln in raw_out.split("\n"):
   if "\r\x1b[2K" in raw_ln:
    raw_ln = raw_ln.split("\r\x1b[2K")[-1]
   vis = mod.strip_ansi_and_controls(raw_ln).rstrip("\r")
   if vis:
    final_lines.append(vis)
  joined = "\n".join(final_lines)
  self.assertIn("AutomatestHQ/chaos-engine@main", joined)
  self.assertNotIn("@de", joined)
  self.assertIn("[ 1/11] DONE  Check project  scope=user", joined)
  self.assertIn("[ 4/11] DONE  Plan changes  +7 new, 26 mod, -1 del", joined)
  self.assertIn("[ 6/11] DONE  Install core  6/6 hooks ok (3682ms)", joined)
  self.assertNotIn("probing hooks: antigravity", joined)
  self.assertIn("[10/11] DONE  Optimize", joined)
  self.assertIn("[11/11] DONE  Clean up", joined)
  idx_r2 = next(i for i, l in enumerate(final_lines) if "[ 2/11] DONE  Resolve source" in l)
  idx_cm = next(i for i, l in enumerate(final_lines) if "Commit" in l and "bd400ddd" in l)
  self.assertGreater(idx_cm, idx_r2)
  for ln in final_lines:
   if "bd400ddd8552f2f292d144d6a94429365a999f5f" in ln:
    continue
   self.assertLessEqual(len(ln), 68, f"Line breached width-1 (68) at 69 cols: {ln!r} ({len(ln)})")

 def test_summary_next_wraps_at_all_widths_and_uses_global_copy_for_user_scope(self) -> None:
  mod = self._load_bootstrap_mod()
  for cols in (54, 69, 80, 120):
   lines = mod._summary_next_lines(
    Path("/tmp/work"),
    {},
    color=False,
    intensity=False,
    scope="user",
   )
   self.assertTrue(any("in any project folder" in ln for ln in lines))
   for ln in lines:
    wrapped = mod._wrap_report_line(ln, cols - 1, unicode=True, hyperlinks=False)
    for wln in wrapped:
     vis = mod.strip_ansi_and_controls(wln)
     self.assertLessEqual(len(vis), cols - 1, f"cols={cols}: {vis!r} ({len(vis)})")


if __name__ == "__main__":
 unittest.main()
