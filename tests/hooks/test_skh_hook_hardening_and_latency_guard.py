#!/usr/bin/env python3
"""Unit tests for Wave SKH 10-host hook hardening & latency guard (#1602)."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harness" / "hooks"))
from skh_hook_hardening_and_latency_guard import (  # noqa: E402
    check_hook_latency_p95,
    evaluate_stop_hook_recursion,
    mint_session_skill_receipt,
    parse_live_skill_frontmatter,
    resolve_windows_python_fallback,
    verify_session_skill_receipt,
)


class SkhHookHardeningTests(unittest.TestCase):
    def test_win9009_stop_cap_receipt_isolation_and_latency(self) -> None:
        self.assertEqual(
            resolve_windows_python_fallback(r"C:\Users\dev\AppData\Local\Microsoft\WindowsApps\python3.exe", 0),
            ["py", "-3"],
        )
        self.assertEqual(
            resolve_windows_python_fallback("C:/Users/dev/AppData/Local/Microsoft/WindowsApps/python3.14.exe", 0),
            ["py", "-3"],
        )
        self.assertEqual(resolve_windows_python_fallback("python3", 9009), ["py", "-3"])
        self.assertEqual(resolve_windows_python_fallback("/usr/bin/python3", 0), ["/usr/bin/python3"])

        self.assertTrue(evaluate_stop_hook_recursion(0)["allow_continue"])
        self.assertTrue(evaluate_stop_hook_recursion(8)["allow_continue"])
        stop9 = evaluate_stop_hook_recursion(9)
        self.assertFalse(stop9["allow_continue"])
        self.assertEqual(stop9["exit_code"], 2)
        self.assertEqual(stop9["reason"], "STOP_HOOK_RECURSION_CAP_EXCEEDED")

        sha = "a" * 64
        r1 = mint_session_skill_receipt("sess-511", "caveman", sha)
        self.assertTrue(
            verify_session_skill_receipt(r1, active_session_id="sess-511", skill_slug="caveman", content_sha256=sha)
        )
        self.assertFalse(
            verify_session_skill_receipt(r1, active_session_id="sess-510", skill_slug="caveman", content_sha256=sha)
        )
        self.assertFalse(
            verify_session_skill_receipt("not-hex", active_session_id="sess-511", skill_slug="caveman", content_sha256=sha)
        )

        fm = parse_live_skill_frontmatter("---\nname: chaos-engine\ndescription: Use at task start.\n---\n# Body\n")
        self.assertEqual(fm["name"], "chaos-engine")
        with self.assertRaises(ValueError):
            parse_live_skill_frontmatter("---\nname: a\nname: b\n---\n")

        self.assertTrue(check_hook_latency_p95("linux", 31.0)["ok"])
        self.assertFalse(check_hook_latency_p95("linux", 35.0)["ok"])
        self.assertTrue(check_hook_latency_p95("windows", 64.8)["ok"])
        self.assertFalse(check_hook_latency_p95("macos", 42.0)["ok"])

    def test_security_and_input_validation_guards(self) -> None:
        with self.assertRaises(ValueError):
            evaluate_stop_hook_recursion(True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            evaluate_stop_hook_recursion(-1)
        with self.assertRaises(ValueError):
            mint_session_skill_receipt("sess|inject", "caveman", "a" * 64)
        with self.assertRaises(ValueError):
            mint_session_skill_receipt("sess-1", "caveman", "z" * 64)
        with self.assertRaises(ValueError):
            resolve_windows_python_fallback("python3\x00", 0)
        self.assertFalse(check_hook_latency_p95("linux", math.nan)["ok"])
        self.assertFalse(check_hook_latency_p95("linux", -1.0)["ok"])
        self.assertFalse(check_hook_latency_p95("linux", True)["ok"])  # type: ignore[arg-type]
        self.assertFalse(check_hook_latency_p95("plan9", 10.0)["ok"])


if __name__ == "__main__":
    unittest.main()
