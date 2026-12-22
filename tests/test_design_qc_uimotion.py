"""#1206 UXM-CE-E1 design_qc uimotion static checks."""
from __future__ import annotations
import subprocess, sys, tempfile, unittest
from pathlib import Path

QC = Path(__file__).resolve().parents[1] / "addons/design-skills/scripts/design_qc.py"

class UiMotionTests(unittest.TestCase):
    def _run(self, css: str, *extra: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "a.css"
            f.write_text(css, encoding="utf-8")
            return subprocess.run([sys.executable, str(QC), "uimotion", str(f), *extra], capture_output=True, text=True, check=False)

    def test_reduced_zero_s_and_waiver(self) -> None:
        r = self._run("@media (prefers-reduced-motion: reduce) { .a { transition-duration: 0s; } }")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("UI-REDUCED-ZERO-S", r.stdout)
        ok = self._run("@media (prefers-reduced-motion: reduce) { .a { transition-duration: 0.01ms; } }")
        self.assertEqual(ok.returncode, 0, ok.stdout)
        w = self._run("@media (prefers-reduced-motion: reduce) { .a { /* design-qc: allow */ transition-duration: 0ms; } }")
        self.assertEqual(w.returncode, 0, w.stdout)

    def test_bidi_origin_and_rtl_mirror(self) -> None:
        bad = self._run(".u { transform: scaleX(0.95); transform-origin: left; }")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("UI-BIDI-ORIGIN", bad.stdout)
        ok = self._run(".u { transform: scaleX(0.95); transform-origin: left; } [dir='rtl'] .u { transform-origin: right; }")
        self.assertEqual(ok.returncode, 0, ok.stdout)

    def test_undamped_shake_and_damped_pass(self) -> None:
        bad = self._run("@keyframes err-shake { 0% { transform: translateX(0px); } 25% { transform: translateX(-8px); } 50% { transform: translateX(8px); } 75% { transform: translateX(-8px); } 100% { transform: translateX(0px); } }")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("UI-UNDAMPED-SHAKE", bad.stdout)
        ok = self._run("@keyframes err-shake { 0% { transform: translateX(11px); } 33% { transform: translateX(-7px); } 66% { transform: translateX(3.5px); } 100% { transform: translateX(0px); } }")
        self.assertEqual(ok.returncode, 0, ok.stdout)

    def test_strict_hover_flag(self) -> None:
        css = ".btn:hover { opacity: 0.9; }"
        self.assertEqual(self._run(css).returncode, 0)
        bad = self._run(css, "--strict-hover")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("UI-UNGATED-HOVER", bad.stdout)
        ok = self._run("@media (hover: hover) and (pointer: fine) { .btn:hover { opacity: 0.9; } }", "--strict-hover")
        self.assertEqual(ok.returncode, 0, ok.stdout)

if __name__ == "__main__":
    unittest.main()
