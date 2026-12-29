#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Unit tests for Wave CMC VR Cinema Media Core governor."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
from vr_cinema_media_core_governor import REQUIRED_VIDEO_MIMES, validate_cmc_contract  # noqa: E402


class TestVrCinemaMediaCoreGovernor(unittest.TestCase):
    def _valid_spec(self) -> dict[str, object]:
        return {
            "components": [
                "androidx.media3:1.11.2",
                "Depth-Anything-V2-Small",
                "snapdragon-gsr-v1-v2",
                "FidelityFX-FSR-1.0",
                "steam-audio-v4.8.1",
                "SADIE-II-v2-2-KU100",
            ],
            "registered_mimes": list(REQUIRED_VIDEO_MIMES),
            "octet_stream_host_wildcard": True,
            "multi_dot_pattern_depth": 7,
            "direct_cinema_launch_ms": 280.0,
            "format_detect_ms": 18.0,
            "max_disparity_deg": 1.35,
            "max_flash_hz": 2.5,
            "pcvr_peak_vram_mib": 3420,
            "true_peak_dbtp": -1.2,
            "ou_seam_uv_clamp": True,
        }

    def test_valid_cinema_contract_passes(self) -> None:
        res = validate_cmc_contract(self._valid_spec())
        self.assertTrue(res["ok"], res["errors"])

    def test_firewalled_nc_and_copyleft_rejected(self) -> None:
        spec = self._valid_spec()
        spec["components"] = ["Depth-Anything-V2-Large", "DepthFlow-AGPL"]
        res = validate_cmc_contract(spec)
        self.assertFalse(res["ok"])
        self.assertTrue(any("firewalled_components" in e for e in res["errors"]))

    def test_missing_octet_host_or_ou_seam_rejected(self) -> None:
        spec = self._valid_spec()
        spec["octet_stream_host_wildcard"] = False
        spec["ou_seam_uv_clamp"] = False
        res = validate_cmc_contract(spec)
        self.assertFalse(res["ok"])
        self.assertIn("octet_stream_requires_host_wildcard", res["errors"])
        self.assertIn("missing_ou_seam_uv_clamp", res["errors"])


if __name__ == "__main__":
    unittest.main()
