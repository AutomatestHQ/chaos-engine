"""REQ-8 notice ledger: marked inventory rows need URL and copyright holder."""

from __future__ import annotations

from pathlib import Path

from scripts.ci.check_notices import main

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/notice-389"
NAMED = ("Nutlope/hallmark", "wondelai/skills", "jamalmohafil/claude-skills", "owl-listener/designer-skills", "example/cc-by-source", )

def test_absent_notice_names_the_upstream() -> None:
    code = main(["--root", str(FIXTURES / "absent")])
    assert code == 1
    text = _stderr(["--root", str(FIXTURES / "absent")])
    for name in NAMED:
        assert name in text
    assert "example/unmarked-tool" not in text

def test_url_without_copyright_holder_fails() -> None:
    text = _stderr(["--root", str(FIXTURES / "url-only")])
    assert main(["--root", str(FIXTURES / "url-only")]) == 1
    assert "Nutlope/hallmark" in text
    assert "https://github.com/Nutlope/hallmark" in text

def test_url_and_copyright_holder_pass() -> None:
    assert main(["--root", str(FIXTURES / "present")]) == 0

def test_bad_inventory_table_fails_closed() -> None:
    text = _stderr(["--root", str(FIXTURES / "bad-table")])
    assert main(["--root", str(FIXTURES / "bad-table")]) == 1
    assert "parse error" in text

def test_current_tree_passes() -> None:
    assert main(["--root", str(ROOT)]) == 0

def _stderr(argv: list[str]) -> str:
    import io
    from contextlib import redirect_stderr

    buffer = io.StringIO()
    with redirect_stderr(buffer):
        main(argv)
    return buffer.getvalue()
