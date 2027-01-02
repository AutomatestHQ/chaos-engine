"""Unit tests for scripts/ci/aib_presence_gate.py (AIB-CE-E1, #1534)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "aib_presence_gate.py"
_SPEC = importlib.util.spec_from_file_location("aib_presence_gate", _MOD_PATH)
assert _SPEC and _SPEC.loader
g = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = g
_SPEC.loader.exec_module(g)


class TestAibPresenceGate(unittest.TestCase):
    def test_all(self) -> None:
        self.assertEqual(len(g.S), 9)
        self.assertEqual(len(g.PRIMITIVES), 10)
        self.assertTrue(g.beam("think", True)["static"])
        self.assertTrue(g.beam("tool", True)["aria_busy"])
        self.assertFalse(g.beam("ok")["aria_busy"])
        self.assertFalse(g.beam("idle")["aria_busy"])
        self.assertEqual(g.TOK, {"dark": "#FF3B4D", "light": "#C8192E"})
        self.assertTrue(g.ctx(0.9)["alert"])
        self.assertEqual(g.ctx(0.9)["tag"], "CE-EPOCH")
        self.assertFalse(g.ctx(0.89)["alert"])
        self.assertEqual(g.ctx(0.89)["tag"], "OK")
        with self.assertRaises(ValueError):
            g.ctx(-0.1)
        for b in g.BAD:
            self.assertFalse(g.spdx_ok(b))
        for bypass in ("bencho-pro", "cc-by-nc-4.0", "libraries.dev-model-1.8", "MIT OR Commons-Clause", "unverified_license"):
            self.assertFalse(g.spdx_ok(bypass))
        self.assertFalse(g.spdx_ok("   "))
        self.assertTrue(g.spdx_ok("Apache-2.0"))
        self.assertTrue(g.audio_peak_ok(-1.5, 27525))
        self.assertFalse(g.audio_peak_ok(-1.0, 27525))
        self.assertFalse(g.audio_peak_ok(-2.0, 28000))
        self.assertTrue(g.inline_png_ok(49152))
        self.assertFalse(g.inline_png_ok(49153))


if __name__ == "__main__":
    unittest.main()
