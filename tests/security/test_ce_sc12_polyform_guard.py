"""Polyform and posthog-js CE-SC12 guards (#1186)."""
from __future__ import annotations
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "security"))
import ce_sc12_supply_chain_lint as sc12

class PolyformTests(unittest.TestCase):
    def test_polyform_and_posthog_js(self):
        ids = {f.split(":", 1)[0] for f in sc12.scan_text("LICENSE", "Polyform-Free-Trial-1.0.0\n")}
        self.assertIn("SC12-POLYFORM", ids)
        ids = {f.split(":", 1)[0] for f in sc12.scan_text("package.json", '{"dependencies":{"posthog-js":"1"}}')}
        self.assertIn("SC12-POSTHOG-JS", ids)
