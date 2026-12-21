"""Issue 360: cmap coverage. Missing fontTools or font exits 2."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "addons/design-skills/scripts/glyph_coverage.py"
ARABIC = (ROOT / "tests/fixtures/design-413/glyph/arabic.txt").read_text(encoding="utf-8").strip()

def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False)

def _load():
    spec = importlib.util.spec_from_file_location("glyph_coverage_360", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

def _install_fake(cmap_for) -> None:
    ttlib = types.ModuleType("fontTools.ttLib")

    class TTFont:
        def __init__(self, path: str) -> None:
            self.path = Path(path)

        def getBestCmap(self) -> dict[int, int]:
            return {code: code for code in cmap_for(self.path)}

        def close(self) -> None:
            return None

    ttlib.TTFont = TTFont
    package = types.ModuleType("fontTools")
    package.ttLib = ttlib
    sys.modules["fontTools"] = package
    sys.modules["fontTools.ttLib"] = ttlib

def test_missing_font_or_fonttools_is_unverified(tmp_path: Path) -> None:
    present = tmp_path / "present.ttf"
    present.write_bytes(b"not-a-font")
    missing = tmp_path / "missing.ttf"
    for path in (present, missing):
        proc = _cli("--font", str(path), "--text", ARABIC)
        assert proc.returncode == 2, proc.stdout
        folded = proc.stdout.casefold()
        assert "unverified" in folded
        assert "verified" not in folded.replace("unverified", "")

def test_presence_check_does_not_say_verified(tmp_path: Path) -> None:
    present = tmp_path / "present.ttf"
    present.write_bytes(b"not-a-font")
    proc = _cli("--font", str(present), "--text", ARABIC)
    assert proc.returncode != 0
    assert "verified" not in proc.stdout.casefold().replace("unverified", "")

def test_latin_cmap_fails_with_uncovered_count(tmp_path: Path, capsys) -> None:
    font = tmp_path / "latin.ttf"
    font.write_bytes(b"LATIN")
    _install_fake(lambda path: set(range(32, 127)) if b"LATIN" in path.read_bytes() else set())
    code = _load().main(["--font", str(font), "--text", ARABIC])
    out = capsys.readouterr().out
    assert code == 1
    assert "uncovered" in out.casefold()
    assert str(len(set(ARABIC))) in out
    assert "shaping" in out.casefold()
    assert "bidi" in out.casefold()

def test_arabic_cmap_passes_without_verified_label(tmp_path: Path, capsys) -> None:
    font = tmp_path / "arabic.ttf"
    font.write_bytes(b"ARABIC")
    covered = {ord(char) for char in ARABIC}

    def cmap_for(path: Path) -> set[int]:
        if b"ARABIC" in path.read_bytes():
            return set(covered)
        return set(range(32, 127))

    _install_fake(cmap_for)
    code = _load().main(["--font", str(font), "--text", ARABIC])
    out = capsys.readouterr().out
    assert code == 0
    assert "verified" not in out.casefold()
    assert "shaping" in out.casefold()
    assert "bidi" in out.casefold()
