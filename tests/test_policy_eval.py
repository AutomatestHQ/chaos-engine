"""Default-deny policy eval, forbid wins, residual reverify (#1191)."""
from __future__ import annotations
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.policy_eval import Decision, evaluate, evaluate_partial, validate_schema

POL = [
    {"id": "allow-tmp", "effect": "permit", "when": {"resource.within_workspace_tmp": True}},
    {"id": "deny-out", "effect": "forbid", "when": {"resource.ResolvesOutsideWorkspace": True}},
    {"id": "deny-force", "effect": "forbid", "when": {"action.has_force_push": True}},
]

class PolicyTests(unittest.TestCase):
    def test_default_deny_forbid_and_residual(self):
        self.assertEqual(evaluate({}, {}, {}, {}, []).decision, Decision.DENY)
        allow = evaluate({}, {}, {"within_workspace_tmp": True}, {}, POL)
        self.assertEqual(allow.decision, Decision.ALLOW)
        deny = evaluate({}, {"has_force_push": True}, {"within_workspace_tmp": True}, {}, POL)
        self.assertEqual(deny.decision, Decision.DENY)
        residual = evaluate_partial({}, {}, {}, {}, POL)
        self.assertEqual(residual.decision, Decision.RESIDUAL)
        self.assertEqual(validate_schema([{"effect": "permit"}])[0][1], "missing id")
