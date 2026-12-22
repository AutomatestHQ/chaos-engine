"""Unit tests for addons/secure-by-design/scripts/verify_e2e_security_posture.py."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "addons" / "secure-by-design" / "scripts" / "verify_e2e_security_posture.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("verify_e2e_security_posture", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MOD = _load_module()


def _clean_har() -> dict:
    return {
        "log": {
            "version": "1.2",
            "entries": [
                {
                    "request": {
                        "method": "GET",
                        "url": "https://app.example.test/dashboard",
                        "headers": [{"name": "Origin", "value": "https://app.example.test"}],
                    },
                    "response": {
                        "status": 200,
                        "headers": [
                            {"name": "Content-Type", "value": "text/html; charset=utf-8"},
                            {"name": "Content-Security-Policy", "value": "default-src 'self'; frame-ancestors 'none'"},
                            {"name": "Strict-Transport-Security", "value": "max-age=31536000; includeSubDomains"},
                            {"name": "X-Content-Type-Options", "value": "nosniff"},
                            {"name": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
                            {"name": "Permissions-Policy", "value": "camera=()"},
                            {
                                "name": "Set-Cookie",
                                "value": "__Host-sid=abc; HttpOnly; Secure; SameSite=Strict; Path=/",
                            },
                        ],
                        "content": {"text": "<html>ok</html>"},
                    },
                }
            ],
        }
    }


class TestE2ESecurityPosture(unittest.TestCase):
    def test_clean_har_passes(self) -> None:
        report = MOD.analyze_posture(har_doc=_clean_har(), repo_owned=True)
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["scan_posture"], "design-only")
        self.assertEqual(report["classification"], "unconfirmed")
        self.assertEqual(report["counts"]["total"], 0)

    def test_unowned_repo_stops(self) -> None:
        report = MOD.analyze_posture(har_doc=_clean_har(), repo_owned=False)
        self.assertEqual(report["verdict"], "STOP")
        self.assertEqual(report["scan_posture"], "stop")
        self.assertEqual(report["classification"], "stop")

    def test_classify_confirmed_requires_independent_second_pass(self) -> None:
        r_writer = MOD.analyze_posture(
            har_doc=_clean_har(),
            repo_owned=True,
            verifier_is_writer=True,
            second_pass_verified=True,
        )
        self.assertEqual(r_writer["classification"], "unconfirmed")
        r_confirmed = MOD.analyze_posture(
            har_doc=_clean_har(),
            repo_owned=True,
            verifier_is_writer=False,
            second_pass_verified=True,
        )
        self.assertEqual(r_confirmed["classification"], "confirmed")

    def test_headers_auth_cache_and_mixed_content(self) -> None:
        har = {
            "log": {
                "entries": [
                    {
                        "request": {
                            "method": "POST",
                            "url": "https://app.example.test/api/login",
                            "headers": [],
                        },
                        "response": {
                            "status": 200,
                            "headers": [{"name": "Content-Type", "value": "text/html"}],
                            "content": {"text": ""},
                        },
                    },
                    {
                        "request": {
                            "method": "GET",
                            "url": "http://cdn.example.test/app.js",
                            "headers": [{"name": "Referer", "value": "https://app.example.test/"}],
                        },
                        "response": {
                            "status": 200,
                            "headers": [{"name": "X-Content-Type-Options", "value": "nosniff"}],
                            "content": {"text": ""},
                        },
                    },
                ]
            }
        }
        report = MOD.analyze_posture(har_doc=har, repo_owned=True)
        rule_ids = {f["rule_id"] for f in report["findings"]}
        for expected in (
            "MISSING-CSP",
            "MISSING-HSTS",
            "MISSING-NOSNIFF",
            "MISSING-FRAME-GUARD",
            "MISSING-REFERRER-POLICY",
            "MISSING-PERMISSIONS-POLICY",
            "AUTH-MISSING-NO-STORE",
            "MIXED-CONTENT",
        ):
            self.assertIn(expected, rule_ids)

    def test_cookie_attributes_and_prefixes(self) -> None:
        har = {
            "log": {
                "entries": [
                    {
                        "request": {"method": "GET", "url": "https://app.example.test/", "headers": []},
                        "response": {
                            "status": 200,
                            "headers": [
                                {"name": "Strict-Transport-Security", "value": "max-age=31536000"},
                                {"name": "X-Content-Type-Options", "value": "nosniff"},
                                {"name": "Set-Cookie", "value": "sid=1; SameSite=None"},
                                {"name": "Set-Cookie", "value": "__Host-s=1; HttpOnly; Secure; SameSite=Lax; Domain=example.test; Path=/"},
                                {"name": "Set-Cookie", "value": "__Secure-s=1; HttpOnly; SameSite=Lax"},
                            ],
                            "content": {"text": ""},
                        },
                    }
                ]
            }
        }
        report = MOD.analyze_posture(har_doc=har, repo_owned=True)
        rule_ids = {f["rule_id"] for f in report["findings"]}
        self.assertIn("COOKIE-MISSING-HTTPONLY", rule_ids)
        self.assertIn("COOKIE-MISSING-SECURE", rule_ids)
        self.assertIn("COOKIE-SAMESITE-NONE-INSECURE", rule_ids)
        self.assertIn("COOKIE-HOST-PREFIX-INVALID", rule_ids)
        self.assertIn("COOKIE-SECURE-PREFIX-INVALID", rule_ids)

    def test_cors_wildcard_and_reflected_credentials(self) -> None:
        har = {
            "log": {
                "entries": [
                    {
                        "request": {
                            "method": "GET",
                            "url": "https://api.example.test/a",
                            "headers": [{"name": "Origin", "value": "https://evil.example.test"}],
                        },
                        "response": {
                            "status": 200,
                            "headers": [
                                {"name": "Strict-Transport-Security", "value": "max-age=31536000"},
                                {"name": "X-Content-Type-Options", "value": "nosniff"},
                                {"name": "Access-Control-Allow-Origin", "value": "*"},
                                {"name": "Access-Control-Allow-Credentials", "value": "true"},
                            ],
                            "content": {"text": ""},
                        },
                    },
                    {
                        "request": {
                            "method": "GET",
                            "url": "https://api.example.test/b",
                            "headers": [{"name": "Origin", "value": "https://evil.example.test"}],
                        },
                        "response": {
                            "status": 200,
                            "headers": [
                                {"name": "Strict-Transport-Security", "value": "max-age=31536000"},
                                {"name": "X-Content-Type-Options", "value": "nosniff"},
                                {"name": "Access-Control-Allow-Origin", "value": "https://evil.example.test"},
                                {"name": "Access-Control-Allow-Credentials", "value": "true"},
                            ],
                            "content": {"text": ""},
                        },
                    },
                ]
            }
        }
        report = MOD.analyze_posture(har_doc=har, repo_owned=True)
        rule_ids = {f["rule_id"] for f in report["findings"]}
        self.assertIn("CORS-WILDCARD-CREDENTIALS", rule_ids)
        self.assertIn("CORS-REFLECTED-CREDENTIALS", rule_ids)

    def test_browser_exposure_and_stack_trace(self) -> None:
        fake_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.sigvalue"
        har = {
            "log": {
                "entries": [
                    {
                        "request": {"method": "GET", "url": "https://app.example.test/app.js.map?token=redacted", "headers": []},
                        "response": {
                            "status": 200,
                            "headers": [
                                {"name": "Strict-Transport-Security", "value": "max-age=31536000"},
                                {"name": "X-Content-Type-Options", "value": "nosniff"},
                            ],
                            "content": {"text": "Traceback (most recent call last):\n  File 'x.py', line 1"},
                        },
                    }
                ]
            }
        }
        bundle = {
            "pageUrl": "https://app.example.test/",
            "localStorage": {"auth": fake_jwt},
            "sessionStorage": {"api": "AbCdEfGhIjKlMnOpQrStUvWx123456"},
            "console": [{"level": "log", "text": f"debug Bearer {fake_jwt}"}],
        }
        report = MOD.analyze_posture(har_doc=har, browser_bundle=bundle, repo_owned=True)
        rule_ids = {f["rule_id"] for f in report["findings"]}
        self.assertIn("SENSITIVE-QUERY-PARAM", rule_ids)
        self.assertIn("EXPOSED-SOURCEMAP", rule_ids)
        self.assertIn("LEAKED-STACK-TRACE", rule_ids)
        self.assertIn("STORAGE-JWT-SECRET", rule_ids)
        self.assertIn("STORAGE-HIGH-ENTROPY-SECRET", rule_ids)
        self.assertIn("CONSOLE-SECRET-LEAK", rule_ids)

    def test_oracle_matrix_verification(self) -> None:
        matrix = {
            "rules": [
                {"id": "unauth", "role": "anon", "method": "GET", "path": "/api/me", "expected_statuses": [401], "observed_status": 401},
                {"id": "bola", "role": "user-b", "method": "GET", "path": "/api/orders/1", "expected_statuses": [403, 404], "observed_status": 200},
            ]
        }
        report = MOD.analyze_posture(oracle_matrix=matrix, repo_owned=True)
        self.assertEqual(report["verdict"], "FAIL")
        self.assertEqual(report["counts"]["matrix_failed"], 1)
        self.assertEqual(report["findings"][0]["rule_id"], "AUTHZ-MATRIX-MISMATCH")

    def test_cli_formats_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            har_path = Path(tmp) / "capture.har"
            har_path.write_text(json.dumps(_clean_har()), encoding="utf-8")

            # Clean pass -> exit 0, text <= 15 lines
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = MOD.main(["--har", str(har_path), "--format", "text", "--repo-owned"])
            self.assertEqual(rc, 0)
            self.assertLessEqual(len(buf.getvalue().splitlines()), 15)

            # Unowned -> exit 2
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = MOD.main(["--har", str(har_path), "--format", "text"])
            self.assertEqual(rc, 2)

            # Failing matrix -> exit 1 + SARIF 2.1.0 + CTRF
            matrix_path = Path(tmp) / "matrix.json"
            matrix_path.write_text(
                json.dumps({
                    "rules": [
                        {"id": "bfla", "role": "viewer", "method": "DELETE", "path": "/api/admin", "expected_statuses": [403], "observed_status": 200}
                    ]
                }),
                encoding="utf-8",
            )
            sarif_buf = io.StringIO()
            with contextlib.redirect_stdout(sarif_buf):
                rc = MOD.main(["--oracle-matrix", str(matrix_path), "--format", "sarif", "--repo-owned"])
            self.assertEqual(rc, 1)
            sarif = json.loads(sarif_buf.getvalue())
            self.assertEqual(sarif["version"], "2.1.0")
            self.assertEqual(len(sarif["runs"][0]["results"]), 1)

            ctrf_buf = io.StringIO()
            with contextlib.redirect_stdout(ctrf_buf):
                rc = MOD.main(["--oracle-matrix", str(matrix_path), "--format", "ctrf", "--repo-owned"])
            self.assertEqual(rc, 1)
            ctrf = json.loads(ctrf_buf.getvalue())
            self.assertEqual(ctrf["results"]["summary"]["failed"], 1)

            # Missing inputs -> exit 2
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc = MOD.main(["--repo-owned"])
            self.assertEqual(rc, 2)

    def test_adv_r1_redos_malformed_cors_and_newline_sanitization(self) -> None:
        import time

        # Bounded ReDoS scan completes in < 0.25s on adversarial repetition
        t0 = time.monotonic()
        rep_redos = MOD.analyze_posture(
            har_doc=_clean_har() | {"log": {"entries": [{"request": {"method": "GET", "url": "/"}, "response": {"status": 200, "headers": [], "content": {"text": "System.AException: " * 2000}}}]}},
            repo_owned=True,
        )
        self.assertLess(time.monotonic() - t0, 0.25)
        self.assertNotIn("LEAKED-STACK-TRACE", {f["rule_id"] for f in rep_redos["findings"]})
        # Malformed JSON types raise ValueError cleanly (no AttributeError/TypeError)
        for bad in ({"log": [1]}, {"log": {"entries": 42}}, {"log": {"entries": [{"request": "bad"}]}}):
            with self.assertRaises(ValueError):
                MOD.analyze_posture(har_doc=bad, repo_owned=True)
        with self.assertRaises(ValueError):
            MOD.analyze_posture(oracle_matrix={"rules": 123}, repo_owned=True)
        for bad_status in (1e309, 200.9, True, "abc"):
            with self.assertRaises(ValueError):
                MOD.analyze_posture(har_doc={"log": {"entries": [{"request": {"method": "GET", "url": "/"}, "response": {"status": bad_status}}]}}, repo_owned=True)
        # Console text None does not crash
        rep_none = MOD.analyze_posture(browser_bundle={"console": [{"text": None}]}, repo_owned=True)
        self.assertEqual(rep_none["verdict"], "PASS")
        # CORS null+credentials flagged; same-origin allowed; cross-origin case-insensitive flagged
        origin = "https://" + "api.example.test"
        cors_null = MOD.analyze_posture(
            har_doc={"log": {"entries": [{"request": {"method": "GET", "url": f"{origin}/x", "headers": []}, "response": {"status": 200, "headers": [{"name": "Access-Control-Allow-Origin", "value": "null"}, {"name": "Access-Control-Allow-Credentials", "value": "true"}]}}]}},
            repo_owned=True,
        )
        self.assertIn("CORS-NULL-CREDENTIALS", {f["rule_id"] for f in cors_null["findings"]})
        cors_same = MOD.analyze_posture(
            har_doc={"log": {"entries": [{"request": {"method": "GET", "url": f"{origin}/x", "headers": [{"name": "Origin", "value": origin}]}, "response": {"status": 200, "headers": [{"name": "Access-Control-Allow-Origin", "value": origin}, {"name": "Access-Control-Allow-Credentials", "value": "true"}]}}]}},
            repo_owned=True,
        )
        self.assertNotIn("CORS-REFLECTED-CREDENTIALS", {f["rule_id"] for f in cors_same["findings"]})
        # Newlines in cookie names cannot break <=15 line format_text contract
        inj_headers = [{"name": "Set-Cookie", "value": f"s{i}\nINJ=1"} for i in range(6)]
        rep_inj = MOD.analyze_posture(
            har_doc={"log": {"entries": [{"request": {"method": "GET", "url": f"{origin}/x", "headers": []}, "response": {"status": 200, "headers": inj_headers}}]}},
            repo_owned=True,
        )
        self.assertLessEqual(len(MOD.format_text(rep_inj).splitlines()), 15)


if __name__ == "__main__":
    unittest.main()
