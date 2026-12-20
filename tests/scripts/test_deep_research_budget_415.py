"""#415 deep-research per-track budget, slow breadth, and report stub."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root, references_root  # noqa: E402

def load_init():
    path = runtime_root(ROOT) / "deep_research.py"
    spec = importlib.util.spec_from_file_location("ce_deep_research_415", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    if spec.loader is None:
        raise ImportError(f"unable to load {path}")
    spec.loader.exec_module(module)
    return module

class DeepResearchBudget415Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_init()

    def test_reference_states_budget_stall_followup_and_single_fact(self):
        text = (references_root(ROOT) / "deep-research.md").read_text(encoding="utf-8")
        self.assertIn("Not for single-fact lookups", text)
        self.assertIn("defaulting to 10", text)
        self.assertIn("findings plus its gaps and stops", text)
        self.assertIn("cancelled as a gap", text)
        self.assertIn("at most one", text)
        self.assertIn("follow-up pass", text)
        self.assertIn("0-2", text)
        self.assertIn("at most 3", text)
        self.assertIn("serial tracks", text)
        self.assertIn("verify phase stays mandatory", text)
        self.assertNotIn("high-stakes", text)

    def test_init_writes_budget_breadth_and_report_stub(self):
        init = self.mod.init
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "run"
            run = init("how do two sources disagree", out, 4)
            self.assertEqual(10, run["budget"])
            self.assertEqual(4, run["breadth"])
            self.assertEqual(["plan", "research", "verify", "report"], run["phases"])
            plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual(10, plan["budget"])
            self.assertEqual(4, plan["breadth"])
            stored = json.loads((out / "run.json").read_text(encoding="utf-8"))
            self.assertEqual(plan, stored["plan"])
            report = (out / "report.md").read_text(encoding="utf-8")
            opening, _, _tail = report.partition("\n\n")
            sentences = [line for line in opening.splitlines() if line.endswith(".")]
            self.assertEqual(2, len(sentences))
            self.assertTrue(report.endswith("## Unresolved\n"))

    def test_breadth_outside_range_falls_back_and_slow_caps_at_three(self):
        init = self.mod.init
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            wide = init("q", root / "wide", 9)
            narrow = init("q", root / "narrow", 1)
            self.assertEqual(4, wide["breadth"])
            self.assertEqual(4, narrow["breadth"])
            capped = init("q", root / "slow", 6, slow=True)
            kept = init("q", root / "slow-small", 2, True)
            self.assertEqual(3, capped["breadth"])
            self.assertEqual(3, capped["plan"]["breadth"])
            self.assertEqual(2, kept["breadth"])
            self.assertTrue(capped["slow"])

    def test_current_positional_call_still_accepted(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "run"
            run = self.mod.init("token skills", out, 4)
            self.assertEqual("token skills", run["query"])
            self.assertFalse(run["slow"])
            self.assertTrue((out / "run.json").is_file())
