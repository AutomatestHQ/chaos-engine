"""Wave 1B (#893 W1, #879 portability, PR #896 supersession) regression tests."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Wave1BSkillsConflictsTests(unittest.TestCase):
    def test_independent_companion_toggles_in_tool_and_lifecycle(self) -> None:
        tool = _load("wave1b_tool", HARNESS / "tool.py")
        lifecycle = _load("wave1b_lifecycle", HARNESS / "hooks" / "lifecycle.py")

        self.assertEqual(frozenset({"radio_silence"}), tool.stopped_companions("stop radio silence"))
        self.assertEqual(frozenset({"radio_silence"}), tool.stopped_companions("verbose mode"))
        self.assertEqual(frozenset({"caveman"}), tool.stopped_companions("--without-caveman"))
        self.assertEqual(frozenset({"ponytail"}), tool.stopped_companions("--without-ponytail"))
        self.assertEqual(frozenset({"caveman", "ponytail", "radio_silence"}), tool.stopped_companions("normal mode"))
        self.assertEqual(frozenset(), tool.stopped_companions("unrelated status text"))

        self.assertIn("companions/style-card.md", tool.entry_files("stop radio silence"))
        self.assertEqual(tool.CORE_ENTRY_FILES, tool.entry_files("normal mode"))

        bundle_default = tool.entry_bundle(ROOT)
        self.assertIn("<!-- companions/radio-silence.md -->", bundle_default)
        bundle_verbose = tool.entry_bundle(ROOT, "verbose mode")
        self.assertIn("<!-- companions/caveman-ultra.md -->", bundle_verbose)
        self.assertIn("<!-- companions/ponytail-ultra.md -->", bundle_verbose)
        self.assertNotIn("<!-- companions/radio-silence.md -->", bundle_verbose)
        bundle_rs_only = tool.entry_bundle(ROOT, "stop caveman stop ponytail")
        self.assertIn("<!-- companions/radio-silence.md -->", bundle_rs_only)
        self.assertNotIn("caveman=ultra. ponytail=ultra.", bundle_rs_only)

        for phrase, expected in (
            ("stop radio silence", frozenset({"radio_silence"})),
            ("verbose mode", frozenset({"radio_silence"})),
            ("stop caveman", frozenset({"caveman"})),
            ("stop ponytail", frozenset({"ponytail"})),
            ("normal mode", frozenset({"caveman", "ponytail", "radio_silence"})),
            ("", frozenset()),
        ):
            self.assertEqual(expected, lifecycle.stopped_companion_names(phrase), phrase)

        pillars_block = lifecycle._essential_pillars_block(frozenset({"radio_silence"}), project=ROOT)
        self.assertIn("caveman=ultra", pillars_block)
        self.assertIn("ponytail=ultra", pillars_block)
        self.assertNotIn("radio silence", pillars_block)
        all_stopped = lifecycle._essential_pillars_block(frozenset({"caveman", "ponytail", "radio_silence"}), project=ROOT)
        self.assertFalse(all_stopped.startswith("\n"))

    def test_micro_brief_budget_boundaries_and_invalid_inputs(self) -> None:
        cb = _load("wave1b_cb", HARNESS / "runtime" / "context_budget.py")
        self.assertEqual(65536, cb.DEFAULT_MICRO_BRIEF_CONTEXT)
        self.assertEqual(2, cb.MICRO_BRIEF_MAX_FILES)

        default_res = cb.micro_brief_budget()
        self.assertEqual({"context_budget": 65536, "max_files": 2, "max_verify_commands": 1}, default_res)

        custom_res = cb.micro_brief_budget(131072)
        self.assertEqual(131072, custom_res["context_budget"])
        self.assertEqual(2, custom_res["max_files"])

        # Boundary and invalid types fall back safely to DEFAULT_MICRO_BRIEF_CONTEXT.
        for bad in (None, False, True, 0, -1, "65536"):
            res = cb.micro_brief_budget(bad)  # type: ignore[arg-type]
            self.assertEqual(65536, res["context_budget"], repr(bad))

    def test_pr896_architect_card_and_wave1b_budgets(self) -> None:
        architect = (HARNESS / "skills" / "architect" / "SKILL.md").read_text(encoding="utf-8")
        card = HARNESS / "skills" / "architect" / "references" / "deep-gap-conflict-wave-reasoning.md"
        self.assertTrue(card.is_file())
        self.assertIn("references/deep-gap-conflict-wave-reasoning.md", architect)

        idx = json.loads((HARNESS / "manifests" / "harness-index.json").read_text(encoding="utf-8"))
        ref_paths = {r["path"] for r in (idx.get("references") or [])}
        self.assertIn("skills/architect/references/deep-gap-conflict-wave-reasoning.md", ref_paths)

        # assert-justified: identity.md SHA-256 lock + contract-pinned router floor is under 8000 B (down from 8796 B).
        always = json.loads((HARNESS / "manifests" / "always-loaded-budget.json").read_text(encoding="utf-8"))
        self.assertLess(always["bytes"], 8000)


if __name__ == "__main__":
    unittest.main()
