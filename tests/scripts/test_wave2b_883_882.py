"""Tests for Wave 2B (#883 REQs 1,3,4,5 and #882 REQs 1,2,3,5,6)."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from runtime.repo_layout import references_root, runtime_root, skills_root  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Wave2BDocsAndNoticesTests(unittest.TestCase):
    def test_third_party_notices_credits_cnp_review_and_craft_anything(self) -> None:
        text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for needle in (
            "cnp-review",
            "302aaed5ea5c1f6f7a7dcfcfda36a00ff807adac",
            "Poshan Pandey",
            "trailofbits/skills",
            "garrytan/gstack",
            "imbue-ai/vet",
            "ksimback/tech-debt-skill",
            "craft-anything",
            "MIT OR Apache-2.0",
            "ad20226ceb151c5d43390d03b6dbf214de514845",
        ):
            self.assertIn(needle, text)

    def test_new_cards_exist_within_byte_caps_and_indexed(self) -> None:
        sroot = skills_root(ROOT)
        cards = {
            "security-audit/references/review-method.md": 4608,
            "security-audit/references/review-logic-and-data.md": 4608,
            "security-audit/references/review-auth-and-agents.md": 4608,
            "engineering-craft/references/change-review-method.md": 4608,
            "engineering-craft/references/finding-contract.md": 4608,
            "engineering-craft/references/bug-hunt-delta.md": 4608,
            "incident-rca/references/variant-search.md": 2560,
            "explore/references/recovery-evidence.md": 4608,
            "test-engineering/references/characterization-and-parity.md": 4608,
            "test-engineering/references/traffic-to-spec.md": 4608,
        }
        for rel, cap in cards.items():
            path = sroot / rel
            self.assertTrue(path.is_file(), rel)
            self.assertLessEqual(path.stat().st_size, cap, f"{rel} exceeded {cap}B")

        idx = json.loads((ROOT / "harness" / "manifests" / "harness-index.json").read_text(encoding="utf-8"))
        indexed_paths = {row["path"] for row in idx.get("references", [])}
        for rel in cards:
            self.assertIn(f"skills/{rel}", indexed_paths)

    def test_threat_model_ci_hardening_and_zero_tests_ran(self) -> None:
        sroot = skills_root(ROOT)
        tm = (sroot / "architect/references/08-security-by-design.md").read_text(encoding="utf-8")
        for term in ("Exposure", "Actors", "Boundaries", "Wanted / unwanted", "owner yes"):
            self.assertIn(term, tm)

        gha = (sroot / "ci-cd/references/github-actions-workflows.md").read_text(encoding="utf-8")
        for term in ("env:", "Cache & artifact", "Self-hosted runners", "AI review jobs", "fail closed"):
            self.assertIn(term, gha)

        flake = (sroot / "test-engineering/references/test-report-flake.md").read_text(encoding="utf-8")
        for term in ("Zero-tests-ran is not green", "Exits `5`", "--passWithNoTests", "failIfNoTests"):
            self.assertIn(term.lower(), flake.lower())

    def test_legacy_recovery_and_conduct_links(self) -> None:
        sroot = skills_root(ROOT)
        char = (sroot / "test-engineering/references/characterization-and-parity.md").read_text(encoding="utf-8")
        self.assertIn("differential", char)
        self.assertIn("specified", char)
        self.assertIn("outside-check", char)

        rec = (sroot / "explore/references/recovery-evidence.md").read_text(encoding="utf-8")
        for label in ("observed", "derived", "inferred", "Observer/Implementer"):
            self.assertIn(label, rec)

        conduct = (references_root(ROOT) / "ethical-conduct.md").read_text(encoding="utf-8")
        self.assertIn("analyze, rebuild, or test software we do not own", conduct)
        self.assertIn("Rights receipt (`rights-receipt/v1`)", conduct)


class HarToOpenApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load(
            "har_to_openapi_test",
            skills_root(ROOT) / "test-engineering" / "scripts" / "har_to_openapi.py",
        )

    def _canary_har(self) -> dict:
        can_cookie = "CANARY_COOKIE_SECRET_1"
        can_auth = "Bearer CANARY_AUTH_SECRET_2"
        can_body = "CANARY_BODY_SECRET_3"
        can_userinfo = "CANARY_USER:CANARY_PASS"
        base_url = f"https://{can_userinfo}@api.example.test/v1/orders"
        return {
            "log": {
                "version": "1.2",
                "entries": [
                    {
                        "request": {
                            "method": "POST",
                            "url": f"{base_url}/101?include=items",
                            "cookies": [{"name": "sid", "value": can_cookie}],
                            "headers": [
                                {"name": "Authorization", "value": can_auth},
                                {"name": "X-Request-Id", "value": "req-1"},
                            ],
                            "postData": {
                                "text": json.dumps({
                                    "order_id": 101,
                                    "note": can_body,
                                    "lines": [{"sku": "A1", "coupon": "SAVE10"}],
                                })
                            },
                        },
                        "response": {
                            "status": 200,
                            "headers": [{"name": "Content-Type", "value": "application/json"}],
                            "content": {"text": json.dumps({"ok": True, "secret_val": can_body})},
                        },
                    },
                    {
                        "request": {
                            "method": "POST",
                            "url": f"{base_url}/102?include=items&promo=1",
                            "cookies": [{"name": "sid", "value": can_cookie}],
                            "headers": [{"name": "Authorization", "value": can_auth}],
                            "postData": {
                                "text": json.dumps({
                                    "order_id": 102,
                                    "lines": [{"sku": "B2"}],
                                })
                            },
                        },
                        "response": {
                            "status": 200,
                            "headers": [{"name": "Content-Type", "value": "application/json"}],
                            "content": {"text": json.dumps({"ok": True})},
                        },
                    },
                    {
                        "request": {
                            "method": "POST",
                            "url": f"{base_url}/103",
                            "cookies": [{"name": "sid", "value": can_cookie}],
                            "headers": [{"name": "Authorization", "value": can_auth}],
                            "postData": {
                                "text": json.dumps({
                                    "order_id": 103,
                                    "lines": [{"sku": "C3"}],
                                })
                            },
                        },
                        "response": {
                            "status": 200,
                            "headers": [],
                            "content": {"text": json.dumps({"ok": True})},
                        },
                    },
                ],
            }
        }

    def test_refuses_unscrubbed_cookie_or_auth_by_default(self) -> None:
        with self.assertRaises(ValueError):
            self.mod.har_to_openapi(self._canary_har())

    def test_strips_canaries_and_infers_required_and_array_rules(self) -> None:
        spec = self.mod.har_to_openapi(self._canary_har(), strip_secrets=True)
        dumped = json.dumps(spec, sort_keys=True)
        for canary in (
            "CANARY_COOKIE_SECRET_1",
            "CANARY_AUTH_SECRET_2",
            "CANARY_BODY_SECRET_3",
            "CANARY_USER",
            "CANARY_PASS",
            "SAVE10",
        ):
            self.assertNotIn(canary, dumped)

        self.assertEqual("3.1.0", spec["openapi"])
        self.assertIn("inferred from 3 samples, not an authoritative contract", spec["info"]["description"])
        op = spec["paths"]["/v1/orders/{id}"]["post"]
        self.assertEqual(3, op["x-observed-samples"])
        req_schema = op["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(["lines", "order_id"], req_schema["required"])
        self.assertNotIn("note", req_schema["required"])
        item_schema = req_schema["properties"]["lines"]["items"]
        self.assertNotIn("required", item_schema)

        spec_again = self.mod.har_to_openapi(self._canary_har(), strip_secrets=True)
        self.assertEqual(json.dumps(spec, sort_keys=True), json.dumps(spec_again, sort_keys=True))

    def test_scrubs_secrets_in_query_strings_and_json_keys(self) -> None:
        q_secret = "CANARY_QUERY_TOKEN_987654"
        jwt_key = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0"
        har = {
            "log": {
                "version": "1.2",
                "entries": [
                    {
                        "request": {
                            "method": "GET",
                            "url": f"https://api.example.test/items?api_key={q_secret}&page=1",
                            "headers": [],
                            "postData": {
                                "text": json.dumps({
                                    "order_id": 1,
                                    q_secret: "x",
                                    "Bearer CANARY_BEARER_KEY": True,
                                    jwt_key: 1,
                                })
                            },
                        },
                        "response": {"status": 200, "headers": [], "content": {"text": "{}"}},
                    }
                ],
            }
        }
        spec = self.mod.har_to_openapi(har)
        dumped = json.dumps(spec, sort_keys=True)
        for sec in (q_secret, "CANARY_BEARER_KEY", jwt_key):
            self.assertNotIn(sec, dumped)
        props = spec["paths"]["/items"]["get"]["requestBody"]["content"]["application/json"]["schema"]["properties"]
        self.assertIn("order_id", props)


class ParityLedgerCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load(
            "parity_ledger_check_test",
            skills_root(ROOT) / "test-engineering" / "scripts" / "parity_ledger_check.py",
        )
        cls.pre_done = _load("pre_done_review_test", runtime_root(ROOT) / "pre_done_review.py")

    def _valid_ledger(self) -> dict:
        return {
            "rows": [
                {
                    "expectation_id": "EXP-1",
                    "behavior": "CLI rejects invalid flag with exit 2",
                    "owner": "cli.parser",
                    "case_kind": "bad-input",
                    "min_proof_level": "component",
                    "proof_level": "e2e",
                    "verifier": "pytest tests/test_cli.py::test_bad_flag",
                    "verifier_result": "pass",
                    "status": "met",
                    "reason": "verified against legacy transcript",
                },
                {
                    "expectation_id": "EXP-2",
                    "behavior": "Graceful SIGTERM shutdown flushes buffer",
                    "owner": "cli.shutdown",
                    "case_kind": "shutdown",
                    "min_proof_level": "e2e",
                    "status": "not_met",
                    "reason": "pending handler hook",
                },
                {
                    "expectation_id": "EXP-3",
                    "behavior": "Legacy audit log upload",
                    "owner": "cli.audit",
                    "case_kind": "cancel",
                    "min_proof_level": "prod-like",
                    "status": "not_yet_testable",
                    "reason": "staging sink unprovisioned",
                },
            ]
        }

    def test_valid_ledger_passes(self) -> None:
        self.assertEqual([], self.mod.validate_ledger(self._valid_ledger()))

    def test_fails_closed_on_missing_field_bad_level_low_proof_or_no_verifier(self) -> None:
        missing = self._valid_ledger()
        del missing["rows"][1]["reason"]
        self.assertTrue(any("reason" in e for e in self.mod.validate_ledger(missing)))

        unknown_lvl = self._valid_ledger()
        unknown_lvl["rows"][0]["min_proof_level"] = "magic"
        self.assertTrue(any("unknown min_proof_level" in e for e in self.mod.validate_ledger(unknown_lvl)))

        low_proof = self._valid_ledger()
        low_proof["rows"][0]["min_proof_level"] = "e2e"
        low_proof["rows"][0]["proof_level"] = "unit"
        self.assertTrue(any("below min_proof_level" in e for e in self.mod.validate_ledger(low_proof)))

        no_result = self._valid_ledger()
        no_result["rows"][0]["verifier_result"] = "fail"
        self.assertTrue(any("verifier_result" in e for e in self.mod.validate_ledger(no_result)))

    def test_pre_done_optional_parity_ledger_integration(self) -> None:
        base_obs = {"proofs": [{"id": "pytest", "ran": True}]}
        self.assertEqual([], self.pre_done.mechanical_problems(base_obs))

        ok_obs = {**base_obs, "parity_ledger": self._valid_ledger()}
        self.assertEqual([], self.pre_done.mechanical_problems(ok_obs))

        bad_ledger = self._valid_ledger()
        bad_ledger["rows"][0]["proof_level"] = "unit"
        bad_ledger["rows"][0]["min_proof_level"] = "contract"
        bad_obs = {**base_obs, "parity_ledger": bad_ledger}
        findings = self.pre_done.mechanical_problems(bad_obs)
        self.assertTrue(any(item.startswith("parity-ledger:") for item in findings), findings)

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ledger.json"
            p.write_text(json.dumps(self._valid_ledger()), encoding="utf-8")
            path_obs = {**base_obs, "parity_ledger_path": str(p)}
            self.assertEqual([], self.pre_done.mechanical_problems(path_obs))


if __name__ == "__main__":
    unittest.main()
