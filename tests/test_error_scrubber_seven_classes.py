"""#1170 7-class error scrubber."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
from runtime.error_scrubber import scrub_sensitive_error as scrub
class ErrorScrubberTests(unittest.TestCase):
    def test_seven_classes(self):
        key = "AIza" + "B" * 35
        raw = (f"k={key} s=AQ.abc-123.x o=ya29.tok_en Authorization: Bearer abc.def== Basic dXNlcjpw "
               "GET https://api.example.com/v1?alt=json&key=SECRET1&sig=SIG2 at http://10.1.2.3:8080 "
               "via 192.168.0.9 and 172.20.1.1 and db.prod.internal:5432 and git.acme.corp")
        out = scrub(raw, max_chars=2000)
        for leak in (key, "AQ.abc", "ya29.tok", "abc.def", "dXNlcjpw", "SECRET1", "SIG2", "10.1.2.3", "192.168.0.9", "172.20.1.1", "prod.internal", "acme.corp"):
            self.assertNotIn(leak, out)
        self.assertIn("alt=json", out)
        self.assertIn("api.example.com", out)
        self.assertIn("172.32.0.1", scrub("172.32.0.1"))
    def test_html_collapse_and_cap(self):
        page = "HTTP 502 Bad Gateway\n<!DOCTYPE html><html><head><title> 502  Server Error </title></head><body>" + "x" * 5000 + "</body></html>"
        out = scrub(page)
        self.assertLessEqual(len(out), 240)
        self.assertIn("502", out)
        self.assertIn("Server Error", out)
        self.assertNotIn("xxxx", out)
        self.assertEqual(len(scrub("y" * 900, max_chars=100)), 100)
        self.assertEqual(scrub(None), "")
    def test_header_form_secrets_on_gate_path(self):
        from runtime.mcp_entry_gate_server import _scrub
        raw = (
            "fail Cookie: sid=COOKIESECRET\n"
            "X-API-Key: APIKEYSECRET\n"
            "X-Auth-Token: AUTHTOKSECRET\n"
            "X-CE-MCP-Token: MCPTOKSECRET\n"
            "Set-Cookie: id=SETCOOKIESECRET; HttpOnly\n"
            "Proxy-Authorization: Basic PROXYSECRET"
        )
        out = _scrub(raw, 2000)
        for leak in ("COOKIESECRET", "APIKEYSECRET", "AUTHTOKSECRET", "MCPTOKSECRET", "SETCOOKIESECRET", "PROXYSECRET"):
            self.assertNotIn(leak, out)
        self.assertIn("Cookie: <redacted>", out)
        self.assertIn("X-API-Key: <redacted>", out)
    def test_mcp_cli_wiring(self):
        from runtime import mcp_cli
        msg = mcp_cli._format_error(Path("/nonexistent-proj"), "s", "t", RuntimeError("boom ya29.zzz ?token=abc"))
        self.assertNotIn("ya29.zzz", msg)
        self.assertNotIn("=abc", msg)
if __name__ == "__main__":
    unittest.main()
