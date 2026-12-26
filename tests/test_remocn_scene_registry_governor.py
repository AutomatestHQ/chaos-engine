#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Unit tests for remocn_scene_registry_governor.py ([RMC-CE-E1])."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
from remocn_scene_registry_governor import (  # noqa: E402
    LocalSceneCatalog,
    audit_registry_and_mcp_manifest,
    detect_shadcn_tsx_corruption_and_bundler_drift,
)


class TestRemocnSceneRegistryGovernor(unittest.TestCase):
    def test_clean_manifest_passes_including_40hex_pinned_skill(self) -> None:
        manifest = {
            "mcp_endpoints": [{"url": "http://127.0.0.1:0/local", "query_log_max_chars": 0}],
            "dependencies": {"@remotion/core": "4.0.542", "remotion": "4.0.542"},
            "install_commands": [f"npx skills add owner/name@{'a' * 40}"],
            "registry_entries": [
                {"id": "title-reveal-hold", "license": "MIT", "sha256": "a" * 64, "redistributable": True},
                {"id": "metric-counter-card", "license": "MIT OR Apache-2.0", "sha256": "c" * 64, "redistributable": True},
            ],
        }
        res = audit_registry_and_mcp_manifest(manifest)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["finding_count"], 0)

    def test_blocks_hosted_mcp_telemetry_unpinned_and_paid(self) -> None:
        manifest = {
            "mcp_endpoints": [{"url": "https://remocn.dev/mcp", "query_log_max_chars": 200}],
            "dependencies": {"@openpanel/nextjs": "^1.0.0", "@remotion/core": "5.0.0", "remotion-dev/skills": "2d81424"},
            "install_commands": ["npx shadcn@latest add @remocn/slide-doors", "npx skills add remotion-dev/skills --yes"],
            "registry_entries": [
                {"id": "pro-deck", "license": "NOASSERTION", "sha256": "bad", "redistributable": False},
                {"id": "dual-bad", "license": "MIT AND GPL-3.0", "sha256": "b" * 64, "redistributable": True},
            ],
        }
        codes = {f["code"] for f in audit_registry_and_mcp_manifest(manifest)["findings"]}
        for expected in (
            "MCP_HOSTED_EXFIL",
            "MCP_QUERY_LOGGING",
            "BLOCKED_PACKAGE",
            "REMOTION_MAJOR_UNSUPPORTED",
            "UNPINNED_REMOTE_INSTALL",
            "BANNED_SKILL_SOURCE",
            "NON_PERMISSIVE_LICENSE",
            "NON_REDISTRIBUTABLE_TEMPLATE",
            "MISSING_SHA256_PIN",
        ):
            self.assertIn(expected, codes)

    def test_detects_shadcn_space_stripping_and_bundler_drift(self) -> None:
        bad_tsx = {"Hero.tsx": 'const out = text.split(" ").join("");\n<Row separator="" />'}
        bad_cfg = "Config.overrideWebpackConfig((c) => c);"
        res = detect_shadcn_tsx_corruption_and_bundler_drift(bad_tsx, bad_cfg, uses_webgl2_shader=True)
        codes = {i["code"] for i in res["issues"]}
        self.assertEqual(
            codes,
            {"SHADCN_SPACE_STRIP_JOIN", "SHADCN_EMPTY_SEPARATOR_PROP", "MISSING_DUAL_BUNDLER_OVERRIDE", "WEBGL2_MISSING_ANGLE_GL"},
        )

    def test_clean_bundler_config_with_angle_passes(self) -> None:
        cfg = 'Config.overrideBundlerConfig((c)=>c); Config.overrideWebpackConfig((c)=>c); Config.setChromiumOpenGlRenderer("angle");'
        res = detect_shadcn_tsx_corruption_and_bundler_drift({"Hero.tsx": '<Row separator=" " />'}, cfg, uses_webgl2_shader=True)
        self.assertTrue(res["ok"])

    def test_local_catalog_search_get_and_plan_60fps(self) -> None:
        cat = LocalSceneCatalog()
        self.assertEqual(len(cat.search_components("terminal", tier="ui_primitive")), 1)
        self.assertEqual(cat.get_component("terminal-simulator")["ref_duration_30fps"], 90)
        plan = cat.plan_video("cli-tool-demo", ["Ship fast", "Run chaos-cut"], fps=60)
        self.assertEqual(plan["min_hold_frames"], 24)
        self.assertEqual(plan["beats"][0]["duration_frames"], 90)
        self.assertTrue(cat.audit_storyboard_hold(plan, fps=60)["ok"])
        with self.assertRaises(ValueError):
            cat.audit_storyboard_hold(plan, fps=0)
        with self.assertRaises(ValueError):
            cat.plan_video("cli-tool-demo", [], fps=30)

    def test_storyboard_rejects_slide_doors_partial_hold_and_nan_ratio(self) -> None:
        cat = LocalSceneCatalog()
        bad_board = {
            "beats": [
                {"beat_index": 0, "component_id": "slide-doors", "full_clause_hold_frames": 6, "visible_word_ratio": 0.66},
                {"beat_index": 1, "component_id": "title-reveal-hold", "full_clause_hold_frames": 15, "visible_word_ratio": float("nan")},
            ]
        }
        res = cat.audit_storyboard_hold(bad_board, fps=30)
        self.assertFalse(res["ok"])
        codes = {v["code"] for v in res["violations"]}
        self.assertIn("COMPONENT_NO_FULL_HOLD", codes)
        self.assertIn("HOLD_BELOW_READABILITY_FLOOR", codes)
        self.assertEqual(sum(1 for v in res["violations"] if v["code"] == "HOLD_BELOW_READABILITY_FLOOR"), 2)


if __name__ == "__main__":
    unittest.main()
