"""Issue 384: rtlcss hits only files that declare RTL."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QC = ROOT / "addons/design-skills/scripts/design_qc.py"
FIX = ROOT / "tests/fixtures/design-413/rtl"

CASES = {"physical-prop.html": "physical-prop", "dir-selector.css": "physical-prop", "scale-flip.html": "scale-flip", "root-dir.html": "root-dir", "mixed-digits.html": "mixed-digits", "unisolated-sign.html": "unisolated-sign", }

def rtlcss(path: Path) -> tuple[int, list[str]]:
    proc = subprocess.run([sys.executable, str(QC), "rtlcss", str(path)], capture_output=True, text=True, check=False, )
    data = json.loads(proc.stdout)
    rules = [hit.rsplit(" ", 1)[-1] for hit in data.get("hits", [])]
    return proc.returncode, rules

def test_each_rtl_fixture_yields_only_its_rule() -> None:
    for name, rule in CASES.items():
        code, rules = rtlcss(FIX / name)
        assert rules == [rule], (name, rules)
        assert code == 1

def test_clean_arabic_page_has_zero_hits() -> None:
    code, rules = rtlcss(FIX / "clean-ar.html")
    assert rules == []
    assert code == 0

def test_clean_english_page_has_zero_hits() -> None:
    code, rules = rtlcss(FIX / "clean-en.html")
    assert rules == []
    assert code == 0
