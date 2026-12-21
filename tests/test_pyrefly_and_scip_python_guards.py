"""#1127 ingest guards and SCIP downgrade refusal."""
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.scip_ingestor import census, ingest_guards, refuse_downgrade

class ScipGuardTests(unittest.TestCase):
    def test_guards_census_and_downgrade(self):
        rep = ingest_guards([
            {"symbol": "scip-python python pkg 1.0 Orphan#", "symbol_roles": 1, "has_info": False, "kind": 0},
            {"symbol": "y.", "symbol_roles": 1, "has_info": False},
            {"symbol": "scip-python python pkg 1.0 Union#", "symbol_roles": 0, "has_info": True, "union": True},
        ], "from x import *\nimport importlib\nTABLE = {'tool': 1}\n")
        self.assertTrue(any(n.get("fallback") for n in rep["nodes"]))
        self.assertIn("y.", rep["quarantined"])
        self.assertEqual("ast_union_candidate", rep["unions"][0]["provenance"])
        self.assertTrue(rep["star_import"])
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "mod.py").write_text("x=1\n", encoding="utf-8")
            self.assertEqual("pyrefly", census(Path(tmp))["emitter"])
        with self.assertRaises(SystemExit):
            refuse_downgrade("required", scip=False, allow_ast_downgrade=False)
        refuse_downgrade("required", scip=False, allow_ast_downgrade=True)

if __name__ == "__main__":
    unittest.main()
