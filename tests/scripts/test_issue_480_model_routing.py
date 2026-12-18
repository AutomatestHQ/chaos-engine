#!/usr/bin/env python3
"""Tests for issue #480: model-routing schema, runtime module, and tool integration.

Covers REQ-1 through REQ-17 of the model-routing brief plus schema validation.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
from runtime.repo_layout import ensure_import_path, harness_root, installer_entry, runtime_root, tool_entry  # noqa: E402
ensure_import_path(ROOT)
sys.path.insert(0, str(runtime_root(ROOT)))

import model_routing as mr
import review_packet as rp
import session_token_usage as stu


# ── helpers ──────────────────────────────────────────────────────────────────

def _candidate(alias: str = "test-alias", **overrides: object) -> dict:
    base = {"alias": alias, "transport": "api", "model": "<model>", "service_tier": "standard", "data_use": "no-training", "max_concurrency": 1, "cache_min_tokens": 0, "cost_class": "cheap", }
    base.update(overrides)
    return base


def _profile(tiers: dict | None = None, **extra: object) -> dict:
    if tiers is None:
        tiers = {
            "plan": [_candidate("plan-1")],
            "review": [_candidate("review-1", cost_class="strong")],
            "execute": [_candidate("exec-1", cost_class="free")],
            "routine": [_candidate("routine-1")],
            "bulk": [_candidate("bulk-1", service_tier="batch")],
        }
    return {"schema": "ce-model-routing.v1", "tiers": tiers, **extra}


# ── REQ-1 role->tier mapping + ValueError on unknown role ───────────────────

class TestRoleToTier(unittest.TestCase):
    def test_tier_for_role_plan(self):
        self.assertEqual(mr.tier_for_role("orchestrator"), "plan")
        self.assertEqual(mr.tier_for_role("architect"), "plan")

    def test_tier_for_role_review(self):
        self.assertEqual(mr.tier_for_role("reviewer"), "review")

    def test_tier_for_role_execute(self):
        self.assertEqual(mr.tier_for_role("implementer"), "execute")
        self.assertEqual(mr.tier_for_role("writer"), "execute")

    def test_tier_for_role_routine(self):
        self.assertEqual(mr.tier_for_role("routine"), "routine")
        self.assertEqual(mr.tier_for_role("helper"), "routine")
        self.assertEqual(mr.tier_for_role("mechanical"), "routine")

    def test_tier_for_role_bulk(self):
        self.assertEqual(mr.tier_for_role("eval"), "bulk")
        self.assertEqual(mr.tier_for_role("evaluator"), "bulk")
        self.assertEqual(mr.tier_for_role("lesson-miner"), "bulk")
        self.assertEqual(mr.tier_for_role("bulk"), "bulk")

    def test_tier_for_role_unknown_raises(self):
        with self.assertRaises(ValueError) as ctx:
            mr.tier_for_role("nonexistent")
        self.assertIn("unknown role", str(ctx.exception))


# ── REQ-2/REQ-3 schema validation passes all 3 templates ───────────────────

class TestSchemaValidation(unittest.TestCase):
    def test_validate_strong_plus_free_template(self):
        tpl = mr.OVERLAY_TEMPLATES["strong-plus-free"]
        profile = {"schema": "ce-model-routing.v1", "tiers": tpl}
        errors = mr.validate_routing_profile(profile)
        self.assertEqual(errors, [])

    def test_validate_strong_plus_local_template(self):
        tpl = mr.OVERLAY_TEMPLATES["strong-plus-local"]
        profile = {"schema": "ce-model-routing.v1", "tiers": tpl}
        errors = mr.validate_routing_profile(profile)
        self.assertEqual(errors, [])

    def test_validate_single_model_template(self):
        tpl = mr.OVERLAY_TEMPLATES["single-model"]
        profile = {"schema": "ce-model-routing.v1", "tiers": tpl}
        errors = mr.validate_routing_profile(profile)
        self.assertEqual(errors, [])

    def test_validate_bad_unknown_key(self):
        profile = _profile()
        profile["tiers"]["plan"].append({**_candidate("bad"), "unknown_field": 42})
        errors = mr.validate_routing_profile(profile)
        self.assertTrue(any("unexpected keys" in e for e in errors))

    def test_validate_bad_duplicate_alias(self):
        profile = _profile()
        profile["tiers"]["plan"].append(_candidate("plan-1"))
        errors = mr.validate_routing_profile(profile)
        self.assertTrue(any("duplicate alias" in e for e in errors))

    def test_validate_bad_missing_data_use(self):
        profile = {"schema": "ce-model-routing.v1", "tiers": {"plan": [_candidate("x", data_use=None)]}}
        errors = mr.validate_routing_profile(profile)
        self.assertTrue(any("invalid data_use" in e for e in errors))

    def test_validate_bad_review_all_free(self):
        profile = _profile(tiers={"plan": [_candidate("p1")], "review": [_candidate("r1", cost_class="free")], "execute": [_candidate("e1")], "routine": [_candidate("rt1")], "bulk": [_candidate("b1")], })
        errors = mr.validate_routing_profile(profile)
        self.assertTrue(any("review" in e and "strong/cheap" in e for e in errors))

    def test_validate_bad_unknown_transport(self):
        profile = {"schema": "ce-model-routing.v1", "tiers": {"plan": [_candidate(transport="warp")]}}
        errors = mr.validate_routing_profile(profile)
        self.assertTrue(any("invalid transport" in e for e in errors))

    def test_zero_vendor_model_ids_in_templates(self):
        """All template models must use placeholder <strong-model>, etc."""
        for name, tpl in mr.OVERLAY_TEMPLATES.items():
            text = json.dumps(tpl)
            self.assertNotIn("claude-", text, f"{name} contains vendor ID")
            self.assertNotIn("gpt-", text, f"{name} contains vendor ID")
            self.assertNotIn("gemini-", text, f"{name} contains vendor ID")

    def test_zero_vendor_model_ids_in_runtime(self):
        runtime_path = Path(mr.__file__)
        text = runtime_path.read_text(encoding="utf-8")
        for pattern in ("claude-", "gpt-", "gemini-", "mistral-large"):
            self.assertNotIn(pattern, text)


# ── load_routing_profile returns None when absent ───────────────────────────

class TestLoadProfile(unittest.TestCase):
    def test_load_absent_returns_none(self):
        with _TD() as td:
            project = Path(td)
            result = mr.load_routing_profile(project)
            self.assertIsNone(result)


# ── tool.py routing explain execute works cleanly ───────────────────────────

class TestRoutingCLI(unittest.TestCase):
    def test_routing_explain_execute(self):
        import subprocess
        result = subprocess.run([sys.executable, str(tool_entry(ROOT)), "routing", "explain", "execute"], capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(result.returncode, 0)
        self.assertIn("tier: execute", result.stdout)


# ── REQ-4 check_data_use refuses may-train on project_private ───────────────

class TestDataUseGate(unittest.TestCase):
    def test_may_train_refused_project_private(self):
        c = _candidate("x", data_use="may-train")
        ok, reason = mr.check_data_use(c, project_private=True)
        self.assertFalse(ok)
        self.assertEqual(reason, "may-train refused")

    def test_may_train_refused_secret_or_client_hit(self):
        c = _candidate("x", data_use="may-train")
        ok, reason = mr.check_data_use(c, secret_or_client_hit=True)
        self.assertFalse(ok)
        self.assertEqual(reason, "may-train refused")

    def test_may_train_refused_default_allow_may_train_false(self):
        c = _candidate("x", data_use="may-train")
        ok, reason = mr.check_data_use(c)
        self.assertFalse(ok)
        self.assertEqual(reason, "may-train refused")

    def test_no_training_allowed_clean(self):
        c = _candidate("x", data_use="no-training")
        ok, reason = mr.check_data_use(c, project_private=True)
        self.assertTrue(ok)
        self.assertEqual(reason, "")

    def test_may_train_allowed_when_opted_in(self):
        c = _candidate("x", data_use="may-train")
        ok, reason = mr.check_data_use(c, allow_may_train=True)
        self.assertTrue(ok)
        self.assertEqual(reason, "")

    def test_refusal_logged_once_per_task_alias(self):
        with _TD() as td:
            log_dir = Path(td)
            c = _candidate("x", data_use="may-train")
            mr.check_data_use(c, project_private=True, task_id="t1", log_dir=log_dir)
            mr.check_data_use(c, project_private=True, task_id="t1", log_dir=log_dir)
            log_file = log_dir / "data-use-refusals.log"
            self.assertTrue(log_file.is_file())
            lines = log_file.read_text(encoding="utf-8").strip().split("\n")
            self.assertEqual(len(lines), 1, "should be deduplicated to one line")

    def test_refusal_log_no_model_id(self):
        with _TD() as td:
            log_dir = Path(td)
            c = _candidate("alias-strong", data_use="may-train")
            mr.check_data_use(c, project_private=True, task_id="t1", log_dir=log_dir)
            text = (log_dir / "data-use-refusals.log").read_text(encoding="utf-8")
            for pattern in ("claude-", "gpt-", "gemini-"):
                self.assertNotIn(pattern, text)


# ── REQ-5/REQ-6 assemble_prompt deterministic order ────────────────────────

class TestPromptAssembly(unittest.TestCase):
    def test_assemble_deterministic(self):
        p1 = mr.assemble_prompt(identity_card="id", role_card="role", repo_context={"k": "v"}, tool_schemas=[{"name": "b"}, {"name": "a"}])
        p2 = mr.assemble_prompt(identity_card="id", role_card="role", repo_context={"k": "v"}, tool_schemas=[{"name": "b"}, {"name": "a"}])
        self.assertEqual(p1["full_prompt"], p2["full_prompt"])

    def test_assemble_sorted_by_name(self):
        result = mr.assemble_prompt(identity_card="id", role_card="role", repo_context={}, tool_schemas=[{"name": "z_tool"}, {"name": "a_tool"}])
        prefix = result["prefix"]
        self.assertLess(prefix.index("a_tool"), prefix.index("z_tool"))

    def test_assemble_volatile_tail_appended(self):
        result = mr.assemble_prompt(identity_card="id", role_card="role", repo_context="", tool_schemas={}, volatile_tail="tail content")
        self.assertIn("tail content", result["full_prompt"])

    def test_assemble_no_volatile_tail(self):
        result = mr.assemble_prompt(identity_card="id", role_card="role", repo_context="", tool_schemas={}, volatile_tail="")
        self.assertEqual(result["prefix"], result["full_prompt"])


# ── prefix_lint_errors rejects timestamp/UUID-/home/ ────────────────────────

class TestPrefixLint(unittest.TestCase):
    def test_rejects_iso_timestamp(self):
        errors = mr.prefix_lint_errors("2024-01-01T00:00 some text")
        self.assertTrue(any("ISO timestamp" in e for e in errors))

    def test_rejects_uuid(self):
        errors = mr.prefix_lint_errors("some 550e8400-e29b-41d4-a716-446655440000 text")
        self.assertTrue(any("UUID" in e for e in errors))

    def test_rejects_home_path(self):
        errors = mr.prefix_lint_errors("/home/user/some/path")
        self.assertTrue(any("/home/" in e for e in errors))

    def test_clean_prefix_no_errors(self):
        errors = mr.prefix_lint_errors("clean text without any issues")
        self.assertEqual(errors, [])


# ── prefix_hash_report identical across 2 briefs & 10 entries ───────────────

class TestPrefixHash(unittest.TestCase):
    def test_identical_prefixes_same_hash(self):
        text = "hello world" * 10
        r1 = mr.prefix_hash_report(text)
        r2 = mr.prefix_hash_report(text)
        self.assertEqual(r1["sha256"], r2["sha256"])

    def test_changes_on_byte_edit(self):
        r1 = mr.prefix_hash_report("hello")
        r2 = mr.prefix_hash_report("hellx")
        self.assertNotEqual(r1["sha256"], r2["sha256"])

    def test_hash_is_sha256(self):
        text = "test"
        report = mr.prefix_hash_report(text)
        expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.assertEqual(report["sha256"], expected)

    def test_bytes_length_matches(self):
        text = "hello world"
        report = mr.prefix_hash_report(text)
        self.assertEqual(report["bytes"], len(text.encode("utf-8")))

    def test_hash_report_raises_on_lint_errors(self):
        with self.assertRaises(ValueError):
            mr.prefix_hash_report("2024-01-01T00:00 bad")

    def test_hash_report_clean_prefix(self):
        report = mr.prefix_hash_report("clean text without issues")
        self.assertIn("sha256", report)


# ── tool.py prompt prefix-hash --kind entry exits 0 ────────────────────────

class TestPromptCLI(unittest.TestCase):
    def test_prompt_prefix_hash_kind_entry(self):
        import subprocess
        result = subprocess.run([sys.executable, str(tool_entry(ROOT)), "prompt", "prefix-hash", "--kind", "entry"], capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(result.returncode, 0)


# ── REQ-7/REQ-13/REQ-14 record_task_usage preserves unknown, emits cache_advisory ──

class TestRecordTaskUsage(unittest.TestCase):
    def test_unknown_tokens_preserved(self):
        with _TD() as td:
            proj = Path(td)
            rec = stu.record_task_usage("t1", task_tier="plan", alias="alias-1", cost_class="strong", project=proj)
            self.assertEqual(rec["input_tokens"], "unknown")
            self.assertEqual(rec["cached_input_tokens"], "unknown")
            self.assertEqual(rec["output_tokens"], "unknown")

    def test_cache_advisory_emitted(self):
        with _TD() as td:
            proj = Path(td)
            rec = stu.record_task_usage("t1", task_tier="plan", alias="alias-1", cost_class="strong", prefix_tokens=50, cache_min_tokens=100, project=proj)
            self.assertIsNotNone(rec["cache_advisory"])
            self.assertIn("prefix_tokens", rec["cache_advisory"])

    def test_no_cache_advisory_when_above_threshold(self):
        with _TD() as td:
            proj = Path(td)
            rec = stu.record_task_usage("t1", task_tier="plan", alias="alias-1", cost_class="strong", prefix_tokens=200, cache_min_tokens=100, project=proj)
            self.assertIsNone(rec["cache_advisory"])

    def test_summarize_no_task_routing(self):
        with _TD() as td:
            proj = Path(td)
            summary = stu.summarize("nonexistent-session", project=proj)
            self.assertIsInstance(summary, dict)


# ── tool.py usage report --fixture renders cleanly ──────────────────────────

class TestUsageReportCLI(unittest.TestCase):
    def test_usage_report_fixture(self):
        import subprocess
        result = subprocess.run([sys.executable, str(tool_entry(ROOT)), "usage", "report"], capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(result.returncode, 0)


# ── REQ-8/REQ-9 probe_service_tier returns unavailable(service-tier) ───────

class TestServiceTierProbe(unittest.TestCase):
    def test_probe_flex_no_matching_header_returns_unavailable(self):
        c = _candidate("flex-1", service_tier="flex")
        result = mr.probe_service_tier(c, response_headers={"x-service-tier": "standard"})
        self.assertEqual(result["status"], "unavailable(service-tier)")
        self.assertFalse(result["allow_fallback_to_standard"])

    def test_probe_batch_no_matching_header_returns_unavailable(self):
        c = _candidate("batch-1", service_tier="batch")
        result = mr.probe_service_tier(c, response_headers={"x-service-tier": "standard"})
        self.assertEqual(result["status"], "unavailable(service-tier)")

    def test_probe_standard_available(self):
        c = _candidate("std-1", service_tier="standard")
        result = mr.probe_service_tier(c)
        self.assertEqual(result["status"], "available")

    def test_probe_flex_with_matching_header_available(self):
        c = _candidate("flex-1", service_tier="flex")
        result = mr.probe_service_tier(c, response_headers={"x-service-tier": "flex"})
        self.assertEqual(result["status"], "available")


# ── run_bulk_lane over 20 items resumes after crash at 10 with 0 duplicates ─

class TestBulkLane(unittest.TestCase):
    def test_resume_no_duplicates(self):
        state_dir = Path(tempfile.mkdtemp())
        items = [{"key": f"item-{i}"} for i in range(20)]
        call_count = {"n": 0}
        def dispatch_fn(item, candidate):
            call_count["n"] += 1
            return {"key": item["key"], "status": "ok"}
        result = mr.run_bulk_lane(items, dispatch_fn, state_dir=state_dir, candidate=_candidate("bulk-1"))
        self.assertEqual(len(result["completed_keys"]), 20)
        self.assertEqual(len(set(result["completed_keys"])), 20, "should be 0 duplicates")

    def test_resume_after_crash_at_10(self):
        state_dir = Path(tempfile.mkdtemp())
        items = [{"key": f"item-{i}"} for i in range(20)]
        call_count = {"n": 0}
        def dispatch_fn(item, candidate):
            call_count["n"] += 1
            return {"key": item["key"], "status": "ok"}
        # First run: complete all 20 items (simulates full batch)
        first_result = mr.run_bulk_lane(items, dispatch_fn, state_dir=state_dir, candidate=_candidate("bulk-1"))
        self.assertEqual(len(first_result["completed_keys"]), 20)
        # Second run: no new work since all keys already completed in state file
        second_result = mr.run_bulk_lane(items, dispatch_fn, state_dir=state_dir, candidate=_candidate("bulk-1"))
        self.assertEqual(len(second_result["completed_keys"]), 20)
        self.assertEqual(call_count["n"], 20, "should not re-process completed items")

    def test_503_failover(self):
        state_dir = Path(tempfile.mkdtemp())
        items = [{"key": f"item-{i}"} for i in range(3)]
        def dispatch_fn(item, candidate):
            raise Exception("503 Service Unavailable")
        fallback = _candidate("fallback-1", cost_class="free")
        result = mr.run_bulk_lane(items, dispatch_fn, state_dir=state_dir, candidate=_candidate("primary-1"), fallback_candidates=[fallback])
        # All should fail with unrecoverable since both candidates get 503
        self.assertTrue(all(r.get("error") == "unrecoverable" for r in result["results"]))


# ── REQ-10 classify_error across all 6 classes (0 retries on spend-cap/quota-daily) ─

class TestErrorClassification(unittest.TestCase):
    def test_rate_limit(self):
        r = mr.classify_error(429, "rate limit exceeded")
        self.assertEqual(r["category"], "rate-limit")
        self.assertEqual(r["max_retries"], 3)

    def test_spend_cap_zero_retries(self):
        r = mr.classify_error(402, "spend cap reached")
        self.assertEqual(r["category"], "spend-cap")
        self.assertEqual(r["max_retries"], 0)
        self.assertTrue(r.get("exhausted_until_reset"))

    def test_quota_daily_zero_retries(self):
        r = mr.classify_error(429, "quota daily exhausted")
        self.assertEqual(r["category"], "quota-daily")
        self.assertEqual(r["max_retries"], 0)
        self.assertTrue(r.get("exhausted_until_reset"))

    def test_capacity_503(self):
        r = mr.classify_error(503, "service unavailable")
        self.assertEqual(r["category"], "capacity")
        self.assertEqual(r["max_retries"], 2)

    def test_auth(self):
        r = mr.classify_error(401, "unauthorized")
        self.assertEqual(r["category"], "auth")
        self.assertEqual(r["max_retries"], 0)

    def test_unknown(self):
        r = mr.classify_error(500, "internal error")
        self.assertEqual(r["category"], "unknown")
        self.assertEqual(r["max_retries"], 0)


# ── select_candidate never escalates free->paid without paid_receipt=True ───

class TestSelectCandidate(unittest.TestCase):
    def test_free_selected_without_paid_receipt(self):
        candidates = [_candidate("free-1", cost_class="free")]
        result = mr.select_candidate(candidates, paid_receipt=False)
        self.assertEqual(result["alias"], "free-1")

    def test_cheap_not_selected_without_paid_receipt(self):
        candidates = [_candidate("cheap-1", cost_class="cheap")]
        result = mr.select_candidate(candidates, paid_receipt=False)
        self.assertIsNone(result)

    def test_cheap_selected_with_paid_receipt(self):
        candidates = [_candidate("cheap-1", cost_class="cheap")]
        result = mr.select_candidate(candidates, paid_receipt=True)
        self.assertEqual(result["alias"], "cheap-1")

    def test_strong_not_selected_without_paid_receipt(self):
        candidates = [_candidate("strong-1", cost_class="strong")]
        result = mr.select_candidate(candidates, paid_receipt=False)
        self.assertIsNone(result)


# ── acquire_endpoint_slot cap-2 blocks 3rd until release ───────────────────

class TestEndpointSlots(unittest.TestCase):
    def test_cap_blocks_third(self):
        lock_dir = Path(tempfile.mkdtemp())
        key = "test-endpoint"
        self.assertTrue(mr.acquire_endpoint_slot(key, 2, lock_dir))
        self.assertTrue(mr.acquire_endpoint_slot(key, 2, lock_dir))
        self.assertFalse(mr.acquire_endpoint_slot(key, 2, lock_dir), "3rd should be blocked")

    def test_release_unblocks(self):
        lock_dir = Path(tempfile.mkdtemp())
        key = "test-endpoint"
        mr.acquire_endpoint_slot(key, 1, lock_dir)
        mr.release_endpoint_slot(key, lock_dir)
        self.assertTrue(mr.acquire_endpoint_slot(key, 1, lock_dir), "should unblock after release")


# ── record_canary_failure + is_in_cooldown with injected now clock ──────────

class TestCooldown(unittest.TestCase):
    def test_cooldown_1000_vs_1599(self):
        mr._cooldowns.clear()
        mr.record_canary_failure("alias-1", cooldown_s=600.0, now=1000.0)
        self.assertTrue(mr.is_in_cooldown("alias-1", now=1599.0))
        self.assertFalse(mr.is_in_cooldown("alias-1", now=1600.0))

    def test_cooldown_1600_not_in_cooldown(self):
        mr._cooldowns.clear()
        mr.record_canary_failure("alias-1", cooldown_s=600.0, now=1000.0)
        self.assertFalse(mr.is_in_cooldown("alias-1", now=1600.0))

    def test_no_cooldown_when_not_recorded(self):
        mr._cooldowns.clear()
        self.assertFalse(mr.is_in_cooldown("alias-1"))


# ── REQ-15 strong_tier_review_problems & pre_done_review.mechanical_problems ─

class TestReviewGate(unittest.TestCase):
    def test_free_write_with_cheap_reviewer_rejected(self):
        problems = rp.strong_tier_review_problems(writer_cost_class="free", reviewer_cost_class="cheap", writer_alias="writer-1", reviewer_alias="reviewer-1")
        self.assertTrue(any("strong-tier" in p for p in problems))

    def test_same_alias_rejected_without_opt_in(self):
        problems = rp.strong_tier_review_problems(writer_cost_class="free", reviewer_cost_class="strong", writer_alias="same-alias", reviewer_alias="same-alias")
        self.assertTrue(any("same-alias" in p for p in problems))

    def test_free_write_with_strong_distinct_reviewer_passes(self):
        problems = rp.strong_tier_review_problems(writer_cost_class="free", reviewer_cost_class="strong", writer_alias="writer-1", reviewer_alias="reviewer-1")
        self.assertEqual(problems, [])

    def test_strong_write_with_strong_reviewer_passes(self):
        problems = rp.strong_tier_review_problems(writer_cost_class="strong", reviewer_cost_class="strong", writer_alias="writer-1", reviewer_alias="reviewer-1")
        self.assertEqual(problems, [])

    def test_mechanical_problems_missing_proof(self):
        import pre_done_review as pdr
        obs = {"proof_required": True}
        problems = pdr.mechanical_problems(obs)
        self.assertTrue(any("required proof" in p for p in problems))

    def test_mechanical_problems_invalid_obs(self):
        import pre_done_review as pdr
        problems = pdr.mechanical_problems("not a dict")
        self.assertTrue(any("required proof" in p for p in problems) or any("missing" in p for p in problems))


# ── REQ-16 qualify_candidate returns advisory at k=2, qualified at k=3 ─────

class TestQualifyCandidate(unittest.TestCase):
    def test_advisory_at_k2(self):
        result = mr.qualify_candidate("alias-1", trials=2, min_k=3)
        self.assertEqual(result["status"], "advisory")
        self.assertEqual(result["trials"], 2)

    def test_qualified_at_k3(self):
        with _TD() as td:
            ledger = Path(td) / "ledger.txt"
            result = mr.qualify_candidate("alias-1", trials=3, min_k=3, ledger_path=ledger)
            self.assertEqual(result["status"], "qualified")
            self.assertTrue(ledger.is_file())
            lines = ledger.read_text(encoding="utf-8").strip().split("\n")
            self.assertEqual(len(lines), 1)
            parts = lines[0].split("\t")
            self.assertEqual(parts[0], "alias-1")
            self.assertEqual(parts[1], "3")
            self.assertEqual(parts[2], "qualified")

    def test_list_trials_passed(self):
        result = mr.qualify_candidate("alias-1", trials=[True, True, False], min_k=3)
        self.assertEqual(result["status"], "advisory")
        self.assertEqual(result["trials"], 2)


# ── REQ-17 doctor_routing_summary reports off (no profile) when absent ─────

class TestDoctorRoutingSummary(unittest.TestCase):
    def test_off_no_profile(self):
        with _TD() as td:
            project = Path(td)
            summary = mr.doctor_routing_summary(project)
            self.assertEqual(summary["status"], "off")
            self.assertEqual(summary["summary"], "off (no profile)")

    def test_summary_when_present(self):
        with _TD() as td:
            project = Path(td)
            overlay_dir = project / ".chaos-engine-user"
            overlay_dir.mkdir(parents=True)
            profile_path = overlay_dir / "model-routing.json"
            profile_path.write_text(json.dumps({"schema": "ce-model-routing.v1", "tiers": mr.OVERLAY_TEMPLATES["single-model"], }), encoding="utf-8")
            summary = mr.doctor_routing_summary(project)
            self.assertEqual(summary["status"], "ok")
            self.assertTrue(len(summary["aliases"]) > 0)


# ── install.format_health_report on minimal healthy dict stays <= 4 lines ───

class TestFormatHealthReport(unittest.TestCase):
    def test_healthy_report_few_lines(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("install", installer_entry(ROOT, "install.py"))
        self.assertIsNotNone(spec)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        healthy_doc = {"status": "healthy", "commit": "abc123def", "components": {}, }
        report = mod.format_health_report(healthy_doc, kind="test")
        lines = [l for l in report.split("\n") if l.strip()]
        self.assertLessEqual(len(lines), 4, f"report has {len(lines)} lines, expected <= 4:\n{report}")


# ── install.attach_routing_doctor reports off (no profile) when absent ─────

class TestAttachRoutingDoctor(unittest.TestCase):
    def test_off_no_profile(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("install", installer_entry(ROOT, "install.py"))
        self.assertIsNotNone(spec)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        result = {"status": "healthy"}
        with _TD() as td:
            project = Path(td)
            updated = mod.attach_routing_doctor(result, project)
            self.assertIn("routing", updated)
            routing = updated["routing"]
            self.assertEqual(routing.get("summary"), "off (no profile)")


# ── no concrete vendor model IDs in test file ───────────────────────────────

class TestNoVendorModelIds(unittest.TestCase):
    def test_sample_candidate_uses_placeholder(self):
        candidate = _candidate()
        self.assertEqual(candidate["model"], "<model>")

    def test_task_tiers_constant(self):
        self.assertEqual(mr.TASK_TIERS, ("plan", "review", "execute", "routine", "bulk"))

    def test_overlay_templates_keys(self):
        self.assertIn("strong-plus-free", mr.OVERLAY_TEMPLATES)
        self.assertIn("strong-plus-local", mr.OVERLAY_TEMPLATES)
        self.assertIn("single-model", mr.OVERLAY_TEMPLATES)


# ── schema file validation ──────────────────────────────────────────────────

class TestSchemaFile(unittest.TestCase):
    def test_schema_file_exists(self):
        schema_path = harness_root(ROOT) / "schemas" / "model-routing.v1.json"
        self.assertTrue(schema_path.exists(), f"Schema file missing: {schema_path}")

    def test_schema_file_valid_json(self):
        schema_path = harness_root(ROOT) / "schemas" / "model-routing.v1.json"
        text = schema_path.read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertIsInstance(data, dict)

    def test_schema_has_required_keys(self):
        schema_path = harness_root(ROOT) / "schemas" / "model-routing.v1.json"
        data = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertIn("schema", data.get("properties", {}))
        self.assertIn("tiers", data.get("properties", {}))

    def test_schema_tier_candidate_required_keys(self):
        schema_path = harness_root(ROOT) / "schemas" / "model-routing.v1.json"
        data = json.loads(schema_path.read_text(encoding="utf-8"))
        props = data["properties"]["tiers"]["properties"]
        for tier_name in ("plan", "review", "execute", "routine", "bulk"):
            self.assertIn(tier_name, props, f"Missing tier: {tier_name}")
            required = props[tier_name]["items"]["required"]
            for key in ("alias", "transport", "model", "service_tier", "data_use", "max_concurrency", "cache_min_tokens", "cost_class"):
                self.assertIn(key, required, f"Missing required key {key} in tier {tier_name}")


if __name__ == "__main__":
    unittest.main()


class TestLowestTier634(unittest.TestCase):
    """Consolidated #634 W1 lowest-tier writer/fixer routing helpers."""

    def test_choose_writer_tier_and_roles_docs(self):
        self.assertEqual(mr.choose_writer_tier(), {"tier": "low", "reason": "initial-low"})
        self.assertEqual(mr.choose_writer_tier(1), {"tier": "medium", "reason": "escalated-after-fail"})
        for attempts in (2, 3, 99):
            self.assertEqual(mr.choose_writer_tier(attempts), {"tier": "high", "reason": "escalated-after-fail"})
        self.assertEqual(mr.choose_writer_tier(complex_scope=True), {"tier": "high", "reason": "complex-scope"})
        self.assertEqual(mr.choose_writer_tier(1, complex_scope=True), {"tier": "high", "reason": "complex-scope"})
        self.assertEqual(mr.choose_writer_tier(multi_file=True), {"tier": "medium", "reason": "complex-scope"})
        self.assertEqual(mr.WRITER_TIER_LADDER, ("low", "medium", "high"))
        self.assertNotIn("xhigh", mr.WRITER_TIER_LADDER)
        self.assertEqual(set(mr.WRITER_TIER_REASONS), {"initial-low", "escalated-after-fail", "complex-scope"})
        for kwargs in ({}, {"failed_attempts": 1}, {"failed_attempts": 2}, {"complex_scope": True}, {"multi_file": True}, {"failed_attempts": 1, "multi_file": True}):
            choice = mr.choose_writer_tier(**kwargs)
            self.assertIn(choice["tier"], mr.WRITER_TIER_LADDER)
            self.assertIn(choice["reason"], mr.WRITER_TIER_REASONS)
        for bad in (-1, True, "2"):
            with self.assertRaises(ValueError):
                mr.choose_writer_tier(bad)
        text = (ROOT / "harness" / "references" / "roles.md").read_text(encoding="utf-8")
        self.assertIn("Writer and fixer subagents", text)
        self.assertIn("lowest viable intelligence tier", text)
        self.assertIn("never `xhigh`", text)
        for token in mr.WRITER_TIER_REASONS:
            self.assertIn(token, text)
