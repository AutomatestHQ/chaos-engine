"""Unit tests for clean-room SkillEvaluator core (SKE-CE-E1)."""
from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from harness.runtime import skill_evaluator_cleanroom as ske


class SkillEvaluatorCleanroomTest(unittest.TestCase):
    def test_spdx_and_egress_firewall(self) -> None:
        ok = ske.check_spdx_and_egress(
            [{"name": "skill-spector", "spdx": "Apache-2.0"}],
            ["http://127.0.0.1:18080/health", "http://localhost:18083/eval"],
        )
        self.assertEqual(ok, [])
        bad = ske.check_spdx_and_egress(
            [{"name": "semgrep", "spdx": "LGPL-2.1"}, {"name": "psycopg", "spdx": "LGPL-3.0-only"}],
            ["https://integrate.api.nvidia.com/v1"],
        )
        self.assertEqual(len(bad), 5)
        # R1 P0: missing SPDX fails closed; hyphenated npx-skills-add blocked; CRLF smuggling blocked; IPv6/query allowed
        self.assertEqual(
            ske.check_spdx_and_egress(
                [{"name": "skill-spector", "spdx": "Apache-2.0"}],
                ["http://[::1]:18080/health", "HTTP://127.0.0.1:18080?x=1"],
            ),
            [],
        )
        smug = ske.check_spdx_and_egress(
            [{"name": "npx-skills-add", "spdx": None}],  # type: ignore[dict-item]
            ["http://127.0.0.1:18080/ok\r\nHost: evil.com", "http://user@127.0.0.1:18080/ok", "http://[::1"],
        )
        self.assertTrue(any(v.startswith("BLOCKED_SOURCE:") for v in smug))
        self.assertTrue(any(v.startswith("MISSING_SPDX:") for v in smug))
        self.assertEqual(sum(1 for v in smug if v.startswith("EGRESS_BLOCKED:")), 3)

    def test_strict_unique_yaml_parser_rejects_duplicate_keys(self) -> None:
        md = "---\nname: demo\nname: spoof\ndescription: \"Quoted desc\"\n---\nBody\n"
        parsed = ske.parse_frontmatter_strict(md)
        self.assertIn("DUPLICATE_YAML_KEY:name", parsed.errors)
        self.assertIn("OUTER_QUOTED_VALUE:description", parsed.warnings)

    def test_zero_width_and_unbounded_retry(self) -> None:
        md = "---\nname: bad\ndescription: Trigger text here\n---\n\u200bwhile True:\n  pass\n"
        parsed = ske.parse_frontmatter_strict(md)
        self.assertIn("ZERO_WIDTH_SMUGGLING", parsed.errors)
        self.assertIn("UNBOUNDED_RETRY_PATTERN", parsed.warnings)

    def test_tier1_4d_scorer(self) -> None:
        md = "---\nname: good-skill\ndescription: Use when validating local skill bundles cleanly.\n---\nClean body\n"
        parsed = ske.parse_frontmatter_strict(md)
        res = ske.score_tier1(parsed)
        self.assertTrue(res["pass"])
        self.assertGreaterEqual(res["score"], 90.0)

    def test_15_host_harness_check_strict_exit_codes(self) -> None:
        md = "---\nname: ok\ndescription: Short trigger.\n---\nBody\n"
        parsed = ske.parse_frontmatter_strict(md)
        clean = ske.harness_check_15(parsed, strict_harness=True)
        self.assertEqual(len(clean["hosts"]), 15)
        self.assertEqual(clean["exit_code"], 0)
        deg = ske.harness_check_15(parsed, skill_count=74, strict_harness=True)
        self.assertEqual(deg["exit_code"], 2)
        self.assertEqual(deg["hosts"]["copilot-cli"], "degraded")
        drop = ske.harness_check_15(parsed, zip_entries=1374, strict_harness=True)
        self.assertEqual(drop["exit_code"], 1)
        self.assertEqual(drop["hosts"]["gemini-app-zip"], "not_loaded")

    def test_nested_collision_and_dmi_ignored(self) -> None:
        md = "---\nname: ok\ndescription: Short trigger.\n---\nBody\n"
        parsed = ske.parse_frontmatter_strict(md)
        res = ske.harness_check_15(parsed, nested_collision=True, dmi_ignored=True)
        self.assertIn("NESTED_SKILL_COLLISION", res["flags"])
        self.assertIn("DMI_IGNORED", res["flags"])
        self.assertEqual(res["exit_code"], 2)

    def test_fourgram_jaccard_overlap(self) -> None:
        a = "one two three four five six"
        b = "one two three four seven eight"
        self.assertGreater(ske.fourgram_jaccard(a, b), 0.1)
        self.assertEqual(ske.fourgram_jaccard(a, "alpha beta gamma delta"), 0.0)

    def test_hesterberg_abba_and_ce_epoch(self) -> None:
        ci = ske.hesterberg_paired_bootstrap_ci([0.2, 0.3, 0.25, 0.35, 0.28])
        self.assertGreater(ci["ci_low"], 0.1)
        self.assertGreater(ci["ci_high"], ci["ci_low"])
        self.assertTrue(ske.abba_order_bias_ok([0.80, 0.82], [0.78, 0.79]))
        self.assertFalse(ske.abba_order_bias_ok([0.90, 0.92], [0.60, 0.62]))
        ev = [{"efficiency_tokens": 120, "text": "CE-EPOCH-42 ok"}]
        self.assertTrue(ske.verify_ce_epoch_survival(ev, "CE-EPOCH-42"))
        self.assertFalse(ske.verify_ce_epoch_survival(ev, "CE-EPOCH-99"))
        self.assertFalse(ske.verify_ce_epoch_survival(ev, ""))
        self.assertFalse(ske.verify_ce_epoch_survival([{"efficiency_tokens": True, "text": "CE-EPOCH-42"}], "CE-EPOCH-42"))
        # R1 P1/P2: CRLF frontmatter, zero-width before frontmatter, consistent Hermes first-clause check, CLI eval-cleanroom
        crlf_parsed = ske.parse_frontmatter_strict("---\r\nname: ok\r\ndescription: Short trigger. (Do not use for unrelated flows).\r\n---\r\nBody\r\n")
        self.assertEqual(crlf_parsed.errors, [])
        self.assertEqual(ske.harness_check_15(crlf_parsed, strict_harness=True)["exit_code"], 0)
        zw_no_fm = ske.parse_frontmatter_strict("\u200bno frontmatter")
        self.assertIn("ZERO_WIDTH_SMUGGLING", zw_no_fm.errors)
        import tempfile
        from harness.runtime import skill_forge
        with tempfile.TemporaryDirectory() as td:
            sf = pathlib.Path(td) / "SKILL.md"
            sf.write_text("---\nname: demo-skill\ndescription: Audit local skill bundles cleanly; enforce strict caps.\n---\nClean body\n", encoding="utf-8")
            self.assertEqual(skill_forge.main(["eval-cleanroom", str(sf), "--strict"]), 0)
            sym = pathlib.Path(td) / "sym.md"
            sym.symlink_to(sf)
            self.assertEqual(skill_forge.main(["eval-cleanroom", str(sym), "--strict"]), 1)
            qf = pathlib.Path(td) / "quoted.md"
            qf.write_text('---\nname: quoted-skill\ndescription: "Short trigger."\n---\nBody\n', encoding="utf-8")
            self.assertEqual(skill_forge.main(["eval-cleanroom", str(qf), "--strict"]), 1)
            bf = pathlib.Path(td) / "block.md"
            bf.write_text("---\nname: block-skill\ndescription: >-\n  " + ("a" * 220) + "\n---\nBody\n", encoding="utf-8")
            self.assertEqual(skill_forge.main(["eval-cleanroom", str(bf), "--strict"]), 1)


if __name__ == "__main__":
    unittest.main()
