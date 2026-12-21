"""#1126 PEP 503 symbol_norm and protocol bridges."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.codegraph_wal import bridge_key, symbol_hash, symbol_norm

class SymbolNormTests(unittest.TestCase):
    def test_version_stripped_pep503_and_local_excluded(self):
        a = "scip-python python chaos_control 4.0.0 `harness.runtime.explore`/tool()."
        b = "scip-python python chaos-control 0.0.0 `harness.runtime.explore`/tool()."
        self.assertEqual(symbol_norm(a), symbol_norm(b))
        self.assertEqual(symbol_hash(a), symbol_hash(b))
        self.assertIsNone(symbol_norm("local 12"))
        self.assertEqual("mcp_tool:shaft_call_tool", bridge_key("mcp_tool", "shaft_call_tool"))
        self.assertIn("`harness.runtime.explore`", symbol_norm(a) or "")

if __name__ == "__main__":
    unittest.main()
