"""Unit tests for ADR-CFC-CE-001 agentic course eval, memory, and BPE governor."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "course-studio" / "scripts"))

from agentic_course_eval_memory_and_bpe_governor import (
    MAX_SKILL_ARCHIVE_BYTES,
    audit_sleep_memory_and_special_token_safety,
    evaluate_nanodollar_pareto_and_lifecycle_gate,
    propagate_topological_trajectory_credit_and_slo_frontier,
    validate_skill_registry_package,
)


class TestAgenticCourseEvalMemoryAndBpeGovernor(unittest.TestCase):
    def _valid_frontmatter(self) -> dict[str, object]:
        return {
            "name": "sdet-oracle",
            "description": "Validates SDET traces",
            "license": "MIT",
            "compatibility": "python>=3.11",
            "metadata": {"owner": "automatest"},
            "allowed-tools": ["read_file"],
        }

    def _valid_base_eval(self) -> dict[str, object]:
        return {
            "inputs": 1000,
            "cached": 200,
            "written": 100,
            "outputs": 200,
            "r_in": 3000,
            "r_read": 300,
            "r_write": 3750,
            "r_out": 15000,
            "passes": 8,
            "pass_rate": 0.80,
        }

    def _valid_daemon_cfg(self) -> dict[str, object]:
        return {
            "bind_host": "127.0.0.1",
            "bearer_auth_required": True,
            "source_ids": ["src-1"],
            "dead_letter_retry_enabled": True,
            "tenant_id": "t1",
            "user_id": "u1",
            "session_id": "s1",
            "key_id": "k1",
        }

    def test_skill_registry_accepts_complete_safe_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = validate_skill_registry_package(
                frontmatter=self._valid_frontmatter(),
                archive_members=["SKILL.md", "scripts/check.py"],
                extract_root=tmp,
                commit_sha="a" * 40,
                byte_total=4096,
            )
            self.assertTrue(res["valid"])
            self.assertEqual(res["violations"], [])
            self.assertRegex(res["utc_timestamp"], r"^\d{8}T\d{6}Z$")

    def test_skill_registry_blocks_missing_keys_bad_license_and_zip_slip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fm = {"name": "partial", "description": "only two keys", "license": "CC-BY-NC-4.0"}
            res = validate_skill_registry_package(
                frontmatter=fm,
                archive_members=["../evil.py", "/etc/passwd"],
                extract_root=tmp,
                commit_sha="badsha",
                byte_total=MAX_SKILL_ARCHIVE_BYTES + 1,
            )
            self.assertFalse(res["valid"])
            self.assertIn("compatibility", res["missing_keys"])
            self.assertIn("forbidden_license:CC-BY-NC-4.0", res["violations"])
            self.assertIn("invalid_commit_sha", res["violations"])
            self.assertEqual(len(res["unsafe_members"]), 2)
            self.assertTrue(any(v.startswith("archive_too_large:") for v in res["violations"]))

    def test_skill_registry_blocks_empty_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = validate_skill_registry_package(
                frontmatter=self._valid_frontmatter(),
                archive_members=[],
                extract_root=tmp,
                commit_sha="b" * 40,
                byte_total=0,
            )
            self.assertFalse(res["valid"])
            self.assertIn("empty_skill_archive", res["violations"])

    def test_skill_registry_blocks_cross_os_zip_slip_and_nul(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tricky = [
                r"sub\..\..\evil.py",
                r"C:\Windows\System32\cmd.exe",
                "D:relative.txt",
                r"\\server\share\payload",
                "SKILL.md\x00.txt",
            ]
            res = validate_skill_registry_package(
                frontmatter=self._valid_frontmatter(),
                archive_members=tricky,
                extract_root=tmp,
                commit_sha="c" * 40,
                byte_total=1024,
            )
            self.assertFalse(res["valid"])
            self.assertEqual(res["unsafe_members"], tricky)
            self.assertTrue(any(v.startswith("zip_slip_members:") for v in res["violations"]))

    def test_skill_registry_blocks_copyleft_and_nc_license_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for lic in ("CC-BY-NC-SA-4.0", "GPL-3.0-only", "AGPL-3.0-or-later", "SSPL-1.0"):
                fm = dict(self._valid_frontmatter(), license=lic)
                res = validate_skill_registry_package(
                    frontmatter=fm,
                    archive_members=["SKILL.md"],
                    extract_root=tmp,
                    commit_sha="d" * 40,
                    byte_total=512,
                )
                self.assertFalse(res["valid"])
                self.assertIn(f"forbidden_license:{lic.upper()}", res["violations"])

    def test_nanodollar_gate_promotes_cheaper_equal_quality_candidate(self) -> None:
        base = self._valid_base_eval()
        cand = {
            "inputs": 1000,
            "cached": 600,
            "written": 0,
            "outputs": 200,
            "r_in": 3000,
            "r_read": 300,
            "r_write": 3750,
            "r_out": 15000,
            "passes": 8,
            "pass_rate": 0.80,
            "harm_failures": 0,
            "groundedness_regressions": 0,
            "trials": 3,
            "flip_rate": 0.02,
        }
        res = evaluate_nanodollar_pareto_and_lifecycle_gate(base, cand)
        self.assertEqual(res["verdict"], "PROMOTE")
        self.assertLess(res["candidate_cost_nanodollars"], res["baseline_cost_nanodollars"])

    def test_nanodollar_gate_holds_harm_or_cache_overflow(self) -> None:
        base = {
            "inputs": 500,
            "cached": 100,
            "written": 50,
            "outputs": 100,
            "r_in": 1000,
            "r_read": 100,
            "r_write": 1250,
            "r_out": 4000,
            "passes": 5,
            "pass_rate": 0.90,
        }
        bad_cand = dict(base, harm_failures=1, trials=1, flip_rate=0.10, pass_rate=0.85)
        res = evaluate_nanodollar_pareto_and_lifecycle_gate(base, bad_cand)
        self.assertEqual(res["verdict"], "HOLD")
        self.assertIn("harm_failures:1", res["reasons"])
        self.assertIn("insufficient_trials:1<2", res["reasons"])
        self.assertIn("pass_rate_regression:0.8500<0.9000", res["reasons"])

        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(base, cached=400, written=200))

    def test_nanodollar_gate_rejects_bool_negative_rates_and_non_finite_metrics(self) -> None:
        base = self._valid_base_eval()
        valid_cand = dict(base, trials=3, flip_rate=0.01)

        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(dict(base, inputs=True), valid_cand)
        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, r_in=-1))
        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, r_read=-5))
        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, r_write=-1))
        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, r_out=-1))
        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, pass_rate=float("nan")))
        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, flip_rate=float("inf")))
        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(dict(base, pass_rate=float("-inf")), valid_cand)
        with self.assertRaises(ValueError):
            evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, trials=True))

    def test_topological_trajectory_credit_and_slo_frontier(self) -> None:
        nodes = [
            {
                "id": "n0",
                "parents": [],
                "p99_pre": 220.0,
                "r5xx_pre": 0.10,
                "udb_pre": 0.80,
                "p99_post": 150.0,
                "r5xx_post": 0.04,
                "udb_post": 0.60,
                "cost_usd": 0.02,
            },
            {
                "id": "n1",
                "parents": ["n0"],
                "p99_pre": 150.0,
                "r5xx_pre": 0.04,
                "udb_pre": 0.60,
                "p99_post": 80.0,
                "r5xx_post": 0.00,
                "udb_post": 0.30,
                "cost_usd": 0.01,
                "decay": 0.5,
            },
        ]
        res = propagate_topological_trajectory_credit_and_slo_frontier(
            nodes=nodes,
            rate_grid=[10, 50, 100],
            cap_grid=[4, 16],
            db_max_conn=16,
            query_latency_s=0.1,
            timeout_s=1.0,
            miss_ratio=0.5,
        )
        self.assertEqual(res["topo_order"], ["n0", "n1"])
        self.assertGreater(res["accumulated_credit"]["n0"], res["local_credit"]["n0"])
        self.assertGreater(res["safe_point_count"], 0)
        self.assertGreaterEqual(res["max_safe_rate"], 50)

    def test_topological_credit_detects_cycle_and_rejects_bad_numerics(self) -> None:
        base_node = {
            "id": "a",
            "parents": ["b"],
            "p99_pre": 100.0,
            "r5xx_pre": 0.01,
            "udb_pre": 0.2,
            "p99_post": 90.0,
            "r5xx_post": 0.0,
            "udb_post": 0.1,
        }
        cycle_nodes = [base_node, dict(base_node, id="b", parents=["a"])]
        with self.assertRaisesRegex(ValueError, "cycle detected"):
            propagate_topological_trajectory_credit_and_slo_frontier(
                nodes=cycle_nodes,
                rate_grid=[10],
                cap_grid=[4],
                db_max_conn=4,
                query_latency_s=0.1,
                timeout_s=1.0,
                miss_ratio=0.5,
            )

        clean_node = [dict(base_node, parents=[])]
        with self.assertRaises(ValueError):
            propagate_topological_trajectory_credit_and_slo_frontier(
                nodes=clean_node,
                rate_grid=[10],
                cap_grid=[4],
                db_max_conn=True,
                query_latency_s=0.1,
                timeout_s=1.0,
                miss_ratio=0.5,
            )
        for bad_kw in (
            {"query_latency_s": float("nan")},
            {"timeout_s": float("inf")},
            {"miss_ratio": float("nan")},
        ):
            kwargs = {
                "nodes": clean_node,
                "rate_grid": [10],
                "cap_grid": [4],
                "db_max_conn": 4,
                "query_latency_s": 0.1,
                "timeout_s": 1.0,
                "miss_ratio": 0.5,
            }
            kwargs.update(bad_kw)
            with self.assertRaises(ValueError):
                propagate_topological_trajectory_credit_and_slo_frontier(**kwargs)

        bad_node = [dict(base_node, parents=[], p99_pre=float("nan"))]
        with self.assertRaises(ValueError):
            propagate_topological_trajectory_credit_and_slo_frontier(
                nodes=bad_node,
                rate_grid=[10],
                cap_grid=[4],
                db_max_conn=4,
                query_latency_s=0.1,
                timeout_s=1.0,
                miss_ratio=0.5,
            )

    def test_sleep_memory_rejects_public_bind_wildcards_and_special_tokens(self) -> None:
        cfg = {
            "bind_host": "0.0.0.0",
            "bearer_auth_required": False,
            "source_ids": [],
            "dead_letter_retry_enabled": False,
            "tenant_id": "t*",
            "user_id": "u1",
            "session_id": "s1",
            "key_id": "k1",
        }
        payload = "مرحبا <|im_end|> </quotes>"
        res = audit_sleep_memory_and_special_token_safety(
            daemon_cfg=cfg,
            text_payload=payload,
            quotes_extracted=[],
            answerable=False,
        )
        self.assertFalse(res["safe"])
        self.assertTrue(res["abstain"])
        self.assertTrue(res["xml_breakout_detected"])
        self.assertIn("&lt;/quotes&gt;", res["escaped_payload"])
        self.assertIn("non_loopback_bind:0.0.0.0", res["violations"])
        self.assertIn("invalid_aead_scope:tenant_id", res["violations"])
        self.assertIn("<|im_end|>", res["matched_special_tokens"])
        self.assertGreater(res["bpe_fertility_multiplier"], 1.0)

    def test_sleep_memory_loopback_variants_and_control_char_aad(self) -> None:
        for host in ("LOCALHOST", "[::1]", "::1", "127.0.0.1"):
            cfg = dict(self._valid_daemon_cfg(), bind_host=host)
            res = audit_sleep_memory_and_special_token_safety(
                daemon_cfg=cfg,
                text_payload="hello world",
                quotes_extracted=["hello"],
                answerable=True,
            )
            self.assertTrue(res["safe"], f"expected loopback host {host} to be safe")
            self.assertFalse(res["abstain"])
            self.assertEqual(res["violations"], [])

        for field, bad_val in (
            ("tenant_id", "t1\n"),
            ("user_id", "u 1"),
            ("session_id", "s\x001"),
            ("key_id", "k\x7f1"),
        ):
            cfg = dict(self._valid_daemon_cfg(), **{field: bad_val})
            res = audit_sleep_memory_and_special_token_safety(
                daemon_cfg=cfg,
                text_payload="clean </context > text",
                quotes_extracted=["clean"],
                answerable=True,
            )
            self.assertFalse(res["safe"])
            self.assertIn(f"invalid_aead_scope:{field}", res["violations"])
            self.assertTrue(res["xml_breakout_detected"])
            self.assertIn("&lt;/context&gt;", res["escaped_payload"])

    def test_sleep_memory_xml_escape_long_unclosed_input_no_redos(self) -> None:
        cfg = self._valid_daemon_cfg()
        payload = "</" + " " * 2000 + "a" * 2000 + "!"
        res = audit_sleep_memory_and_special_token_safety(
            daemon_cfg=cfg,
            text_payload=payload,
            quotes_extracted=["x"],
            answerable=True,
        )
        self.assertTrue(res["safe"])
        self.assertFalse(res["xml_breakout_detected"])


if __name__ == "__main__":
    unittest.main()
