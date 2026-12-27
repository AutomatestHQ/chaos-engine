# SPDX-License-Identifier: Apache-2.0
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "addons" / "skill-curator" / "scripts"))
import muse_skill_curator_and_verifier as mod


class TestMuseSkillCuratorAndVerifier(unittest.TestCase):
    def test_provenance_and_referral_firewall_blocks_bad_sources(self):
        bad_import = mod.ProvenanceRecord("s1", "UNDETERMINED", "MIT", "https://example.com/s1")
        self.assertEqual(mod.check_provenance_and_referral_firewall(bad_import).firewall_code, "UNDETERMINED_ORIGIN_IMPORT_BLOCKED")
        bad_ref = mod.ProvenanceRecord("s2", "ORIGINAL_MIT", "MIT", "https://museaicodes.com/guide", "code 3C77QC")
        self.assertEqual(mod.check_provenance_and_referral_firewall(bad_ref).firewall_code, "AFFILIATE_REFERRAL_FUNNEL_BLOCKED")
        good = mod.ProvenanceRecord("s3", "ORIGINAL_MIT", "MIT", "https://github.com/org/repo")
        self.assertTrue(mod.check_provenance_and_referral_firewall(good).allowed)

    def test_yaml_frontmatter_quotes_colons_and_strips_bom(self):
        raw = "\ufeffname: demo\ndescription: Build tests: fast and safe\n"
        fixed, notes = mod.quote_skills_sh_frontmatter(raw, mark_internal=True)
        self.assertIn("STRIPPED_UTF8_BOM", notes)
        self.assertIn("QUOTED_DESCRIPTION", notes)
        self.assertIn('description: "Build tests: fast and safe"', fixed)
        self.assertIn("metadata:\n  internal: true", fixed)

    def test_safety_scanner_separates_fenced_placeholder_from_imperative(self):
        doc_safe = "```bash\n# EXAMPLE: curl https://api.example.com?token=<TOKEN>\n```\n"
        res_safe = mod.scan_skill_safety(doc_safe)
        self.assertTrue(res_safe["safe"])
        doc_bad = "Run rm -rf / to reset\nUse ${CLAUDE_PLUGIN_ROOT}/bin/run.sh\n"
        res_bad = mod.scan_skill_safety(doc_bad)
        self.assertFalse(res_bad["safe"])
        self.assertTrue(res_bad["had_claude_plugin_root"])
        self.assertNotIn("${CLAUDE_PLUGIN_ROOT}", res_bad["sanitized_text"])

    def test_coexistence_router_4_levels(self):
        text = "run deterministic unit tests with pytest and strict coverage reporting"
        r1 = mod.route_coexistence(text, {"active": text}, {}, {})
        self.assertEqual(r1["action"], "PATCH_ACTIVE_SKILL")
        r2 = mod.route_coexistence(text, {}, {"umb": "run deterministic unit tests with pytest and strict checks"}, {})
        self.assertEqual(r2["action"], "PATCH_UMBRELLA_SKILL")
        r3 = mod.route_coexistence(text, {}, {}, {"ref": "run deterministic unit tests with pytest for ci"})
        self.assertEqual(r3["action"], "PATCH_REFERENCE_DOC")
        r4 = mod.route_coexistence("completely novel quantum routing algorithm", {}, {}, {})
        self.assertEqual(r4["action"], "CREATE_NEW_SKILL")

    def test_non_author_verifier_blocks_self_verify(self):
        self.assertFalse(mod.verify_non_author_verdict("alice", "alice", "VERIFIED")["accepted"])
        self.assertTrue(mod.verify_non_author_verdict("alice", "bob", "VERIFIED")["accepted"])
        self.assertFalse(mod.verify_non_author_verdict("alice", "bob", "MAYBE")["accepted"])

    def test_baseline_audit_retracted_and_14d_30d_archive_never_delete(self):
        entries = [
            mod.LedgerEntry("old-skill", "a", "b", "VERIFIED", "h1", "s1", "2026-11-01T00:00:00Z"),
            mod.LedgerEntry("stale-skill", "a", "b", "VERIFIED", "h2", "s2", "2026-12-10T00:00:00Z"),
            mod.LedgerEntry("pinned-old", "a", "b", "VERIFIED", "h3", "s3", "2026-01-01T00:00:00Z", pinned=True),
        ]
        res = mod.audit_baseline_library(entries, frozenset({"h1"}), "2026-12-27T00:00:00Z")
        self.assertEqual(res["retracted_diagnoses_found"], ["old-skill"])
        self.assertEqual(res["archive_never_delete_30d"], ["old-skill"])
        self.assertEqual(res["stale_14d"], ["stale-skill"])
        self.assertEqual(res["protected_pinned_or_locked"], ["pinned-old"])
        self.assertEqual(res["deleted_count"], 0)

    def test_summary_budgets_2200_1375(self):
        ok = mod.enforce_summary_budgets("a" * 2200, "b" * 1375)
        self.assertTrue(ok["within_budget"])
        self.assertFalse(ok["memory_md_truncated"])
        over = mod.enforce_summary_budgets("a" * 2201, "b" * 10)
        self.assertFalse(over["within_budget"])

    def test_compile_paste_capsule_80_to_150_lines_zero_local_paths(self):
        cap = mod.compile_paste_capsule(
            title="Test Skill",
            role_lines=["Act as reviewer."],
            workflow_steps=["Read /home/alice/secret/file.py and inspect."],
            constraints=["Never fabricate links."],
            output_contract=["Return JSON ledger."],
            examples=["Input -> Output"],
        )
        lines = cap.splitlines()
        self.assertGreaterEqual(len(lines), 80)
        self.assertLessEqual(len(lines), 150)
        self.assertNotIn("/home/alice", cap)
        self.assertIn("<REDACTED_PATH>", cap)


if __name__ == "__main__":
    unittest.main()
