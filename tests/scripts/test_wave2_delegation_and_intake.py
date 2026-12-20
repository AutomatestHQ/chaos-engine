"""Delegation receipt validation: a free writer needs a brief."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402

def _load():
    path = hooks_root(ROOT) / "delegation_gate.py"
    name = "ce_delegation_gate_wave2"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

def _free(**overrides: object) -> dict:
    payload = {"rung": "free", "effort": "high", "free": "selected", "why": "reachable free model", "brief_ok": True, }
    payload.update(overrides)
    return payload

class Wave2DelegationIntakeTest(unittest.TestCase):
    def test_free_receipt_without_a_brief_is_rejected(self) -> None:
        gate = _load()
        missing = gate.validate(_free(brief_ok=False))
        self.assertIsInstance(missing, str)
        self.assertIn("brief", missing)
        self.assertIsNone(gate.validate(_free()))

if __name__ == "__main__":
    unittest.main()
