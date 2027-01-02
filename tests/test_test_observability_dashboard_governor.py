"""Unit tests for test_observability_dashboard_governor."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

from test_observability_dashboard_governor import (  # noqa: E402
    ALLOWED_CLEAN_ROOM_SOURCES,
    BLOCKED_EGRESS_SOURCES,
    audit_observability_spdx_and_egress_firewall,
    correlate_agent_run_with_dashboard,
)


class TestObservabilityDashboardGovernor(unittest.TestCase):
    def test_blocked_sources_always_denied(self) -> None:
        expected_blocked = {
            "browserstack-tra",
            "testmu-lambdatest",
            "allure-testops",
            "reportportal-enterprise",
            "trunk-flaky-tests",
            "buildpulse",
            "currents-dev",
            "tesults",
        }
        self.assertEqual(BLOCKED_EGRESS_SOURCES, expected_blocked)
        for src in sorted(expected_blocked):
            res = audit_observability_spdx_and_egress_firewall(src, "Apache-2.0", False, [])
            self.assertFalse(res["allowed"], msg=src)
            self.assertEqual(res["decision"], "DENY_EGRESS_BLOCKED")

    def test_allowed_clean_room_sources_pass_when_clean(self) -> None:
        for src in sorted(ALLOWED_CLEAN_ROOM_SOURCES):
            res = audit_observability_spdx_and_egress_firewall(src, "Apache-2.0", False, [])
            self.assertTrue(res["allowed"], msg=src)
            self.assertEqual(res["decision"], "ALLOW_CLEAN_ROOM_CONCEPT_ONLY")

    def test_allowed_source_fails_with_telemetry_or_deps(self) -> None:
        r1 = audit_observability_spdx_and_egress_firewall("allure3", "Apache-2.0", True, [])
        self.assertFalse(r1["allowed"])
        self.assertIn("cloud_telemetry_egress_forbidden", r1["reasons"])

        r2 = audit_observability_spdx_and_egress_firewall(
            "playwright-trace", "Apache-2.0", False, ["playwright-core"]
        )
        self.assertFalse(r2["allowed"])
        self.assertTrue(any("runtime_dependencies_forbidden" in x for x in r2["reasons"]))

    def test_copyleft_and_source_available_licenses_fail_closed(self) -> None:
        for lic in ("GPL-3.0", "AGPL-3.0-only", "SSPL-1.0", "BSL-1.1"):
            res = audit_observability_spdx_and_egress_firewall("allure3", lic, False, [])
            self.assertFalse(res["allowed"], msg=lic)
            self.assertTrue(
                any("forbidden_copyleft_or_source_available_license" in x for x in res["reasons"])
            )

    def test_correlate_clean_run_passes(self) -> None:
        lines = [
            json.dumps({"type": "TEST_FINISHED", "assertionTier": 5}),
            json.dumps({"type": "SELF_HEAL_RECEIPT", "receiptId": "h-1", "reviewed": True}),
        ]
        res = correlate_agent_run_with_dashboard(lines, fix_cycles_used=1)
        self.assertEqual(res["verdict"], "PASS")
        self.assertTrue(str(res["resume_checkpoint"]).startswith("Resume at:"))
        self.assertEqual(res["min_observed_assertion_tier"], 5)

    def test_correlate_blocks_weakened_assertion_and_unreviewed_heal(self) -> None:
        lines = [
            json.dumps({"type": "TEST_FINISHED", "assertionTier": 3, "errorFp": "fp-abc123"}),
            json.dumps({"type": "SELF_HEAL_RECEIPT", "receiptId": "h-99", "reviewed": False}),
            json.dumps({"type": "INFRA_BURST_SUSPECTED"}),
        ]
        res = correlate_agent_run_with_dashboard(lines, fix_cycles_used=1, assertion_tier_floor=4)
        self.assertEqual(res["verdict"], "BLOCKED")
        self.assertEqual(res["unreviewed_heals"], ["h-99"])
        self.assertEqual(res["infra_burst_events"], 1)
        self.assertIn("fp-abc123", res["error_fingerprints"])

    def test_correlate_escalates_when_fix_budget_exhausted(self) -> None:
        lines = [json.dumps({"type": "TEST_FAILED", "errorFp": "fp-deadbeef", "assertionTier": 4})]
        res = correlate_agent_run_with_dashboard(lines, fix_cycles_used=3, max_fix_cycles=2)
        self.assertEqual(res["verdict"], "ESCALATE_BUDGET")
        self.assertTrue(res["escalation_required"])
        self.assertIn("Resume at: human-triage/fix-budget-exhausted", res["resume_checkpoint"])

    def test_correlate_rejects_invalid_tier_floor(self) -> None:
        with self.assertRaises(ValueError):
            correlate_agent_run_with_dashboard([], fix_cycles_used=0, assertion_tier_floor=7)
        with self.assertRaises(ValueError):
            correlate_agent_run_with_dashboard([], fix_cycles_used=0, assertion_tier_floor=True)  # type: ignore[arg-type]

    def test_hardening_compound_spdx_string_false_and_invalid_tier(self) -> None:
        compound = audit_observability_spdx_and_egress_firewall("allure3", "MIT+GPL-3.0", False, [])
        self.assertFalse(compound["allowed"])
        self.assertTrue(any("forbidden_copyleft_or_source_available_license" in x for x in compound["reasons"]))

        str_dep = audit_observability_spdx_and_egress_firewall("allure3", "Apache-2.0", False, "dep")  # type: ignore[arg-type]
        self.assertFalse(str_dep["allowed"])

        lines = [
            json.dumps({"type": "SELF_HEAL_RECEIPT", "receiptId": "h-str", "reviewed": "false"}),
            json.dumps({"type": "TEST_FINISHED", "assertionTier": True}),
        ]
        res = correlate_agent_run_with_dashboard(lines, fix_cycles_used=0)
        self.assertEqual(res["verdict"], "BLOCKED")
        self.assertEqual(res["unreviewed_heals"], ["h-str"])
        self.assertIn("invalid_assertion_tier_line:2", res["blockers"])

        gplv3 = audit_observability_spdx_and_egress_firewall("allure3", "GPLv3", False, [123])  # type: ignore[list-item]
        self.assertFalse(gplv3["allowed"])
        self.assertTrue(any("forbidden_copyleft_or_source_available_license" in x for x in gplv3["reasons"]))

        ndjson_str = json.dumps({"type": "TEST_FINISHED", "assertionWeakened": "true"}) + "\n"
        res_str = correlate_agent_run_with_dashboard(ndjson_str, fix_cycles_used=0)
        self.assertEqual(res_str["verdict"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
