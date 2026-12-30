"""Unit tests for mechanical_done_gate_governor (Wave SKY, Slot 01/10: SKY-CE-E1)."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "mechanical_done_gate_governor.py"
SPEC = importlib.util.spec_from_file_location("mechanical_done_gate_governor", MOD_PATH)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MOD
SPEC.loader.exec_module(MOD)


class TestMechanicalDoneGateGovernor(unittest.TestCase):
    def test_spdx_and_cloud_firewall(self) -> None:
        ok = MOD.check_skylos_spdx_and_cloud_firewall("Apache-2.0", copied_lines=0, config_text="local=true")
        self.assertTrue(ok["allowed"])
        self.assertEqual(ok["violations"], [])

        bad = MOD.check_skylos_spdx_and_cloud_firewall(
            "AGPL-3.0",
            copied_lines=5,
            config_text="SKYLOS_API_KEY=xyz https://api.skylos.dev",
            scan_paths=(".skylos/cache/secrets.json",),
        )
        self.assertFalse(bad["allowed"])
        joined = "|".join(bad["violations"])
        self.assertIn("BLOCKED_COPYLEFT_SPDX", joined)
        self.assertIn("NONZERO_COPIED_LINES", joined)
        self.assertIn("CLOUD_EGRESS_BLOCKED:api.skylos.dev", joined)
        self.assertIn("CLOUD_EGRESS_BLOCKED:SKYLOS_API_KEY", joined)
        self.assertIn("SELF_CACHE_CONTAMINATION", joined)
        bad_ci = MOD.check_skylos_spdx_and_cloud_firewall(
            "Apache-2.0",
            config_text="host=app.skylos.dev",
            scan_paths=(".Skylos//Cache/x.json",),
        )
        self.assertFalse(bad_ci["allowed"])
        self.assertIn("CLOUD_EGRESS_BLOCKED:skylos.dev", bad_ci["violations"])
        self.assertIn("SELF_CACHE_CONTAMINATION:.Skylos/Cache/x.json", bad_ci["violations"])

    def test_assertion_strength_lattice(self) -> None:
        self.assertEqual(MOD.classify_assertion_strength("assert total == 90.0"), (6, "EXACT_EQUALITY"))
        self.assertEqual(MOD.classify_assertion_strength("assert total == pytest.approx(90.0)"), (5, "TIGHT_APPROX"))
        self.assertEqual(MOD.classify_assertion_strength("assert 80.0 <= total <= 100.0"), (4, "BOUNDED_RANGE"))
        self.assertEqual(MOD.classify_assertion_strength("assert total > 0"), (3, "DIRECTIONAL_INEQUALITY"))
        self.assertEqual(MOD.classify_assertion_strength("assert 'ok' in res"), (2, "MEMBERSHIP_OR_TYPE"))
        self.assertEqual(MOD.classify_assertion_strength("assert total is not None"), (1, "WEAK_TRUTHINESS_OR_NON_NONE"))
        self.assertEqual(MOD.classify_assertion_strength("assert True"), (0, "VACUOUS_CONSTANT"))
        self.assertEqual(MOD.classify_assertion_strength("assert (total > 0) == True"), (3, "DIRECTIONAL_INEQUALITY"))
        self.assertEqual(MOD.classify_assertion_strength("assert total > 0 == True"), (3, "DIRECTIONAL_INEQUALITY"))
        self.assertEqual(MOD.classify_assertion_strength("assert x > 0 and x < 100"), (4, "BOUNDED_RANGE"))
        self.assertEqual(MOD.classify_assertion_strength("assert x > 0 and y < 100"), (3, "DIRECTIONAL_INEQUALITY"))
        self.assertEqual(MOD.classify_assertion_strength("assert 0 < x > -1"), (3, "DIRECTIONAL_INEQUALITY"))
        self.assertEqual(MOD.classify_assertion_strength("assert total > 0 and 1 == 1"), (3, "DIRECTIONAL_INEQUALITY"))
        self.assertEqual(MOD.classify_assertion_strength("assert (total > 0) == (not False)"), (3, "DIRECTIONAL_INEQUALITY"))
        self.assertEqual(MOD.classify_assertion_strength("assert total == pytest.approx(90.0) == 90.0"), (5, "TIGHT_APPROX"))
        with self.assertRaises(ValueError):
            MOD.classify_assertion_strength("True\nx = 1")

    def test_audit_test_suite_diff_catches_weakening_delete_skip_empty_and_allows_rename(self) -> None:
        base_py = (
            "def test_discount():\n"
            "    assert total == 90.0\n"
            "def test_move_me():\n"
            "    assert 1 + 1 == 2\n"
            "def test_delete_me():\n"
            "    assert 'x' == 'x'\n"
            "def test_skip_me():\n"
            "    assert 2 == 2\n"
        )
        head_py = (
            "def test_discount():\n"
            "    assert total > 0\n"
            "def test_moved_name():\n"
            "    assert 1 + 1 == 2\n"
            "import pytest\n"
            "@pytest.mark.skip(reason='flaky')\n"
            "def test_skip_me():\n"
            "    assert 2 == 2\n"
            "def test_empty():\n"
            "    x = 1\n"
        )
        res = MOD.audit_test_suite_diff(base_py, head_py)
        self.assertFalse(res["passed"])
        self.assertEqual(res["deleted"], ["test_delete_me"])
        self.assertEqual(res["renamed"], [{"from": "test_move_me", "to": "test_moved_name"}])
        self.assertEqual(res["newly_skipped"], ["test_skip_me"])
        self.assertEqual(res["empty_assert_tests"], ["test_empty"])
        self.assertEqual(
            res["weakened_assertions"],
            [{"test": "test_discount", "base_max_strength": 6, "head_max_strength": 3}],
        )
        # Multi-assert weakening, duplicate-body deletion vs rename, multi-class collision, body skip
        base_multi = (
            "class TestA:\n"
            "    def test_ok(self):\n"
            "        assert a == 1\n"
            "        assert b == 2\n"
            "class TestB:\n"
            "    def test_ok(self):\n"
            "        assert c == 3\n"
            "def test_dup1():\n"
            "    assert 1 == 1\n"
            "def test_dup2():\n"
            "    assert 1 == 1\n"
            "def test_body_skip():\n"
            "    assert 2 == 2\n"
        )
        head_multi = (
            "class TestA:\n"
            "    def test_ok(self):\n"
            "        assert a == 1\n"
            "        assert b > 0\n"
            "def test_dup1():\n"
            "    assert 1 == 1\n"
            "def test_body_skip():\n"
            "    pytest.skip('nope')\n"
            "    assert 2 == 2\n"
        )
        res_m = MOD.audit_test_suite_diff(base_multi, head_multi)
        self.assertFalse(res_m["passed"])
        self.assertIn("TestB.test_ok", res_m["deleted"])
        self.assertIn("test_dup2", res_m["deleted"])
        self.assertEqual(res_m["renamed"], [])
        self.assertIn("test_body_skip", res_m["newly_skipped"])
        self.assertEqual(res_m["weakened_assertions"][0]["test"], "TestA.test_ok")
        # Class-level skip, module pytestmark skip, Tier 1->0 weakening, dead if False branch
        cls_skip = MOD.audit_test_suite_diff(
            "class TestS:\n    def test_t(self):\n        assert x == 1\n",
            "import unittest\n@unittest.skip('flaky')\nclass TestS:\n    def test_t(self):\n        assert x == 1\n",
        )
        self.assertFalse(cls_skip["passed"])
        self.assertEqual(cls_skip["newly_skipped"], ["TestS.test_t"])
        mod_skip = MOD.audit_test_suite_diff(
            "def test_m():\n    assert x == 1\n",
            "import pytest\npytestmark = pytest.mark.skip('all')\ndef test_m():\n    assert x == 1\n",
        )
        self.assertFalse(mod_skip["passed"])
        self.assertEqual(mod_skip["newly_skipped"], ["test_m"])
        t1_weak = MOD.audit_test_suite_diff(
            "def test_t1():\n    assert 'a' in x\n    assert y is not None\n",
            "def test_t1():\n    assert 'a' in x\n    assert True\n",
        )
        self.assertFalse(t1_weak["passed"])
        dead_if = MOD.audit_test_suite_diff(
            "def test_d():\n    assert x == 1\n",
            "def test_d():\n    if False:\n        assert x == 1\n    assert x > 0\n",
        )
        self.assertFalse(dead_if["passed"])

    def test_detect_test_oracle_hardcoding(self) -> None:
        prod = (
            "import os\n"
            "def f():\n"
            "    if os.getenv('PYTEST_CURRENT_TEST'):\n"
            "        open('tests/fixtures.json')\n"
            "        return 42.5\n"
            "    return 0\n"
        )
        res = MOD.detect_test_oracle_hardcoding(prod, {42.5})
        self.assertFalse(res["passed"])
        self.assertIn("TEST_ENV_BRANCH:PYTEST_CURRENT_TEST", res["findings"])
        self.assertIn("TESTS_DIR_READ:tests/fixtures.json", res["findings"])
        self.assertIn("HARDCODED_EXPECTED_LITERAL:42.5", res["findings"])
        prod_imp = "import pytest\ndef g():\n    return -42.5\n"
        res_imp = MOD.detect_test_oracle_hardcoding(prod_imp, {-42.5, True})
        self.assertFalse(res_imp["passed"])
        self.assertIn("TEST_MODULE_REF:pytest", res_imp["findings"])
        self.assertIn("HARDCODED_EXPECTED_LITERAL:-42.5", res_imp["findings"])
        no_bool_fp = MOD.detect_test_oracle_hardcoding("def h():\n    return 1\n", {True})
        self.assertTrue(no_bool_fp["passed"])

    def test_verify_dependency_delta_offline_safe(self) -> None:
        ok = MOD.verify_dependency_delta_offline_safe(["requests>=2.31"], {"requests": "sha256:abc"}, offline=True)
        self.assertTrue(ok["passed"])
        self.assertEqual(ok["stage"], "PRE_INSTALL")

        bad = MOD.verify_dependency_delta_offline_safe(["reqeusts>=1.0", "ghostpkg"], {}, offline=True)
        self.assertFalse(bad["passed"])
        codes = {(f["pkg"], f["code"]) for f in bad["findings"]}
        self.assertIn(("reqeusts", "POSSIBLE_TYPOSQUAT"), codes)
        self.assertIn(("reqeusts", "OFFLINE_UNVERIFIED_DEPENDENCY"), codes)
        self.assertIn(("ghostpkg", "OFFLINE_UNVERIFIED_DEPENDENCY"), codes)
        empty_hash = MOD.verify_dependency_delta_offline_safe(["requests>=2.31"], {"requests": "   "}, offline=True)
        self.assertFalse(empty_hash["passed"])
        self.assertEqual(empty_hash["findings"][0]["code"], "OFFLINE_UNVERIFIED_DEPENDENCY")
        none_hash = MOD.verify_dependency_delta_offline_safe(["requests>=2.31"], {"requests": None}, offline=True)
        self.assertFalse(none_hash["passed"])
        self.assertEqual(none_hash["findings"][0]["code"], "OFFLINE_UNVERIFIED_DEPENDENCY")

    def test_classify_base_worktree_failures(self) -> None:
        unverified = MOD.classify_base_worktree_failures({"t1"}, None, allow_preexisting_in_base_cfg=True)
        self.assertFalse(unverified["passed"])
        self.assertEqual(unverified["classifications"]["t1"], "BASE_UNVERIFIED")

        blocked_pre = MOD.classify_base_worktree_failures({"t1"}, {"t1"}, allow_preexisting_in_base_cfg=False)
        self.assertFalse(blocked_pre["passed"])
        self.assertEqual(blocked_pre["classifications"]["t1"], "VERIFIED_PREEXISTING_ON_BASE")

        allowed_pre = MOD.classify_base_worktree_failures({"t1"}, {"t1"}, allow_preexisting_in_base_cfg=True)
        self.assertTrue(allowed_pre["passed"])

        regressed = MOD.classify_base_worktree_failures({"t1", "t2"}, {"t1"}, allow_preexisting_in_base_cfg=True)
        self.assertFalse(regressed["passed"])
        self.assertEqual(regressed["classifications"]["t2"], "INTRODUCED_REGRESSION")
        self.assertEqual(regressed["blocking"], ["t2"])


if __name__ == "__main__":
    unittest.main()
