"""Canonical docs/brand/brand-manifest.json and self-review integrity tests (#860)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "docs" / "brand" / "brand-manifest.json"
SELF_REVIEW = ROOT / "scripts" / "maint" / "harness_self_review.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


SR = _load("ce_self_review_brand_test", SELF_REVIEW)


class BrandManifestTests(unittest.TestCase):
    def test_brand_manifest_schema_clients_and_self_review_pass(self) -> None:
        self.assertTrue(MANIFEST.is_file())
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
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
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td)
            shutil.copytree(ROOT / "docs" / "brand", fake / "docs" / "brand")
            svg = fake / "docs" / "brand" / "clients" / "grok.svg"
            svg.write_text(svg.read_text(encoding="utf-8") + "<!-- tamper -->\n", encoding="utf-8")
            findings = SR.audit_brand_manifest(fake)
            self.assertTrue(any("sha256 mismatch" in f for f in findings), findings)


if __name__ == "__main__":
    unittest.main()
