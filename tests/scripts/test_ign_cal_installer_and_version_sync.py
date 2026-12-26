"""Regression tests for Wave IGN-CAL version parity, update offer text, and piped-TTY tier detection."""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))

from runtime import ce_ui, ce_ui_ignition, update_check, user_layer, version_resolver  # noqa: E402


class TestIgnCalInstallerAndVersionSync(unittest.TestCase):
    def test_version_and_embedded_version_parity(self) -> None:
        ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        bp1 = (ROOT / "installer/bootstrap_parts/01.py").read_text(encoding="utf-8")
        self.assertIn(f'_EMBEDDED_VERSION = "{ver}"', bp1)
        self.assertNotEqual(ver, "2.20261223.22")

    def test_update_offer_uses_space_separated_title_case_and_real_commands(self) -> None:
        msg = update_check.format_update_offer("update available: 2.20261226.1", "2.20261226.0")
        self.assertIn("Chaos Engine update available: 2.20261226.1", msg)
        self.assertIn("chaosengine-harness upgrade", msg)
        self.assertIn("https://docs.automatest.org/install", msg)

    def test_piped_stdin_respects_force_tty_for_tier4_quadrants(self) -> None:
        env = {
            "TERM": "xterm-256color",
            "TMUX": "/tmp/tmux-1000/default,1,0",
            "COLORTERM": "truecolor",
            "CHAOS_ENGINE_FORCE_TTY": "1",
        }
        self.assertEqual(ce_ui.detect_caliber_hidpi_tier(env, tty=False, probe=False), 4)

    def test_release_meta_resolution_and_commit_match_suppresses_nag(self) -> None:
        import json
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "VERSION").write_text("2.20261223.22\n", encoding="utf-8")
            (root / "RELEASE_META.json").write_text(
                json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}),
                encoding="utf-8",
            )
            res = version_resolver.resolve_version(root)
            self.assertEqual(res.version, "2.20261226.1")
            self.assertEqual(res.source, "release-meta")
            self.assertFalse(res.is_fallback)
            status = update_check.session_start_update_check(
                fetcher=lambda: {"tag_name": "2.20261226.9", "target_commitish": "1489285b8361db29dcd61447f1b4a341e2ddbf13"},
                version_file=root / "VERSION",
            )
            self.assertEqual(status, "up-to-date")

    def test_user_shim_installs_chaos_engine_alias(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data = pathlib.Path(td)
            shim = user_layer._write_shim(data)
            alias = data / "bin" / ("chaos-engine.cmd" if os.name == "nt" else "chaos-engine")
            self.assertTrue(shim.is_file())
            self.assertTrue(alias.is_file())

    def test_sixel_raster_guard_distinguishes_stub_from_raster(self) -> None:
        self.assertFalse(ce_ui_ignition.has_sixel_raster(ce_ui_ignition.encode_sixel_stub()))
        self.assertTrue(ce_ui_ignition.has_sixel_raster(ce_ui_ignition.encode_sixel_stub(raster_band="#0!32~")))

    def test_install_sh_notice_wraps_under_52_cols_title_case(self) -> None:
        txt = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("Chaos Engine: install.sh sunsets 2027-01-23.", txt)
        self.assertIn("\\nMigrate to:\\n  https://docs.automatest.org/install", txt)


if __name__ == "__main__":
    unittest.main()
