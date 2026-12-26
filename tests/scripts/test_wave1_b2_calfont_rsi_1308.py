"""Regression tests for Wave-1 B2: CAL-FONT (#1315), RSI (#1319), relayed-delete hint (#1308)."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "scripts" / "ci"))

import check_caliber_brand  # noqa: E402
from rules.operation_boundary_pkg import policy as ob_policy  # noqa: E402


class TestWave1B2(unittest.TestCase):
    def test_caliber_brand_and_pending_upstream_bold_omitted(self) -> None:
        self.assertEqual([], check_caliber_brand.audit_caliber_brand(ROOT))
        fm = json.loads((ROOT / "docs/brand/fonts/caliber-duo-font-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(fm["fontSuiteId"], "caliber-duo-v1")
        self.assertFalse((ROOT / "docs/brand/fonts/CaliberDisplay-Bold.woff2").exists())
        self.assertTrue((ROOT / "docs/brand/fonts/CaliberDisplay-SemiBold.woff2").is_file())
        self.assertTrue((ROOT / "docs/brand/fonts/CaliberText-Medium.woff2").is_file())
        self.assertTrue((ROOT / "docs/brand/fonts/CaliberText-Regular.woff2").is_file())

    def test_delivery_worker_brief_mentioning_adversarial_review_not_classified_as_review(self) -> None:
        # assert-justified: replaced manual part loader assert with canonical hooks.delegation_gate import
        from hooks import delegation_gate as dg
        brief = {
            "subagent_type": "implementer",
            "description": "Delivery Lead PR B1",
            "prompt": "Implement patch and prepare packet for 2x sequential adversarial review. review-subject: ws-b1.",
        }
        self.assertNotEqual(dg.classify("Agent", brief, ()), "review")

    def test_relayed_delete_hint_explains_lost_exemption(self) -> None:
        cmd_sub = 'python3 harness/tool.py delete-check --code ABCDEF --command "rm -rf -- $(cat list.txt)"'
        self.assertEqual(ob_policy.relayed_delete_block(cmd_sub), "relayed-delete-code")
        hint = ob_policy.relayed_delete_hint(cmd_sub)
        self.assertIn("substitution", hint)
        cmd_wrap = 'if true; then python3 harness/tool.py delete-check --code ABCDEF --command "rm -f a"; fi'
        self.assertEqual(ob_policy.relayed_delete_block(cmd_wrap), "relayed-delete-code")
        self.assertIn("lead its statement", ob_policy.relayed_delete_hint(cmd_wrap))


if __name__ == "__main__":
    unittest.main()
