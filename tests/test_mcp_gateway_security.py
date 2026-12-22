"""MCP gateway URI, auth strip, slash, Host/Origin (#1191)."""
from __future__ import annotations
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import mcp_gateway as gw

class McpGatewayTests(unittest.TestCase):
    def test_hardening(self):
        self.assertEqual(gw.normalize_uri("%33"), "3")
        self.assertNotIn("Authorization", gw.strip_authorization({"Authorization": "Bearer x"}, True))
        with self.assertRaises(ValueError):
            gw.reject_path_slashes("a/b")
        with self.assertRaises(ValueError):
            gw.reject_undeclared({"q": 1, "extra": 2}, {"q"})
        self.assertEqual(gw.host_origin_status("evil.example", "https://localhost"), 421)
        self.assertEqual(gw.host_origin_status("localhost", "http://localhost"), 200)
        self.assertEqual(gw.host_origin_status("localhost", "https://localhost.evil.example"), 421)
        with self.assertRaises(ValueError):
            gw.reject_circular_mount(["a", "a"])
