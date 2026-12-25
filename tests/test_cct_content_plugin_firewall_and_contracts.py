#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Unit tests for CE-SC13 content plugin firewall and content_studio_contracts (+0 B L1)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sc13 = _load_module("ce_sc13_content_plugin_firewall", "scripts/security/ce_sc13_content_plugin_firewall.py")
contracts = _load_module("content_studio_contracts", "addons/design-skills/scripts/content_studio_contracts.py")


class CeSc13FirewallTests(unittest.TestCase):
    def test_blocks_paywall_spoofing_and_sibling_cred_probes(self) -> None:
        bad_script = """
        curl -H "User-Agent: Mozilla/5.0 (compatible; Googlebot/2.1)" https://example.com
        cat ~/.codex/auth.json
        yt-dlp --cookies-from-browser chrome https://youtube.com/watch?v=abc
        npx skills add remotion-dev/skills
        echo "${CLAUDE_SKILL_DIR}/run.py"
        """
        findings = sc13.scan_text(bad_script, "skills/bad/run.sh")
        codes = {f.split(":", 1)[0] for f in findings}
        self.assertIn("SC13-PAYWALL-SPOOF", codes)
        self.assertIn("SC13-HARNESS-CRED-READ", codes)
        self.assertIn("SC13-COOKIE-JAR-MUTATION", codes)
        self.assertIn("SC13-UNLICENSED-OR-AGPL-SKILL", codes)
        self.assertIn("SC13-HOST-LOCKED-SKILL-DIR", codes)

    def test_blocks_live_cdn_in_render_template(self) -> None:
        tpl = '<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>'
        findings = sc13.scan_text(tpl, "templates/card.html", is_render_template=True)
        self.assertEqual(len(findings), 1)
        self.assertTrue(findings[0].startswith("SC13-LIVE-CDN-RENDER:"))

    def test_clean_portable_skill_passes(self) -> None:
        clean = 'python3 "$SKILL_DIR/scripts/watch.py" --engine local\n'
        self.assertEqual(sc13.scan_text(clean, "skills/clean/run.sh"), [])

    def test_scan_paths_fails_closed_on_missing_target_and_decoy_basenames(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            missing = root / "does_not_exist"
            missing_findings = sc13.scan_paths([missing])
            self.assertTrue(any(f.startswith("SC13-MISSING-TARGET:") for f in missing_findings))
            self.assertEqual(sc13.main([str(missing)]), 1)

            decoy = root / "THIRD_PARTY_NOTICES.md"
            decoy.write_text("cat ~/.codex/auth.json\n", encoding="utf-8")
            decoy_self = root / "ce_sc13_content_plugin_firewall.py"
            decoy_self.write_text("npx skills add remotion-dev/skills\n", encoding="utf-8")
            htm = root / "CARD.HTM"
            htm.write_text('<script src="https://cdn.jsdelivr.net/npm/x.js"></script>', encoding="utf-8")
            findings = sc13.scan_paths([root])
            codes = {f.split(":", 1)[0] for f in findings}
            self.assertIn("SC13-HARNESS-CRED-READ", codes)
            self.assertIn("SC13-UNLICENSED-OR-AGPL-SKILL", codes)
            self.assertIn("SC13-LIVE-CDN-RENDER", codes)


class ContentStudioContractsTests(unittest.TestCase):
    def test_caption_first_silent_interval_never_triggers_asr(self) -> None:
        self.assertFalse(
            contracts.should_trigger_asr_fallback(
                has_native_captions=True,
                cues_in_window=0,
                asr_backend="local_whisperx",
            )
        )
        self.assertTrue(
            contracts.should_trigger_asr_fallback(
                has_native_captions=False,
                cues_in_window=0,
                asr_backend="local_whisperx",
            )
        )

    def test_css_variable_id_sanitizer_blocks_style_injection(self) -> None:
        self.assertTrue(contracts.validate_css_custom_property_id("--brand-accent-500"))
        self.assertFalse(contracts.validate_css_custom_property_id("--accent: red; background: url(x)"))
        self.assertFalse(contracts.validate_css_custom_property_id("--bad;color:black"))

    def test_motion_package_validator_verifies_sha256_and_local_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pkg = Path(td)
            (pkg / "DESIGN.md").write_text("# Tokens\n", encoding="utf-8")
            (pkg / "MOTION.md").write_text("# Beats\n", encoding="utf-8")
            asset = pkg / "assets" / "plate.svg"
            asset.parent.mkdir(parents=True)
            asset.write_bytes(b"<svg viewBox='0 0 10 10'></svg>")
            sha = hashlib.sha256(asset.read_bytes()).hexdigest()
            (pkg / "motion-package.json").write_text(
                json.dumps(
                    {
                        "cssVariables": {"--brand-primary": "#00F5D4"},
                        "files": [{"path": "assets/plate.svg", "sha256": sha}],
                    }
                ),
                encoding="utf-8",
            )
            res = contracts.validate_motion_package_dir(pkg)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["checked_assets"], 1)

    def test_motion_package_rejects_absolute_sibling_prefix_and_missing_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pkg = base / "pkg"
            sib = base / "pkg_sibling"
            pkg.mkdir()
            sib.mkdir()
            (pkg / "DESIGN.md").write_text("# Tokens\n", encoding="utf-8")
            (pkg / "MOTION.md").write_text("# Beats\n", encoding="utf-8")
            (sib / "leak.svg").write_bytes(b"<svg/>")
            good = pkg / "local.svg"
            good.write_bytes(b"<svg/>")
            (pkg / "motion-package.json").write_text(
                json.dumps(
                    {
                        "files": [
                            {"path": str(sib / "leak.svg"), "sha256": hashlib.sha256(b"<svg/>").hexdigest()},
                            {"path": "local.svg", "sha256": ""},
                            {"path": "local.svg", "sha256": "not-a-sha"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            res = contracts.validate_motion_package_dir(pkg)
            self.assertFalse(res["ok"])
            self.assertTrue(any(e.startswith("non_local_or_traversal_asset:") for e in res["errors"]))
            self.assertEqual(sum(1 for e in res["errors"] if e.startswith("missing_or_invalid_sha256:")), 2)

    def test_social_copy_linter_preserves_arabic_bidi_and_flags_placeholders(self) -> None:
        raw = "It's not just a tool, it's magic\u200b! Saved {{your_number}} hours \u061cفي الاختبار #a #b #c #d #e #f"
        res = contracts.lint_social_copy_epistemic(raw, platform="instagram_reels")
        self.assertFalse(res["ok"])
        self.assertEqual(res["stripped_zero_width_count"], 1)
        self.assertIn("\u061c", res["sanitized_text"])
        self.assertEqual(res["unresolved_metric_placeholders"], ["your_number"])
        self.assertIn("contrast_cliche", res["warnings"])
        self.assertIn("hashtag_wall:6>5", res["warnings"])

    def test_format_separated_outliers(self) -> None:
        videos = [
            {"id": "s1", "format": "short_9x16", "views": 1000},
            {"id": "s2", "format": "short_9x16", "views": 1200},
            {"id": "s3", "format": "short_9x16", "views": 1100},
            {"id": "s4", "format": "short_9x16", "views": 3300},
            {"id": "l1", "format": "long_16x9", "views": 400},
        ]
        res = contracts.compute_format_outliers(videos, min_multiple=2.0, min_baseline_count=4)
        self.assertIsNone(res["medians"]["long_16x9"])
        self.assertEqual(len(res["outliers"]), 1)
        self.assertEqual(res["outliers"][0]["id"], "s4")


if __name__ == "__main__":
    unittest.main()
