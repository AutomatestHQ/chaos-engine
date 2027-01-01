"""Unit tests for ADR-SKE-001/003/005 frontmatter codemod & Zero-Local-Skill gate."""
from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from harness.runtime import skill_frontmatter_rsi_codemod as mod


class SkillFrontmatterRsiCodemodTest(unittest.TestCase):
    def test_strips_outer_quotes_and_flattens_block_scalar(self) -> None:
        raw = ">-\n  'Use for mobile terminal UX drawers;\n  4-color keys.'"
        clean = mod.sanitize_frontmatter_description(raw, negative_trigger="desktop Electron UIs")
        self.assertFalse(clean.startswith("'"))
        self.assertIn("Do not use for desktop Electron UIs", clean)
        self.assertEqual(mod.audit_description_portability(clean), [])

    def test_flags_overlong_trigger_and_utf16_overflow(self) -> None:
        bad = '"' + ("a" * 210) + '"'
        issues = mod.audit_description_portability(bad)
        self.assertIn("OUTER_QUOTE_WRAPPER", issues)
        self.assertTrue(any(i.startswith("UTF16_OVER_200:") for i in issues))
        self.assertTrue(any(i.startswith("TRIGGER_CLAUSE_OVER_57:") for i in issues))

    def test_zero_untracked_local_skills_law(self) -> None:
        enabled = {"architect", "automatest-motion-graphics", "ultracave"}
        repo_map = {"architect": "AutomatestHQ/chaos-engine:skills/architect/SKILL.md"}
        fail = mod.verify_zero_untracked_local_skills(enabled, repo_map, {"ultracave"})
        self.assertFalse(fail["zero_local_compliant"])
        self.assertEqual(fail["untracked_local_skills"], ["automatest-motion-graphics"])
        repo_map["automatest-motion-graphics"] = (
            "AutomatestHQ/automatest-brain:brand/automatest/skills/automatest-motion-graphics/SKILL.md"
        )
        ok = mod.verify_zero_untracked_local_skills(enabled, repo_map, {"ultracave"})
        self.assertTrue(ok["zero_local_compliant"])
        self.assertEqual(ok["mapped_count"], 2)


if __name__ == "__main__":
    unittest.main()
