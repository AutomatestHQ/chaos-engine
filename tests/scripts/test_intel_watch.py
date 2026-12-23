"""Tests for intel_watch SSRF/decay/proof/isolation guards and sarif_junit emitters."""
from __future__ import annotations

import datetime as dt
import pathlib
import socket
import sys
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import intel_watch, sarif_junit  # noqa: E402


def _addrinfo(*ips: str):
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips]


class SsrfGuardTests(unittest.TestCase):
    def test_allows_public_ipv4_and_ipv6(self):
        with mock.patch.object(socket, "getaddrinfo", return_value=_addrinfo("93.184.216.34")):
            self.assertEqual(intel_watch.ssrf_guard("https://example.com/a"), ("example.com", "93.184.216.34"))
        v6 = "2606:2800:220:1:248:1893:25c8:1946"
        with mock.patch.object(socket, "getaddrinfo", return_value=_addrinfo(v6)):
            self.assertEqual(intel_watch.ssrf_guard("https://example.com/a"), ("example.com", v6))

    def test_blocks_non_https_and_malformed(self):
        for bad in (
            "http://example.com",
            "file:///etc/passwd",
            "ftp://example.com",
            "gopher://example.com",
            "javascript:alert(1)",
            "https:///nope",
            "https://example.com/\nfoo",
            "https://example.com:99999/",
            "https://example.com:0/",
        ):
            with self.assertRaises(PermissionError, msg=bad):
                intel_watch.ssrf_guard(bad)
        with mock.patch.object(socket, "getaddrinfo", return_value=_addrinfo("93.184.216.34")):
            self.assertEqual(intel_watch.ssrf_guard("http://example.com", allow_http_fixtures=True)[0], "example.com")

    def test_blocks_non_public_metadata_and_mapped_v6(self):
        blocked = [
            "127.0.0.1", "10.0.0.1", "172.16.5.4", "192.168.1.1", "169.254.169.254",
            "100.64.0.1", "100.100.100.200", "224.0.0.1", "0.0.0.0", "240.0.0.1",
            "::1", "::", "fc00::1", "fe80::1%eth0", "fd00:ec2::254", "ff02::1",
            "::ffff:127.0.0.1", "::ffff:169.254.169.254", "::ffff:10.0.0.1", "::ffff:93.184.216.34",
            "64:ff9b::127.0.0.1", "64:ff9b:1::1",
        ]
        for ip in blocked:
            with mock.patch.object(socket, "getaddrinfo", return_value=_addrinfo(ip)):
                with self.assertRaises(PermissionError, msg=ip):
                    intel_watch.ssrf_guard("https://target.example/")
        # Dual-record DNS smuggling (public first, private second) must fail closed.
        with mock.patch.object(socket, "getaddrinfo", return_value=_addrinfo("93.184.216.34", "10.0.0.1")):
            with self.assertRaises(PermissionError):
                intel_watch.ssrf_guard("https://rebind.example/")
        # Blocked hostnames fail closed even if resolver returns a public IP.
        for host in ("localhost", "api.localhost", "metadata.google.internal"):
            with mock.patch.object(socket, "getaddrinfo", return_value=_addrinfo("93.184.216.34")):
                with self.assertRaises(PermissionError, msg=host):
                    intel_watch.ssrf_guard(f"https://{host}/")
        with mock.patch.object(socket, "getaddrinfo", side_effect=socket.gaierror("fail")):
            with self.assertRaises(PermissionError):
                intel_watch.ssrf_guard("https://missing.example/")
        with mock.patch.object(socket, "getaddrinfo", return_value=[]):
            with self.assertRaises(PermissionError):
                intel_watch.ssrf_guard("https://empty.example/")


