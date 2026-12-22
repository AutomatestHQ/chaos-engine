"""Nested LICENSE traps behind a permissive root (#1188)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "security"))
import ce_sc12_supply_chain_lint as sc12

class SubtreeTests(unittest.TestCase):
    def test_nested_elastic_behind_mit_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "LICENSE").write_text("MIT License\n\nPermission is hereby granted, free of charge...\n", encoding="utf-8")
            app = root / "app"
            app.mkdir()
            (app / "LICENSE").write_text("Elastic License 2.0\n", encoding="utf-8")
            found = sc12.scan_paths([root])
            self.assertTrue(any(x.startswith("SC12-SUBTREE-LICENSE") for x in found), found)
