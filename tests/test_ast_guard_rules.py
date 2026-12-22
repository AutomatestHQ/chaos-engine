"""AST relational rules, stopBy, and unbound fix rejection (#1190)."""
from __future__ import annotations
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ast_rules

SRC = "def f():\n    with open('x') as h:\n        eval(data)\n"

class AstRuleTests(unittest.TestCase):
    def test_inside_end_and_unbound_fix(self):
        hits = ast_rules.evaluate(SRC, {"id": "eval-in-with", "rule": {"kind": "Call", "inside": {"kind": "With", "stopBy": "end"}}})
        self.assertTrue(hits)
        neighbor = ast_rules.evaluate(SRC, {"id": "n", "rule": {"kind": "Call", "inside": {"kind": "With", "stopBy": "neighbor"}}})
        self.assertFalse(neighbor)
        with self.assertRaises(ast_rules.UnboundMetavarError):
            ast_rules.apply_fix("print($MISSING)", {})
        with self.assertRaises(ast_rules.RuleLoadError):
            ast_rules.load_rule({"rule": {"not": {"kind": "Call"}}})
        with self.assertRaises(ast_rules.RuleLoadError):
            ast_rules.load_rule({"rule": {"kind": "Call", "inside": {"kind": "With"}}})
        seq = "a = 1\nb = 2\n"
        follows = ast_rules.evaluate(seq, {"id": "f", "rule": {"kind": "Assign", "follows": {"kind": "Assign", "stopBy": "end"}}})
        precedes = ast_rules.evaluate(seq, {"id": "p", "rule": {"kind": "Assign", "precedes": {"kind": "Assign", "stopBy": "end"}}})
        self.assertTrue(follows)
        self.assertTrue(precedes)
        with self.assertRaises(ast_rules.RuleLoadError):
            ast_rules.load_rule({"rule": {"kind": "Assign", "follows": {"kind": "Assign"}}})
