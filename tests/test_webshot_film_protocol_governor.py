import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "webshot_film_protocol_governor.py"
_SPEC = importlib.util.spec_from_file_location("webshot_film_protocol_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class TestWebShotFilmProtocolGovernor(unittest.TestCase):
    def test_frame_snapping_eliminates_1ms_rounding_gap(self):
        c1 = gov.ClipFragment("a", 0.0, 2.999, 30)
        c2 = gov.ClipFragment("b", 3.001, 6.0, 30)
        self.assertEqual(gov.detect_timeline_gaps([c1, c2], 30), [])

    def test_frame_snapping_reports_real_gap(self):
        c1 = gov.ClipFragment("a", 0.0, 2.0, 30)
        c2 = gov.ClipFragment("b", 2.1, 4.0, 30)
        gaps = gov.detect_timeline_gaps([c1, c2], 30)
        self.assertEqual(gaps, [("a", "b", 3)])
        # Overlapping clips must not report false gaps
        ov = [gov.ClipFragment("bg", 0.0, 10.0, 30), gov.ClipFragment("fg1", 1.0, 2.0, 30), gov.ClipFragment("fg2", 5.0, 6.0, 30)]
        self.assertEqual(gov.detect_timeline_gaps(ov, 30), [])
        with self.assertRaises(ValueError):
            gov.snap_frame_index(1e308, 30)

    def test_spdx_firewall_blocks_all_restricted_tokens_and_evasion(self):
        res = gov.check_spdx_and_supply_chain([
            "@blocknote/core",
            "elkjs@0.12.2",
            "library/voices/demo.wav",
            "SenseVoiceSmall",
            "npx-unpinned-openfilm",
            "open\u200bfilm-trademark",
            "MIT OR LicenseRef-Proprietary",
            "bad\x07ctrl",
            "caliber-duo-v1",
        ])
        self.assertEqual(len(res["blocked"]), 8)
        self.assertEqual(res["allowed"], ["caliber-duo-v1"])

    def test_cloud_vm_cpu_governor_caps_workers_and_webgl(self):
        plan = gov.govern_worker_pool("cloud_vm_cpu", 4800, 0, 4)
        self.assertEqual(plan["workers"], 2)
        self.assertEqual(plan["effective_webgl_contexts"], 0)
        self.assertTrue(plan["webgl_throttled"])
        self.assertTrue(plan["earlyoom_safe"])

    def test_rog_shared_gpu_governor_enforces_webgl_and_earlyoom(self):
        plan = gov.govern_worker_pool("rog_shared_gpu", 16384, 4096, 18)
        self.assertEqual(plan["workers"], 3)
        self.assertEqual(plan["effective_webgl_contexts"], 8)
        self.assertTrue(plan["webgl_throttled"])
        low = gov.govern_worker_pool("rog_shared_gpu", 1800, 4096, 4)
        self.assertEqual(low["workers"], 0)
        self.assertFalse(low["earlyoom_safe"])

    def test_strict_bool_and_nonfinite_rejected(self):
        with self.assertRaises(ValueError):
            gov.snap_frame_index(float("nan"), 30)
        with self.assertRaises(ValueError):
            gov.snap_frame_index(1.0, True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            gov.govern_worker_pool("cloud_vm_cpu", True, 0, 0)  # type: ignore[arg-type]

    def test_chaos_css_token_ban(self):
        bad = "color: #" + bytes((0x00, 0x55, 0x96)).hex() + ";"
        self.assertFalse(gov.validate_chaos_css_tokens(bad))
        self.assertFalse(gov.validate_chaos_css_tokens("color: #\u200b" + bytes((0x00, 0x55, 0x96)).hex() + ";"))
        self.assertFalse(gov.validate_chaos_css_tokens("color: #\x07" + bytes((0x00, 0x55, 0x96)).hex() + ";"))
        self.assertTrue(gov.validate_chaos_css_tokens("color: #C4162A;"))


if __name__ == "__main__":
    unittest.main()
