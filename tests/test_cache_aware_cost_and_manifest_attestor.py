import math
import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "addons" / "release-shield" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import cache_aware_cost_and_manifest_attestor as m


class TestCacheAwareCostAndManifestAttestor(unittest.TestCase):
    def test_baseline(self):
        c = m.estimate_cache_aware_analyzer_cost(5, 10000, 1000, 500)
        self.assertEqual(c["basis"], "modeled")
        self.assertLess(c["warm_usd"], c["cold_usd"])

        a = m.attest_and_verify_manifest({"b": 2, "a": 1}, "k")
        v = m.attest_and_verify_manifest({"a": 1, "b": 2}, "k", a["digest"], "p1", ("p1",))
        self.assertTrue(v["integrity_ok"])
        self.assertTrue(v["authenticated_pinned"])

        bad = m.attest_and_verify_manifest({"a": 1}, "k", a["digest"], "p1", ("p2",))
        self.assertFalse(bad["integrity_ok"])
        self.assertFalse(bad["authenticated_pinned"])

        notices = m.build_sarif_completeness_notice(["d"])
        self.assertEqual(notices[0]["ruleId"], "RELEASE-SHIELD-INCOMPLETE")
        self.assertEqual(notices[0]["level"], "warning")
        self.assertEqual(notices[0]["message"]["text"], "d")

    def test_cost_zero_turns_and_validation(self):
        zero = m.estimate_cache_aware_analyzer_cost(0, 10000, 1000, 500)
        self.assertEqual(
            zero,
            {"basis": "modeled", "cold_usd": 0.0, "warm_usd": 0.0, "output_usd": 0.0},
        )

        one = m.estimate_cache_aware_analyzer_cost(1, 10000, 1000, 500)
        self.assertEqual(one["cold_usd"], one["warm_usd"])

        bad_calls = [
            lambda: m.estimate_cache_aware_analyzer_cost(-1, 10, 10, 10),
            lambda: m.estimate_cache_aware_analyzer_cost(True, 10, 10, 10),
            lambda: m.estimate_cache_aware_analyzer_cost(1.5, 10, 10, 10),
            lambda: m.estimate_cache_aware_analyzer_cost(1, -1, 10, 10),
            lambda: m.estimate_cache_aware_analyzer_cost(1, False, 10, 10),
            lambda: m.estimate_cache_aware_analyzer_cost(1, math.nan, 10, 10),
            lambda: m.estimate_cache_aware_analyzer_cost(1, math.inf, 10, 10),
            lambda: m.estimate_cache_aware_analyzer_cost(1, 10, 10, 10, cache_discount=-0.01),
            lambda: m.estimate_cache_aware_analyzer_cost(1, 10, 10, 10, cache_discount=1.01),
            lambda: m.estimate_cache_aware_analyzer_cost(1, 10, 10, 10, compaction_ratio=1.5),
            lambda: m.estimate_cache_aware_analyzer_cost(1, 10, 10, 10, compaction_ratio=True),
        ]
        for call in bad_calls:
            with self.assertRaises(ValueError):
                call()

    def test_attestation_hardening(self):
        with self.assertRaises(ValueError):
            m.attest_and_verify_manifest({"a": 1}, "")
        with self.assertRaises(ValueError):
            m.attest_and_verify_manifest({"a": 1}, None)
        with self.assertRaises(ValueError):
            m.attest_and_verify_manifest({"a": math.nan}, "k")
        with self.assertRaises(ValueError):
            m.attest_and_verify_manifest({"a": 1}, "k", pinned_key_id="p", trusted_pins="p1")
        with self.assertRaises(ValueError):
            m.attest_and_verify_manifest({"a": 1}, "k", pinned_key_id="p", trusted_pins=b"p1")

        # Non-str expected_digest fails closed instead of raising TypeError
        non_str_digest = m.attest_and_verify_manifest({"a": 1}, "k", expected_digest=12345)
        self.assertFalse(non_str_digest["integrity_ok"])
        self.assertFalse(non_str_digest["authenticated_pinned"])

        # Valid integrity without matching pin keeps flags separated
        valid = m.attest_and_verify_manifest({"a": 1}, "k")
        unpinned = m.attest_and_verify_manifest(
            {"a": 1}, "k", valid["digest"], "p1", ("p2",)
        )
        self.assertTrue(unpinned["integrity_ok"])
        self.assertFalse(unpinned["authenticated_pinned"])


if __name__ == "__main__":
    unittest.main()