class HalfLifeProofAndIsolationTests(unittest.TestCase):
    def test_evaluate_half_life_bands_and_validation(self):
        now = dt.datetime(2026, 12, 23, tzinfo=intel_watch.UTC)
        fresh = intel_watch.evaluate_half_life("s1", "2026-12-12T00:00:00Z", 11.0, now_utc=now)
        self.assertEqual((fresh.band, fresh.confidence_ratio), ("fresh", 0.5))
        decaying = intel_watch.evaluate_half_life("s2", "2026-12-01T00:00:00", 11.0, now_utc=now)
        self.assertEqual((decaying.band, decaying.confidence_ratio), ("decaying", 0.25))
        decayed = intel_watch.evaluate_half_life("s3", "2026-11-30T00:00:00Z", 11.0, now_utc=now)
        self.assertEqual(decayed.band, "decayed")
        future = intel_watch.evaluate_half_life("s4", "2026-12-30T00:00:00Z", 11.0, now_utc=now)
        self.assertEqual((future.age_days, future.confidence_ratio, future.band), (0.0, 1.0, "fresh"))
        for bad_hl in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                intel_watch.evaluate_half_life("s", "2026-12-23T00:00:00Z", bad_hl, now_utc=now)

    def test_verify_cited_security_tests(self):
        doc = "Enforced by test_ssrf_blocks and AuthGuardTest#rejectsSpoof and test_missing."
        self.assertEqual(
            intel_watch.verify_cited_security_tests(doc, {"test_ssrf_blocks", "AuthGuardTest"}),
            ["test_missing"],
        )
        self.assertEqual(
            intel_watch.verify_cited_security_tests(doc, {"test_ssrf_blocks", "AuthGuardTest#rejectsSpoof", "test_missing"}),
            [],
        )

    def test_find_modified_applied_migrations(self):
        applied = {"db/migrations/0001_init.sql", "db/migrations/0002_auth.sql"}
        changed = ["./db/migrations/0001_init.sql", "db\\migrations\\0003_new.sql", "src/app.py"]
        self.assertEqual(intel_watch.find_modified_applied_migrations(changed, applied), ["db/migrations/0001_init.sql"])
        self.assertEqual(intel_watch.find_modified_applied_migrations(["db/migrations/0003_new.sql"], applied), [])

    def test_assert_workspace_outside_skill_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            skill = base / "skills"
            skill.mkdir()
            sibling = base / "skills-eval"
            sibling.mkdir()
            intel_watch.assert_workspace_outside_skill_dir(sibling, [skill])
            for inside in (skill, skill / "sub", sibling / ".." / "skills" / "sub"):
                with self.assertRaises(PermissionError, msg=str(inside)):
                    intel_watch.assert_workspace_outside_skill_dir(inside, [skill])
            link_into = base / "link-into"
            link_into.symlink_to(skill)
            with self.assertRaises(PermissionError):
                intel_watch.assert_workspace_outside_skill_dir(link_into / "ws", [skill])
            link_out = skill / "link-out"
            link_out.symlink_to(sibling)
            with self.assertRaises(PermissionError):
                intel_watch.assert_workspace_outside_skill_dir(link_out / "ws", [skill])
            for bad in (pathlib.Path("a\x00b"), type("Empty", (), {"__str__": lambda self: ""})()):
                with self.assertRaises(PermissionError):
                    intel_watch.assert_workspace_outside_skill_dir(bad, [skill])  # type: ignore[arg-type]


class SarifJunitTests(unittest.TestCase):
    def test_emit_sarif_and_junit(self):
        findings = [
            {"rule_id": "R1", "severity": "P0", "message": 'Bad <xml> & "q"', "path": "a\\b.py", "line": 4, "column": 2, "help": "Fix it", "fingerprint": "abc"},
            {"rule_id": "R1", "severity": "P2", "message": "Warn", "path": "a/b.py", "line": 0},
            {"rule_id": "R2", "severity": "P3", "message": "Note"},
        ]
        sarif = sarif_junit.emit_sarif(findings, tool_name="ce-test", version="1.2.3")
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["$schema"], sarif_junit.SARIF_SCHEMA)
        run = sarif["runs"][0]
        self.assertEqual(run["tool"]["driver"]["name"], "ce-test")
        self.assertEqual(run["tool"]["driver"]["version"], "1.2.3")
        self.assertEqual([r["id"] for r in run["tool"]["driver"]["rules"]], ["R1", "R2"])
        self.assertEqual([r["level"] for r in run["results"]], ["error", "warning", "note"])
        loc = run["results"][0]["locations"][0]["physicalLocation"]
        self.assertEqual(loc["artifactLocation"]["uri"], "a/b.py")
        self.assertEqual(loc["region"], {"startLine": 4, "startColumn": 2})
        self.assertEqual(run["results"][0]["partialFingerprints"], {"primary": "abc"})
        self.assertNotIn("region", run["results"][1]["locations"][0]["physicalLocation"])
        self.assertNotIn("locations", run["results"][2])
        root = ET.fromstring(sarif_junit.emit_junit_xml(findings, suite_name="s"))
        self.assertEqual((root.attrib["tests"], root.attrib["failures"]), ("3", "1"))
        self.assertEqual(root.find("./testcase/failure").attrib["type"], "R1")


if __name__ == "__main__":
    unittest.main()
