"""Issue 383: named unslop hits, one fixture per rule."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QC = ROOT / "addons/design-skills/scripts/design_qc.py"
FIX = ROOT / "tests/fixtures/design-413/unslop"

RULES = ("pulse-loop", "hover-scale", "coloured-glow", "hue-wash", "arbitrary-px", "ui-exclamation", "ui-emoji", )

def unslop(path: Path) -> tuple[int, list[str]]:
    proc = subprocess.run([sys.executable, str(QC), "unslop", str(path)], capture_output=True, text=True, check=False, )
    data = json.loads(proc.stdout)
    rules = [hit.rsplit(" ", 1)[-1] for hit in data.get("hits", [])]
    return proc.returncode, rules

def test_each_rule_fixture_yields_only_that_hit() -> None:
    for rule in RULES:
        matches = list(FIX.glob(f"{rule}.*"))
        assert len(matches) == 1, rule
        code, rules = unslop(matches[0])
        assert rules == [rule], (matches[0].name, rules)
        assert code == 1

def test_clean_fixture_yields_zero_hits() -> None:
    code, rules = unslop(FIX / "clean.html")
    assert rules == []
    assert code == 0

def test_allow_comment_suppresses_the_line(tmp_path: Path) -> None:
    page = tmp_path / "allowed.html"
    page.write_text('<div class="animate-pulse"></div> <!-- design-qc: allow -->\n', encoding="utf-8")
    code, rules = unslop(page)
    assert rules == []
    assert code == 0

def test_legacy_gradient_text_still_hits(tmp_path: Path) -> None:
    page = tmp_path / "legacy.css"
    page.write_text(".title { background-clip: text; }\n", encoding="utf-8")
    code, rules = unslop(page)
    assert rules == ["gradient-text"]
    assert code == 1
