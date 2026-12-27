"""Canonical docs/brand/brand-manifest.json and self-review integrity tests (#860)."""
from __future__ import annotations
from tests.support import ROOT, _TD, load_mod as _load, _rt, _wt
import json
import shutil
import unittest
from pathlib import Path
MANIFEST = ROOT / "docs" / "brand" / "brand-manifest.json"
SELF_REVIEW = ROOT / "scripts" / "maint" / "harness_self_review.py"
SR = _load("ce_self_review_brand_test", SELF_REVIEW)
class BrandManifestTests(unittest.TestCase):
 def test_brand_manifest_schema_clients_and_self_review_pass(self) -> None:
  self.assertTrue(MANIFEST.is_file())
  data = json.loads(_rt(MANIFEST))
  self.assertEqual(1, data["schemaVersion"])
  for brand in ("chaosengine", "chaosterminal", "shaft_engine", "automatest"):
   self.assertIn(brand, data["first_party"])
  expected_clients = {
   "claude-code",
   "codex",
   "grok",
   "copilot-cli",
   "opencode",
   "antigravity",
   "cursor",
   "gemini-cli",
   "github",
   "osi-mit",
  }
  self.assertEqual(expected_clients, set(data["clients"].keys()))
  self.assertEqual([], SR.audit_brand_manifest(ROOT))
 def test_audit_brand_manifest_rejects_tampered_digest(self) -> None:
  with _TD() as td:
   fake = Path(td)
   shutil.copytree(ROOT / "docs" / "brand", fake / "docs" / "brand")
   svg = fake / "docs" / "brand" / "clients" / "grok.svg"
   _wt(svg, _rt(svg) + "<!-- tamper -->\n")
   findings = SR.audit_brand_manifest(fake)
   self.assertTrue(any("sha256 mismatch" in f for f in findings), findings)
 def test_check_caliber_brand_enforces_32_hex_and_obsidian_dark_surfaces(self) -> None:
  cb = _load("ce_caliber_brand_test", ROOT / "scripts" / "ci" / "check_caliber_brand.py")
  self.assertEqual([], cb.audit_caliber_brand(ROOT))
  with _TD() as td:
   fake = Path(td)
   shutil.copytree(ROOT / "docs", fake / "docs")
   shutil.copytree(ROOT / "addons" / "design-qc" / "brand", fake / "addons" / "design-qc" / "brand")
   (fake / "harness" / "runtime").mkdir(parents=True)
   _wt(fake / "harness" / "runtime" / "leak.py", 'BG = "#10141C"\nRG = "rgba(16, 20, 28, 1)"\nHS = "hsl(220, 27.3%, 8.6%)"\n')
   (fake / "addons" / "design-qc" / "scripts").mkdir(parents=True)
   _wt(fake / "addons" / "design-qc" / "scripts" / "surface_qc.py", 'BAD = "#10141C"  # purple-blue-gradient\n')
   (fake / "docs" / "assets" / "social-preview-1280x640.svg").write_text(
    _rt(fake / "docs" / "assets" / "social-preview-1280x640.svg").replace("#1E293B", "#00335C", 1),
    encoding="utf-8",
   )
   dark_svg = fake / "docs" / "brand" / "symbol-dark.svg"
   _wt(dark_svg, _rt(dark_svg).replace('<rect width="1024" height="1024" fill="#0F172A"/>', '<g><rect width="100%" height="100%" fill="#00335C"/></g>', 1))
   _wt(fake / "addons" / "design-qc" / "brand" / "rogue-dark.svg", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-geometry="caliber-v1"/>')
   findings = cb.audit_caliber_brand(fake)
   self.assertTrue(any("leak.py:1" in f and "#10141C" in f for f in findings), findings)
   self.assertTrue(any("leak.py:2" in f and "#10141C" in f for f in findings), findings)
   self.assertTrue(any("leak.py:3" in f for f in findings), findings)
   self.assertTrue(any("surface_qc.py:1" in f and "#10141C" in f for f in findings), findings)
   self.assertTrue(any("social-preview-1280x640.svg" in f and "Deep Navy" in f for f in findings), findings)
   self.assertTrue(any("symbol-dark.svg" in f and "full-canvas" in f for f in findings), findings)
   self.assertTrue(any("rogue-dark.svg" in f for f in findings), findings)
if __name__ == "__main__":
 unittest.main()
