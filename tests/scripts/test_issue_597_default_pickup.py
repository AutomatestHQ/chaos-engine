"""Issue #597: delegates pick up AutomatestHQ/chaos-engine by default."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DISPATCH = ROOT / "harness" / "skills" / "local-agency" / "scripts" / "dispatch.py"
POLICY = ROOT / "harness" / "references" / "workflows" / "02-delegation.md"


def _load_dispatch():
    spec = importlib.util.spec_from_file_location("ce_dispatch_597", DISPATCH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class DefaultPickup597Test(unittest.TestCase):
    def test_default_repo_constant(self) -> None:
        mod = _load_dispatch()
        self.assertEqual(mod.DEFAULT_DELEGATE_REPO, "AutomatestHQ/chaos-engine")

    def test_explicit_project_wins(self) -> None:
        mod = _load_dispatch()
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp).resolve()
            self.assertEqual(mod.default_delegate_project(other), other)

    def test_policy_names_default_pickup_beside_quota(self) -> None:
        text = POLICY.read_text(encoding="utf-8")
        self.assertIn("Quota-exhaustion failover", text)
        self.assertIn("Default pickup", text)
        self.assertIn("`AutomatestHQ/chaos-engine`", text)
        quota_at = text.index("Quota-exhaustion failover")
        pickup_at = text.index("Default pickup")
        self.assertLess(quota_at, pickup_at)


if __name__ == "__main__":
    unittest.main()
