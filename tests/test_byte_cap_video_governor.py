# SPDX-License-Identifier: MIT
from __future__ import annotations

import importlib.util
import pathlib
import unittest

_MOD_PATH = pathlib.Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "byte_cap_video_governor.py"
_SPEC = importlib.util.spec_from_file_location("byte_cap_video_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gov)


class TestByteCapVideoGovernor(unittest.TestCase):
    def test_spdx_firewall_blocks_agpl_and_compresso(self) -> None:
        r = gov.check_upstream_spdx_firewall("AGPL-3.0", "codeforreal1/compressO")
        self.assertFalse(r["allowed"])
        self.assertIn("blocked_repo:codeforreal1/compressO", r["reasons"])
        self.assertIn("firewalled_license:AGPL-3.0", r["reasons"])

    def test_spdx_firewall_allows_mit_and_blocks_silent_clipboard(self) -> None:
        ok = gov.check_upstream_spdx_firewall("MIT", "KingMrock/video-shrink")
        self.assertTrue(ok["allowed"])
        self.assertFalse(ok["auto_copy_clipboard"])
        hijack = gov.check_upstream_spdx_firewall("MIT", "KingMrock/video-shrink", auto_copy_clipboard=True)
        self.assertFalse(hijack["allowed"])
        self.assertIn("silent_clipboard_hijack_blocked", hijack["reasons"])
        opted = gov.check_upstream_spdx_firewall("MIT", "KingMrock/video-shrink", auto_copy_clipboard=True, clipboard_opt_in=True)
        self.assertTrue(opted["allowed"])
        self.assertTrue(opted["auto_copy_clipboard"])

    def test_spdx_firewall_blocks_static_gpl_encoder(self) -> None:
        r = gov.check_upstream_spdx_firewall("MIT", "KingMrock/video-shrink", redistributes_static_encoder=True)
        self.assertFalse(r["allowed"])
        self.assertIn("static_encoder_redistribution_blocked", r["reasons"])

    def test_solve_byte_cap_plan_even_dims_and_safety_margin(self) -> None:
        plan = gov.solve_byte_cap_plan(
            target_bytes=10_000_000,
            duration_s=30.0,
            src_w=1081,
            src_h=1921,
            src_fps=60.0,
            container="mp4",
            audio_mode="stream_copy_locked",
            audio_kbps=192.0,
            has_text_or_code=True,
            hw_backend="nvenc_cuda",
        )
        self.assertEqual(plan["safe_target_bytes"], 9_650_000)
        self.assertEqual(plan["width"] % 2, 0)
        self.assertEqual(plan["height"] % 2, 0)
        self.assertTrue(plan["audio_stream_copy"])
        self.assertTrue(plan["hw_zero_copy_pipeline"])
        self.assertGreaterEqual(plan["fps"], 30.0)
        self.assertLessEqual(plan["video_bytes_budget"] + plan["audio_bytes"] + plan["mux_overhead_bytes"], plan["safe_target_bytes"])

    def test_solve_byte_cap_plan_flags_chapter_split_on_tight_text(self) -> None:
        plan = gov.solve_byte_cap_plan(
            target_bytes=3_000_000,
            duration_s=90.0,
            src_w=1920,
            src_h=1080,
            src_fps=30.0,
            audio_mode="speech_opus_floor",
            has_text_or_code=True,
            hw_backend="cpu_x264",
        )
        self.assertFalse(plan["hw_zero_copy_pipeline"])
        self.assertTrue(plan["suggest_split_chapters"])

    def test_solve_byte_cap_plan_rejects_impossible_budget(self) -> None:
        with self.assertRaises(ValueError):
            gov.solve_byte_cap_plan(500_000, 60.0, 1920, 1080, 30.0, audio_kbps=192.0)

    def test_evaluate_byte_cap_bench_all_5_gates(self) -> None:
        good = {
            "output_bytes": 9_400_000,
            "vmaf": 91.4,
            "ui_text_ocr_recall": 0.97,
            "audio_lufs_drift_db": 0.0,
            "true_peak_dbtp": -1.6,
            "audio_channels_preserved": True,
            "vfr_max_pts_drift_ms": 8.3,
        }
        res = gov.evaluate_byte_cap_bench(good, 10_000_000)
        self.assertTrue(res["passed"])
        self.assertEqual(res["failed_gates"], [])

    def test_evaluate_byte_cap_bench_catches_each_failure(self) -> None:
        bad = {
            "output_bytes": 10_000_001,
            "vmaf": 80.0,
            "ui_text_ocr_recall": 0.70,
            "audio_lufs_drift_db": 0.25,
            "true_peak_dbtp": -0.5,
            "audio_channels_preserved": False,
            "vfr_max_pts_drift_ms": 33.4,
        }
        res = gov.evaluate_byte_cap_bench(bad, 10_000_000)
        self.assertFalse(res["passed"])
        self.assertEqual(
            set(res["failed_gates"]),
            {"cap_compliance", "vmaf_quality", "ui_text_ocr_recall", "audio_master_lock", "vfr_pts_stability"},
        )
        self.assertEqual(res["overshoot_bytes"], 1)


if __name__ == "__main__":
    unittest.main()
