import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime import error_scrubber, handoff_receipt, pre_done_review, spec_contract, vdc_verifier, verify_turn
from scripts.ci import file_budget


class SpecContractAndVdcTests(unittest.TestCase):
    def test_spec_contract_v2_and_mcp_parity_and_dry_run_law(self) -> None:
        doc = spec_contract.build_contract(ROOT)
        self.assertEqual(doc["contract_version"], "2.0")
        self.assertGreaterEqual(doc["tool_count"], 5)
        for cmd in doc["commands"]:
            self.assertTrue(cmd["dry_run"]["supported"])
            self.assertIn(cmd["dry_run"]["execution"], ("none", "analysis_only"))
        ok, errs = spec_contract.check_contract(ROOT)
        self.assertTrue(ok, errs)
        brief = spec_contract.brief_payload(doc)
        self.assertEqual(brief["status"], "ok")
        self.assertNotIn("commands", brief)

    def test_vdc_output_identity_and_not_measured_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "out.txt"
            p.write_text("hello", encoding="utf-8")
            ident = vdc_verifier.compute_output_identity(p)
            ok_row = vdc_verifier.verify_expect_identity(p, ident)
            self.assertTrue(ok_row.ok)
            self.assertEqual(ok_row.status, "measured")

            p.write_text("hello mutated", encoding="utf-8")
            stale_row = vdc_verifier.verify_expect_identity(p, ident)
            self.assertFalse(stale_row.ok)
            self.assertEqual(stale_row.attribution, "unresolved")

            missing_row = vdc_verifier.verify_expect_identity(Path(tmp) / "missing.txt", ident)
            self.assertFalse(missing_row.ok)
            self.assertEqual(missing_row.status, "not_measured")
            self.assertEqual(missing_row.attribution, "unresolved")

            fp = vdc_verifier.compute_head_tail_fingerprint(p, window=4)
            self.assertEqual(fp["size"], len("hello mutated"))
            self.assertEqual(len(fp["sha256_head_tail"]), 64)

            eval_bad = vdc_verifier.evaluate_vdc_rows([
                {"property": "fps", "expected": 30, "measured": None, "status": "not_measured", "ok": True, "provenance": "independent_measurement"},
                {"property": "visual_layout", "expected": "clean", "measured": None, "status": "unverified", "ok": True, "provenance": "specification"},
            ])
            self.assertFalse(eval_bad["ok"])
            self.assertTrue(eval_bad["block_blind_retry"])
            self.assertIn("visual_layout", eval_bad["unverified"])

    def test_vdc_wired_into_handoff_verify_turn_and_pre_done(self) -> None:
        rec = handoff_receipt.build(
            task="t1",
            head_sha="abc1234",
            coverage="complete",
            verified=[{"howObtained": "measured", "exit": 0, "status": "not_measured"}],
            output_identity="10:12345",
            unverified=["visual_pixel_fidelity"],
        )
        self.assertEqual(handoff_receipt.verification_status(rec), "failed")
        self.assertEqual(rec["outputIdentity"], "10:12345")

        passed, reasons = verify_turn.evaluate({
            "entry": True,
            "retrieve": "used",
            "gates": ["pre-done", "ethics-check"],
            "verification": [{"property": "size", "status": "not_measured", "ok": True}],
        })
        self.assertFalse(passed)
        self.assertTrue(any("not_measured" in r for r in reasons))

        pd_findings = pre_done_review.vdc_gate_findings({"unverified": ["visual_pixel_fidelity"]})
        self.assertTrue(any("pixels_not_inspected" in f for f in pd_findings))
        self.assertEqual(
            pre_done_review.vdc_gate_findings({"unverified": ["visual_pixel_fidelity"], "pixels_not_inspected": True}),
            [],
        )
        # Package-qualified import works without runtime on sys.path
        from harness.runtime import pre_done_review as pkg_pd, verify_turn as pkg_vt
        p_ok, _ = pkg_vt.evaluate({"entry": True, "retrieve": "used", "gates": ["pre-done", "ethics-check"], "verification": [{"property": "p", "status": "not_measured", "ok": True}]})
        self.assertFalse(p_ok)
        self.assertTrue(pkg_pd.vdc_gate_findings({"verification": [{"property": "p", "status": "not_measured", "ok": True}]}))

    def test_structured_failure_scrubber_try_validation_and_3state_probe(self) -> None:
        fail = error_scrubber.build_failure_document(
            exit_code=2,
            kind="input",
            code="CE_BAD_ARG",
            reason="bad_arg",
            message="Authorization: Bearer secret12345 failed",
            try_command="tool.py contract --token Bearer secret99999",
        )
        self.assertEqual(fail["status"], "failed")
        self.assertNotIn("secret12345", str(fail["error"]["message"]))
        self.assertNotIn("secret99999", str(fail["error"]["try_command"]))
        reg = spec_contract.default_registry()
        self.assertTrue(error_scrubber.validate_try_hint(reg.get_parser, "tool.py contract --json --check"))
        self.assertFalse(error_scrubber.validate_try_hint(reg.get_parser, "tool.py contract --not-a-real-flag"))

        miss = spec_contract.probe_capability("definitely_nonexistent_binary_ce_1250")
        self.assertEqual(miss["status"], "missing")
        unk = spec_contract.probe_capability(sys.executable, argv=["-c", "import sys; sys.exit(3)"])
        self.assertEqual(unk["status"], "unknown")
        avail = spec_contract.probe_capability(sys.executable, argv=["--version"])
        self.assertEqual(avail["status"], "available")

    def test_cli_contract_check_and_file_budget_sloc(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "harness/tool.py"), "contract", "--json", "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["contract_version"], "2.0")

        md = file_budget.format_shipped_sloc_markdown(ROOT)
        self.assertIn("`harness/`", md)
        self.assertIn("`installer/`", md)
        self.assertIn("`addons/`", md)


if __name__ == "__main__":
    unittest.main()
