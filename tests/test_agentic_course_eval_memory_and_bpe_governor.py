"""Unit tests for ADR-CFC-CE-001 agentic course eval, memory, and BPE governor."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

_MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "addons"
    / "course-studio"
    / "scripts"
    / "agentic_course_eval_memory_and_bpe_governor.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "agentic_course_eval_memory_and_bpe_governor", _MODULE_PATH
)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)

MAX_SKILL_ARCHIVE_BYTES = _MOD.MAX_SKILL_ARCHIVE_BYTES
audit_sleep_memory_and_special_token_safety = _MOD.audit_sleep_memory_and_special_token_safety
evaluate_nanodollar_pareto_and_lifecycle_gate = _MOD.evaluate_nanodollar_pareto_and_lifecycle_gate
propagate_topological_trajectory_credit_and_slo_frontier = (
    _MOD.propagate_topological_trajectory_credit_and_slo_frontier
)
validate_skill_registry_package = _MOD.validate_skill_registry_package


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
            for lic in (
                "CC-BY-NC-SA-4.0",
                "CC-BY-NC",
                "GPL-3.0-only",
                "GPLv3",
                "LGPL-2.1",
                "AGPL-3.0-or-later",
                "SSPL-1.0",
                "MPL-2.0",
                "EUPL-1.2",
                "BUSL-1.1",
                "POLYFORM-SMALL-BUSINESS-1.0.0",
                "NOASSERTION",
                "MIT OR GPL-3.0-only",
                "MIT AND AGPL-3.0-only",
                "Apache-2.0 OR CC-BY-NC-4.0",
                "(MIT AND (Apache-2.0 OR SSPL-1.0))",
            ):
                fm = dict(self._valid_frontmatter(), license=lic)
                res = validate_skill_registry_package(
                    frontmatter=fm,
                    archive_members=["SKILL.md"],
                    extract_root=tmp,
                    commit_sha="d" * 40,
                    byte_total=512,
                )
                self.assertFalse(res["valid"], f"expected license {lic!r} to be blocked")
                self.assertIn(f"forbidden_license:{lic.upper()}", res["violations"])

    def test_skill_registry_strict_frontmatter_and_archive_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fm = dict(
                self._valid_frontmatter(),
                name="   ",
                description="\t\n",
                license=None,
                metadata="not-a-mapping",
            )
            fm["allowed-tools"] = "read_file"
            res = validate_skill_registry_package(
                frontmatter=fm,
                archive_members=["SKILL.md"],
                extract_root=tmp,
                commit_sha="e" * 40,
                byte_total=128,
            )
            self.assertFalse(res["valid"])
            for key in ("name", "description", "license", "metadata", "allowed-tools"):
                self.assertIn(key, res["missing_keys"])
            self.assertEqual(res["license"], "")
            self.assertIn("license_empty", res["violations"])
            self.assertNotIn("forbidden_license:NONE", res["violations"])

            for bad_members in ("SKILL.md", b"SKILL.md", bytearray(b"SKILL.md")):
                with self.assertRaises(TypeError):
                    validate_skill_registry_package(
                        frontmatter=self._valid_frontmatter(),
                        archive_members=bad_members,  # type: ignore[arg-type]
                        extract_root=tmp,
                        commit_sha="e" * 40,
                        byte_total=128,
                    )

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
        for bad_rate in (-0.01, 1.01):
            with self.assertRaises(ValueError):
                evaluate_nanodollar_pareto_and_lifecycle_gate(dict(base, pass_rate=bad_rate), valid_cand)
            with self.assertRaises(ValueError):
                evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, pass_rate=bad_rate))
            with self.assertRaises(ValueError):
                evaluate_nanodollar_pareto_and_lifecycle_gate(base, dict(valid_cand, flip_rate=bad_rate))

    def test_nanodollar_gate_holds_zero_candidate_passes(self) -> None:
        base = dict(self._valid_base_eval(), passes=0, pass_rate=0.0)
        cand = dict(base, trials=3, flip_rate=0.0)
        res = evaluate_nanodollar_pareto_and_lifecycle_gate(base, cand)
        self.assertEqual(res["verdict"], "HOLD")
        self.assertIn("zero_candidate_passes", res["reasons"])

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

        dup_nodes = [dict(base_node, parents=[]), dict(base_node, parents=[])]
        with self.assertRaisesRegex(ValueError, "duplicate node id"):
            propagate_topological_trajectory_credit_and_slo_frontier(
                nodes=dup_nodes,
                rate_grid=[10],
                cap_grid=[4],
                db_max_conn=4,
                query_latency_s=0.1,
                timeout_s=1.0,
                miss_ratio=0.5,
            )

        orphan_nodes = [dict(base_node, parents=["missing"])]
        with self.assertRaisesRegex(ValueError, "unknown parent node"):
            propagate_topological_trajectory_credit_and_slo_frontier(
                nodes=orphan_nodes,
                rate_grid=[10],
                cap_grid=[4],
                db_max_conn=4,
                query_latency_s=0.1,
                timeout_s=1.0,
                miss_ratio=0.5,
            )

        for bad_decay in (-0.1, 1.1):
            with self.assertRaisesRegex(ValueError, "decay"):
                propagate_topological_trajectory_credit_and_slo_frontier(
                    nodes=[dict(base_node, parents=[], decay=bad_decay)],
                    rate_grid=[10],
                    cap_grid=[4],
                    db_max_conn=4,
                    query_latency_s=0.1,
                    timeout_s=1.0,
                    miss_ratio=0.5,
                )

        for bad_cap in (True, 0, -4):
            with self.assertRaises(ValueError):
                propagate_topological_trajectory_credit_and_slo_frontier(
                    nodes=clean_node,
                    rate_grid=[10],
                    cap_grid=[bad_cap],
                    db_max_conn=4,
                    query_latency_s=0.1,
                    timeout_s=1.0,
                    miss_ratio=0.5,
                )

        for bad_rate in (True, -1):
            with self.assertRaises(ValueError):
                propagate_topological_trajectory_credit_and_slo_frontier(
                    nodes=clean_node,
                    rate_grid=[bad_rate],
                    cap_grid=[4],
                    db_max_conn=4,
                    query_latency_s=0.1,
                    timeout_s=1.0,
                    miss_ratio=0.5,
                )

        timeout_res = propagate_topological_trajectory_credit_and_slo_frontier(
            nodes=clean_node,
            rate_grid=[10],
            cap_grid=[16],
            db_max_conn=16,
            query_latency_s=0.1,
            timeout_s=0.05,
            miss_ratio=0.5,
        )
        self.assertEqual(timeout_res["frontier"][0]["sim_5xx"], 1)
        self.assertFalse(timeout_res["frontier"][0]["slo_pass"])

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
        for payload in ("</" + " " * 2000 + "a" * 2000 + "!", "</" * 2000):
            res = audit_sleep_memory_and_special_token_safety(
                daemon_cfg=cfg,
                text_payload=payload,
                quotes_extracted=["x"],
                answerable=True,
            )
            self.assertTrue(res["safe"])
            self.assertFalse(res["xml_breakout_detected"])

    def test_sleep_memory_strict_booleans_sources_aad_obfuscation_xml_and_arabic(self) -> None:
        for bad_bool in ("false", "0", "true", 1):
            cfg = dict(
                self._valid_daemon_cfg(),
                bearer_auth_required=bad_bool,
                dead_letter_retry_enabled=bad_bool,
            )
            res = audit_sleep_memory_and_special_token_safety(cfg, "ok", ["ok"], True)
            self.assertFalse(res["safe"])
            self.assertIn("bearer_auth_missing", res["violations"])
            self.assertIn("dead_letter_retry_disabled", res["violations"])

        for bad_sources in ("src-1", b"src-1", bytearray(b"src-1"), [], [""], ["  "], [123], ["ok", " "]):
            cfg = dict(self._valid_daemon_cfg(), source_ids=bad_sources)
            res = audit_sleep_memory_and_special_token_safety(cfg, "ok", ["ok"], True)
            self.assertFalse(res["safe"])
            self.assertIn("empty_source_ids_sql_guard", res["violations"])

        for field, bad_val in (
            ("tenant_id", None),
            ("user_id", 123),
            ("session_id", "s\u200b1"),
            ("key_id", "k\u202e1"),
        ):
            cfg = dict(self._valid_daemon_cfg(), **{field: bad_val})
            res = audit_sleep_memory_and_special_token_safety(cfg, "ok", ["ok"], True)
            self.assertFalse(res["safe"])
            self.assertIn(f"invalid_aead_scope:{field}", res["violations"])
            self.assertNotIn("None", res["scope_aad"])

        cfg = self._valid_daemon_cfg()
        for obf_payload, expected_tok in (
            ("hi <|\u200bim_end|>!", "<|im_end|>"),
            ("hi <|\x00im_start|>!", "<|im_start|>"),
            ("hi \uff1c\uff5cim_end\uff5c\uff1e!", "<|im_end|>"),
            ("hi <|\ufe0fim_end|>!", "<|im_end|>"),
            ("hi <|\U000e0100im_end|>!", "<|im_end|>"),
        ):
            res = audit_sleep_memory_and_special_token_safety(cfg, obf_payload, ["hi"], True)
            self.assertFalse(res["safe"])
            self.assertIn(expected_tok, res["matched_special_tokens"])

        for xml_payload, expected_fragment in (
            ('x </quotes id="1"> y', '&lt;/quotes id="1"&gt;'),
            ("x </\u200bquotes> y", "&lt;/quotes&gt;"),
            ("x <\u200b/quotes> y", "&lt;/quotes&gt;"),
            ("x <!-- secret --> y", "&lt;!-- secret --&gt;"),
            ("x <!\u200b-- secret --\u200b> y", "&lt;!-- secret --&gt;"),
            ("x <![CDATA[raw]]> y", "&lt;![CDATA[raw]]&gt;"),
            ("x <![\u200bCDATA[raw]]\u200b> y", "&lt;![CDATA[raw]]&gt;"),
            ("x </quotes\x00> y", "&lt;/quotes&gt;"),
        ):
            res = audit_sleep_memory_and_special_token_safety(cfg, xml_payload, ["x"], True)
            self.assertTrue(res["xml_breakout_detected"])
            self.assertIn(expected_fragment, res["escaped_payload"])

        ext_arabic = "\u0645\u0750\u0870\ufb50\ufe70"
        res_ar = audit_sleep_memory_and_special_token_safety(cfg, ext_arabic, [ext_arabic], True)
        self.assertEqual(res_ar["arabic_chars"], 5)
        self.assertGreater(res_ar["bpe_fertility_multiplier"], 1.0)

    def test_skill_registry_blocks_dual_separators_nfkc_cf_and_licenseref(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for bad_lic in (
                "MIT/GPL-3.0",
                "GPL-3.0/MIT",
                "MIT,GPL-3.0",
                "MIT;AGPL-3.0",
                "MIT+GPL-3.0",
                "\u200bGPL-3.0",
                "\uff27\uff30\uff2c-3.0",
                "LicenseRef-GPL-3.0",
            ):
                fm = dict(self._valid_frontmatter(), license=bad_lic)
                res = validate_skill_registry_package(
                    frontmatter=fm,
                    archive_members=["SKILL.md"],
                    extract_root=tmp,
                    commit_sha="d" * 40,
                    byte_total=512,
                )
                self.assertFalse(res["valid"], f"expected license {bad_lic!r} to be blocked")
                self.assertTrue(
                    any(v.startswith("forbidden_license:") for v in res["violations"]),
                    f"expected forbidden_license for {bad_lic!r}, got {res['violations']}",
                )


if __name__ == "__main__":
    unittest.main()
