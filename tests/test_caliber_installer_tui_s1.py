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


if __name__ == "__main__":
 unittest.main()
