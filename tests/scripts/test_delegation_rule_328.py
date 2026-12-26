"""Free-writer effort: high unless the receipt is mechanical."""
from __future__ import annotations
import sys
import unittest
from pathlib import Path
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402
def _load():
 path = hooks_root(ROOT) / 'delegation_gate.py'; name = 'ce_delegation_gate_328'; return load_mod(name, path)
def _free(**overrides: object) -> dict:
    payload = {"rung": "free", "effort": "low", "free": "selected", "why": "local mechanical edit", "mechanical": False, "brief_ok": True, }
    payload.update(overrides)
    return payload
class DelegationRule328Test(unittest.TestCase):
    def test_low_effort_free_receipt_requires_mechanical(self) -> None:
        gate = _load()
        rejected = gate.validate(_free(mechanical=False))
        self.assertIsInstance(rejected, str)
        self.assertIn("high", rejected)
        self.assertIsNone(gate.validate(_free(mechanical=True)))
        self.assertIsNone(gate.validate(_free(mechanical=False, effort="high")))
if __name__ == "__main__":
    unittest.main()
