"""diskcache and path-exfil CE-SC12 guards (#1187)."""
from __future__ import annotations
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "security"))
import ce_sc12_supply_chain_lint as sc12

class DmlTests(unittest.TestCase):
    def test_diskcache_blocked(self):
        ids = {f.split(":", 1)[0] for f in sc12.scan_text("cache.py", "import diskcache\n")}
        self.assertIn("SC12-DISKCACHE", ids)
