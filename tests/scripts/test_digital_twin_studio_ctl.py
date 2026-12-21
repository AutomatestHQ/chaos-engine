"""Unit and CLI tests for commercial-safe <5 GB VRAM digital twin lip-sync, 6x6 optics & studio director (#778)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import harness_index  # noqa: E402

AD = ROOT / "addons" / "artcraft-suite"
SCRIPT = AD / "scripts" / "digital_twin_studio_ctl.py"

def _mod():
    spec = importlib.util.spec_from_file_location("digital_twin_studio_ctl", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def _run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], text=True, capture_output=True, check=check)

class DigitalTwinStudioCtlTests(unittest.TestCase):
    def test_spdx_firewall_allows_27_and_blocks_all_16_noncommercial_copyleft(self) -> None:
        mod = _mod()
        self.assertEqual(27, len(mod.ALLOW_LICENSES))
        self.assertEqual(16, len(mod.DENY_LICENSES))
        allow = json.loads(_run("audit-licenses", "--tools", *sorted(mod.ALLOW_LICENSES)).stdout)
        self.assertEqual("ALLOW", allow["status"])
        self.assertEqual(27, len(allow["allowed"]))
        self.assertEqual([], allow["denied"])

        for bad in sorted(mod.DENY_LICENSES):
            with self.subTest(bad=bad):
                res = _run("audit-licenses", "--tools", "musetalk-1.5", bad, check=False)
                self.assertEqual(2, res.returncode)
                self.assertEqual("DENY", json.loads(res.stdout)["status"])

    def test_4pass_twin_pipeline_under_485_gb_and_plate_baking(self) -> None:
        twin = json.loads(_run("plan-twin", "--vram-gb", "6.0").stdout)
        self.assertTrue(twin["ok"])
        self.assertEqual(4, len(twin["passes"]))
        self.assertLessEqual(twin["peak_vram_gb"], 4.85)
        self.assertTrue(twin["sequential_unload"])
        self.assertEqual(0, twin["passes"][1]["cpu_landmarking"]["gpu_vram_mb"])

        tight = _run("plan-twin", "--vram-gb", "4.0", check=False)
        self.assertEqual(2, tight.returncode)
        self.assertFalse(json.loads(tight.stdout)["ok"])

        plates = json.loads(_run("bake-plates", "--count", "10", "--duration", "12").stdout)
        self.assertEqual(10, len(plates["plates"]))
        self.assertEqual(2, _run("bake-plates", "--count", "6", check=False).returncode)
        self.assertEqual(2, _run("bake-plates", "--duration", "20", check=False).returncode)

    def test_6x6_cinema_optics_matrix_deterministic_for_sd_cli_and_wan(self) -> None:
        mod = _mod()
        self.assertEqual(6, len(mod.CAMERA_BODIES))
        self.assertEqual(6, len(mod.CINEMA_LENSES))
        for target in ("sd-cli", "wan2.1-1.3b"):
            combos = set()
            for cam in mod.CAMERA_BODIES:
                for lens in mod.CINEMA_LENSES:
                    out1 = json.loads(_run("compile-cinema-prompt", "--camera", cam, "--lens", lens, "--target", target, "--subject", "presenter").stdout)
                    out2 = json.loads(_run("compile-cinema-prompt", "--camera", cam, "--lens", lens, "--target", target, "--subject", "presenter").stdout)
                    self.assertEqual(out1, out2)
                    self.assertEqual(6.0, out1["vram_tier_gb"])
                    combos.add(out1["prompt"])
            self.assertEqual(36, len(combos))

    def test_single_span_bidi_frosted_captions_and_mentioned_logos(self) -> None:
        mod = _mod()
        ok = json.loads(_run("format-bidi", "--runs", "rtl:مرحبا", "ltr:SHAFT", "--baseline-delta", "0.5").stdout)
        self.assertTrue(ok["single_span_wrapper"])
        self.assertEqual(1, ok["html"].count("<span"))
        self.assertIn('<bdi dir="rtl">', ok["html"])
        self.assertEqual(2, _run("format-bidi", "--runs", "rtl:مرحبا", "--baseline-delta", "1.5", check=False).returncode)
        self.assertEqual(2, _run("format-bidi", "--runs", "rtl:مرحبا", "--baseline-delta", "-1.5", check=False).returncode)
        rc_flex, _ = mod.format_bidi_span([("rtl", "مرحبا"), ("ltr", "SHAFT")], flex_direct_bdi=True)
        self.assertEqual(2, rc_flex)

        words_payload = json.dumps([
            {"word": "Hello", "start_ms": 0, "end_ms": 300, "dir": "ltr"},
            {"word": "عالم", "start_ms": 300, "end_ms": 700, "dir": "rtl"},
        ])
        caps = json.loads(_run("emit-captions", "--words-json", words_payload).stdout)
        self.assertEqual(2, len(caps["cues"]))
        self.assertEqual("frosted-active-pill", caps["cues"][0]["pill_style"])

        ok_logo = json.loads(_run("audit-mentioned-logos", "--transcript", "Use LightCraft and FilmCraft today", "--logos", "LightCraft", "FilmCraft").stdout)
        self.assertEqual("ALLOW", ok_logo["status"])
        bad_logo = _run("audit-mentioned-logos", "--transcript", "Use GitHub Actions to render today", "--logos", "Git", "R", "UnmentionedApp", check=False)
        self.assertEqual(2, bad_logo.returncode)
        self.assertEqual(["Git", "R", "UnmentionedApp"], json.loads(bad_logo.stdout)["unmentioned"])

    def test_dual_format_director_and_skill_router_budget(self) -> None:
        v_stress = json.loads(_run("plan-director", "--format", "9:16", "--segment-kind", "stress_word").stdout)
        self.assertEqual(1.0, v_stress["speaker_ratio"])
        self.assertEqual("#FF00FF", v_stress["pixel_companion"]["chroma_key"])
        v_tech = json.loads(_run("plan-director", "--format", "9:16", "--segment-kind", "technical_keyword").stdout)
        self.assertEqual(0.5, v_tech["speaker_ratio"])

        for state in ("studio_keynote", "guided_scope_stage", "fullscreen_live_code_run", "split_compare_clinic"):
            bcast = json.loads(_run("plan-director", "--format", "16:9", "--state", state).stdout)
            self.assertTrue(bcast["ok"])
            self.assertEqual(5, len(bcast["live_scope_hud"]["steps"]))
            self.assertFalse(bcast["mini_presenter_dock"]["overlaps_hud"])

        skill_md = (AD / "skills" / "digital-twin-lipsync" / "SKILL.md").read_text(encoding="utf-8")
        self.assertLess(len(skill_md.encode("utf-8")), 2000)
        desc = next(line.split(":", 1)[1].strip() for line in skill_md.splitlines() if line.startswith("description:"))
        self.assertLessEqual(len(desc), 140)
        self.assertEqual([], harness_index.verify_skill_entrypoints_and_links(ROOT))

if __name__ == "__main__":
    unittest.main()
