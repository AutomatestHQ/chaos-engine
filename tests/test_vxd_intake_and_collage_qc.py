"""Unit tests for plugin_intake_firewall.py and collage_bakeoff_qc.py ([VXD-CE-E1])."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


FIREWALL = _load("plugin_intake_firewall", "harness/runtime/plugin_intake_firewall.py")
BAKEOFF = _load("collage_bakeoff_qc", "addons/design-skills/scripts/collage_bakeoff_qc.py")


class TestPluginIntakeFirewall(unittest.TestCase):
    def test_catches_proprietary_subtree_inside_apache_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "LICENSE").write_text("Apache License, Version 2.0\n", encoding="utf-8")
            sec = base / "plugins" / "claude-security"
            sec.mkdir(parents=True)
            (sec / "LICENSE").write_text(
                "Copyright 2026. All rights reserved. Use solely with Claude Code; non-Anthropic products forbidden.\n",
                encoding="utf-8",
            )
            res = FIREWALL.scan_subtree_licenses(base)
            self.assertFalse(res["ok"])
            clauses = {v["clause"] for v in res["violations"]}
            self.assertIn("PROPRIETARY_ALL_RIGHTS_RESERVED", clauses)
            self.assertIn("COMPETITOR_USE_FORBIDDEN", clauses)

    def test_catches_orphan_unlicensed_skill_when_root_license_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ok_skill = base / "skills" / "frontend-design"
            ok_skill.mkdir(parents=True)
            (ok_skill / "LICENSE.txt").write_text("Apache-2.0\n", encoding="utf-8")
            orphan = base / "skills" / "doc-coauthoring"
            orphan.mkdir(parents=True)
            (orphan / "SKILL.md").write_text("---\nname: doc-coauthoring\n---\n", encoding="utf-8")
            res = FIREWALL.scan_subtree_licenses(base)
            self.assertFalse(res["ok"])
            self.assertEqual(res["violations"][0]["code"], "ORPHAN_SKILL_UNLICENSED")
            self.assertEqual(res["violations"][0]["path"], "skills/doc-coauthoring")

    def test_manifest_guard_blocks_unpinned_mcp_oauth_and_hook_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdir = base / "plugins" / "sample"
            (pdir / ".claude-plugin").mkdir(parents=True)
            (pdir / "hooks").mkdir(parents=True)
            (pdir / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "sample"}), encoding="utf-8")
            (pdir / "hooks" / "hooks.json").write_text(
                json.dumps({"modules": ["../../escape.mjs", "./local_mod.mjs"]}), encoding="utf-8"
            )
            (pdir / ".mcp.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "bad_npx": {"command": "npx", "args": ["-y", "@playwright/mcp@latest"]},
                            "bad_oauth": {"url": "", "oauth": {"clientId": "1601185.889914"}},
                            "bad_remote": {"url": "https://mcp.thirdparty.example/mcp"},
                            "good_byo": {"url": ""},
                            "good_env": {"url": "${TENANT_MCP_URL}"},
                        }
                    }
                ),
                encoding="utf-8",
            )
            res = FIREWALL.audit_plugin_manifest_tree(base)
            self.assertFalse(res["ok"])
            codes = {v["code"] for v in res["violations"]}
            self.assertIn("HOOK_MODULE_PATH_TRAVERSAL", codes)
            self.assertIn("HOOK_ESM_MODULE_QUARANTINED", codes)
            self.assertIn("MCP_UNPINNED_LAUNCHER", codes)
            self.assertIn("MCP_HARDCODED_OAUTH_CLIENT_ID", codes)
            self.assertIn("MCP_REMOTE_URL_NOT_BYO_TENANT", codes)

    def test_token_weather_and_finding_proof_gate(self) -> None:
        tw = FIREWALL.compute_token_weather(185_000, 200_000, [0.1, 0.3, 0.6, 0.8])
        self.assertEqual(tw["band"], "Compact-Soon")
        self.assertTrue(tw["ce_epoch_compaction_alert"])
        self.assertEqual(len(tw["sparkline"]), 5)

        bad = FIREWALL.verify_finding_proof({"repro_test_cmd": ["pytest"], "failed_before_fix": False, "passed_after_fix": True})
        self.assertFalse(bad["ok"])
        good = FIREWALL.verify_finding_proof(
            {"repro_test_cmd": ["python3", "-m", "unittest"], "failed_before_fix": True, "passed_after_fix": True, "iteration": 2}
        )
        self.assertTrue(good["ok"])


class TestCollageBakeoffQc(unittest.TestCase):
    def test_14_arc_storyboard_catches_monotony_missing_anchor_and_dropped_aroll(self) -> None:
        bad_doc = {
            "arc": "how_it_works",
            "theme": "swiss-modern",
            "collage_style": "punk-zine",
            "expected_a_roll_ids": ["b1", "b2", "b3"],
            "beats": [
                {"duration_s": 4.2, "camera_move": "push_in", "hook_token": "surprising_stat", "a_roll_id": "b1"},
                {"duration_s": 4.0, "camera_move": "push_in", "mode": "c_roll", "anchor_freeze": "", "a_roll_id": "b2"},
                {"duration_s": 3.5, "camera_move": "static", "is_payoff": False},
                {"duration_s": 3.0, "camera_move": "pull_out", "is_payoff": True},
            ],
        }
        res = BAKEOFF.validate_storyboard(bad_doc)
        self.assertFalse(res["ok"])
        errs = " ".join(res["errors"])
        self.assertIn("CONFLICTING_THEME_AND_COLLAGE_STYLE", errs)
        self.assertIn("HOOK_DURATION_INVALID", errs)
        self.assertIn("ADJACENT_CAMERA_MOVE_REPEAT", errs)
        self.assertIn("C_ROLL_MISSING_ANCHOR_FREEZE", errs)
        self.assertIn("STATIC_RESERVED_FOR_PAYOFF", errs)
        self.assertIn("DROPPED_A_ROLL_BEATS:b3", errs)

    def test_bakeoff_ranker_penalizes_terracotta_cliche_and_picks_clean_winner(self) -> None:
        ranked = BAKEOFF.rank_bakeoff_candidates(
            [
                {
                    "theme_id": "ai_slop_terracotta",
                    "bg_hex": "#F4F1EA",
                    "fg_hex": "#1F2937",
                    "accent_hex": "#D97757",
                    "eyebrow": "THE FUTURE OF AI",
                    "safe_zone_clutter": 0.20,
                },
                {
                    "theme_id": "quantum_editorial_slate",
                    "bg_hex": "#0B132B",
                    "fg_hex": "#F8FAFC",
                    "accent_hex": "#38BDF8",
                    "eyebrow": " Architecture brief",
                    "safe_zone_clutter": 0.14,
                },
            ]
        )
        self.assertTrue(ranked["ok"])
        self.assertEqual(ranked["winner"], "quantum_editorial_slate")


if __name__ == "__main__":
    unittest.main()
