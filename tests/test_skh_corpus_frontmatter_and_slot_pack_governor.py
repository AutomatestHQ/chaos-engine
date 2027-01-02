#!/usr/bin/env python3
"""Unit tests for Wave SKH 67/100 catalog packing & ADR-SKE frontmatter governor (#1601)."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
from skh_corpus_frontmatter_and_slot_pack_governor import (  # noqa: E402
    L1_BUDGET_BYTES,
    MAX_REF_BYTES,
    TARGET_CATALOG_SLOTS,
    audit_skill_frontmatter,
    compute_slot_plan,
    normalize_description,
)


class SkhCorpusGovernorTests(unittest.TestCase):
    def test_slot_reclamation_reaches_67_of_100(self) -> None:
        plan = compute_slot_plan(100, abba_recall_drop=0.01)
        self.assertEqual(plan["deleted_disabled"], 5)
        self.assertEqual(plan["folded_subskills"], 31)
        self.assertEqual(plan["added_slots"], 3)
        self.assertEqual(plan["target_slots"], TARGET_CATALOG_SLOTS)
        self.assertEqual(plan["free_slots"], 33)
        self.assertTrue(plan["within_ratchet"])
        self.assertFalse(plan["revisit_standalone"])
        self.assertTrue(compute_slot_plan(100, abba_recall_drop=0.04)["revisit_standalone"])

        with self.assertRaises(ValueError):
            compute_slot_plan(100, abba_recall_drop=math.nan)
        with self.assertRaises(ValueError):
            compute_slot_plan(True)  # type: ignore[arg-type]

    def test_frontmatter_detects_quotes_block_scalars_dmi_ref_and_zip_bloat(self) -> None:
        bad = audit_skill_frontmatter(
            slug="sealed-release-cicd",
            raw_description='>- "A passive noun phrase without early verb."',
            has_author_metadata=False,
            has_tags_metadata=False,
            zip_entry_count=92,
            has_nested_ancestor_skill_md=True,
            uses_claude_only_dmi=True,
            l1_bytes=L1_BUDGET_BYTES + 1,
            high_cosine_collision=True,
            max_ref_bytes=MAX_REF_BYTES + 1,
        )
        self.assertFalse(bad["ok"])
        for code in (
            "SKH_FM_BLOCK_SCALAR",
            "SKH_FM_OUTER_QUOTES",
            "SKH_FM_LATE_TRIGGER_VERB",
            "SKH_FM_MISSING_METADATA",
            "SKH_ZIP_OVER_88",
            "SKH_REF_OVER_51200",
            "SKH_NESTED_ANCESTOR_WRAPPER",
            "SKH_CLAUDE_ONLY_DMI",
            "SKH_L1_BUDGET_EXCEEDED",
            "SKH_FM_MISSING_NEGATIVE_TRIGGER",
        ):
            self.assertIn(code, bad["issues"])

        good = audit_skill_frontmatter(
            slug="github-backlog-groomer",
            raw_description="Audit and groom open GitHub issues statically without running tests. Do not use for opening PRs.",
            has_author_metadata=True,
            has_tags_metadata=True,
            zip_entry_count=12,
            high_cosine_collision=True,
            max_ref_bytes=24_000,
        )
        self.assertTrue(good["ok"], good)
        self.assertEqual(normalize_description("|- 'Run  checks\nnow'"), "Run checks now")
        self.assertEqual(normalize_description(">+ Use when auditing."), "Use when auditing.")

        # R1 P2 #11: >+ / |+ / multiline plain scalars flagged as SKH_FM_BLOCK_SCALAR
        for raw_bad in (">+ Use when auditing.", "|+ Use when auditing.", "Use when auditing\nsecond line."):
            res = audit_skill_frontmatter(
                slug="s",
                raw_description=raw_bad,
                has_author_metadata=True,
                has_tags_metadata=True,
            )
            self.assertFalse(res["ok"], raw_bad)
            self.assertIn("SKH_FM_BLOCK_SCALAR", res["issues"], raw_bad)

        with self.assertRaises(ValueError):
            audit_skill_frontmatter(
                slug="bad\x00slug",
                raw_description="Run checks.",
                has_author_metadata=True,
                has_tags_metadata=True,
            )
        with self.assertRaises(ValueError):
            audit_skill_frontmatter(
                slug="s",
                raw_description="Run checks.",
                has_author_metadata=True,
                has_tags_metadata=True,
                zip_entry_count=True,  # type: ignore[arg-type]
            )


if __name__ == "__main__":
    unittest.main()
