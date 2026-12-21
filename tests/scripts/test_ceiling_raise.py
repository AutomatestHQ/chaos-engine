"""Canonical ceiling-raise suite: #8032 R3 plus the #469 backward-compatible CLI.

The #8032 assertions live in ``test_ceiling_raise_8032.py``; this module keeps
the stable ``test_ceiling_raise`` entry point used by the gate command and
proves the added ``--failed-log`` flag left ``--base`` unchanged.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci" / "ceiling_raise.py"

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"{path} could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

_MOD = _load("ceiling_raise_8032_suite", ROOT / "scripts" / "ci" / "ceiling_raise.py")

class TestCeilingRaise(unittest.TestCase):
    """#8032 R3 + #469 CLI regression on the stable test_ceiling_raise entry point."""

    def test_always_loaded_and_decision_scores(self):
        base_b = '{"bytes": 100, "tolerance_pct": 5, "shrink_ratchet_pct": 10}'
        self.assertEqual([], _MOD.findings("always-loaded-budget.json", base_b, '{"bytes": 120, "tolerance_pct": 5, "shrink_ratchet_pct": 10}'))
        self.assertEqual([], _MOD.findings("always-loaded-budget.json", base_b, '{"bytes": 80, "tolerance_pct": 4, "shrink_ratchet_pct": 10}'))
        base_s = '{"scores": {"correctness": 4.0, "protective_fixtures": 4.0}, "tolerance": 0}'
        lines = _MOD.findings("docs/evidence/decision-quality-score.baseline.json", base_s, '{"scores": {"correctness": 1.0}, "tolerance": 1}')
        for msg in ("scores.correctness 4 -> 1", "scores.protective_fixtures removed", "tolerance 0 -> 1"):
            self.assertIn(f"docs/evidence/decision-quality-score.baseline.json: {msg}", lines)
        self.assertEqual([], _MOD.findings("docs/evidence/decision-quality-score.baseline.json", base_s, '{"scores": {"correctness": 5.0, "protective_fixtures": 4.0}, "tolerance": 0}'))
        self.assertEqual([], _MOD.findings("README.md", "1", "2"))

    def test_base_cli_still_passes_an_unchanged_ceiling(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative in ("always-loaded-budget.json", "docs/evidence/decision-quality-score.baseline.json", ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('{"scores": {}, "tolerance": 0}', encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"], cwd=root, check=True, )
            completed = subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), "--base", "HEAD"], capture_output=True, text=True, check=False, )
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("ceiling ratchet: pass", completed.stdout)

if __name__ == "__main__":
    unittest.main()
