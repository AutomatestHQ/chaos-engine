"""Unit and CLI tests for commercial-safe ArtCraft video restoration, OkLCh grading & 3-point relighting (#762)."""
from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import harness_index  # noqa: E402

AD = ROOT / "addons" / "artcraft-suite"
SCRIPT = AD / "scripts" / "video_restore_relight.py"

def _run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], text=True, capture_output=True, check=check)

class VideoRestoreRelightTests(unittest.TestCase):
    def test_spdx_firewall_allows_commercial_safe_and_denies_nc_gpl(self) -> None:
        allow_res = _run("audit-licenses", "--tools", "lightcraft", "filmcraft", "effectcraft", "photocraft", "marigold", "mediapipe", "ic-light", "ben2", "vitmatte", "pymatting", "oidn", "real-esrgan", "libplacebo", "nara-wpe", "mossformer2", "clearervoice", "deepfilternet3")
        data = json.loads(allow_res.stdout)
        self.assertEqual("ALLOW", data["status"])
        self.assertEqual([], data["denied"])
        self.assertEqual([], data["unknown"])

        for bad in ("CodeFormer", "GFPGAN", "BRIA RMBG-1.4", "lbm_relighting", "RelightVid", "NVIDIA UniRelight", "RobustVideoMatting", "IC-Light FLUX.1-dev", "Ultralytics YOLO"):
            with self.subTest(bad=bad):
                deny_res = _run("audit-licenses", "--tools", "lightcraft", bad, check=False)
                self.assertEqual(2, deny_res.returncode)
                self.assertEqual("DENY", json.loads(deny_res.stdout)["status"])

    def test_generate_hald_emit_rig_plan_pipeline_and_qc_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tp = Path(td)
            hald_out = tp / "studio_hald.png"
            hald_meta = json.loads(_run("generate-hald", "--level", "4", "--out", str(hald_out)).stdout)
            raw = hald_out.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            w, h = struct.unpack(">II", raw[16:24])
            self.assertEqual((64, 64), (w, h))
            self.assertEqual(64, hald_meta["width"])
            self.assertEqual(64, hald_meta["height"])
            self.assertEqual(-35, hald_meta["oklch_preset"]["highlights"])

            rig_out = tp / "studio_3pt.ectemplate"
            rig = json.loads(_run("emit-effectcraft-rig", "--out", str(rig_out)).stdout)
            self.assertEqual("effectcraft.ectemplate/v1", rig["schema"])
            self.assertEqual(3, len(rig["lights"]))
            self.assertTrue(rig_out.is_file())

        plan = json.loads(_run("plan-pipeline", "--vram-gb", "6", "--stack", "both").stdout)
        self.assertEqual(12, len(plan["stages"]))
        self.assertEqual(10, len(plan["voice_isolation_stages"]))
        self.assertEqual(["native", "artcraft"], plan["backends"])
        self.assertEqual(0.0, plan["outer_rim_glow"])
        self.assertEqual("50% 100%", plan["bottom_anchor_origin"])
        self.assertGreaterEqual(plan["ssim_parity_floor"], 0.97)
        self.assertTrue(plan["under_5gb_cap"])
        raw_ok = json.loads(_run("check-raw-lock", "--source", "inputs/raw_cam_a.mp4").stdout)
        self.assertTrue(raw_ok["ok"])
        raw_bad = _run("check-raw-lock", "--source", "output/draft_v1.mp4", check=False)
        self.assertEqual(2, raw_bad.returncode)
        raw_win = _run("check-raw-lock", "--source", "output\\draft_v1.mp4", check=False)
        self.assertEqual(2, raw_win.returncode)
        raw_empty = _run("check-raw-lock", "--source", "", check=False)
        self.assertEqual(2, raw_empty.returncode)
        self.assertTrue(plan["fits_budget"])
        self.assertLess(plan["peak_vram_gb"], 5.0)

        too_small = _run("plan-pipeline", "--vram-gb", "4.0", check=False)
        self.assertEqual(2, too_small.returncode)
        self.assertFalse(json.loads(too_small.stdout)["fits_budget"])

        ok_qc = json.loads(_run("qc-metrics", "--facial-key-ire", "64", "--blacks-ire", "4", "--skin-angle-deg", "123", "--lufs", "-14.0", "--true-peak-dbtp", "-1.6", "--vram-peak-gb", "4.4").stdout)
        self.assertTrue(ok_qc["ok"])
        bad_qc = _run("qc-metrics", "--facial-key-ire", "80", "--blacks-ire", "4", "--skin-angle-deg", "123", "--lufs", "-14.0", "--true-peak-dbtp", "-1.0", "--vram-peak-gb", "5.5", check=False)
        self.assertEqual(1, bad_qc.returncode)

    def test_skill_links_reachability_and_zero_upstream_duplication(self) -> None:
        sk = AD / "skills" / "video-restore-relight" / "SKILL.md"
        ref = AD / "references" / "video-restore-relight-pipeline.md"
        self.assertTrue(sk.is_file() and ref.is_file())
        self.assertLess(sk.stat().st_size, 2000)
        for upstream in ("lightcraft", "filmcraft", "effectcraft", "photocraft"):
            self.assertFalse((AD / "skills" / upstream).exists())
        self.assertEqual([], harness_index.verify_skill_entrypoints_and_links(ROOT))

if __name__ == "__main__":
    unittest.main()
