"""Unit tests for hosted-assistant bot-compat linter & canonical export adapter (#1302)."""
from __future__ import annotations
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import skill_bot_compat as sbc  # noqa: E402
def _mk_skill(base: Path, name: str, desc: str, body: str = "Use this skill.\n") -> Path:
    d = base / name; d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f'---\nname: {name}\ndescription: "{desc}"\n---\n\n{body}', encoding="utf-8")
    return d
def test_lint_flags_bad_desc_layout_ext_link_guard_pointer_and_ignores_sha(tmp_path: Path) -> None:
    bad = _mk_skill(
        tmp_path, "job-search", "Select and probe tools, and.",
        "See [card](../../cards/a.md). Delete old files.\nPin: 1489285b8361db29dcd61447f1b4a341e2ddbf13\n",
    )
    (bad / "qa.yaml").write_text("k: v\n", encoding="utf-8")
    (bad / "templates").mkdir(); (bad / "templates" / "a.txt").write_text("same", encoding="utf-8")
    (bad / "assets").mkdir(); (bad / "assets" / "b.txt").write_text("same", encoding="utf-8")
    rep = sbc.lint_bot_compat(bad, reserved_names={"job-search"})
    errs = "\n".join(rep["errors"])
    assert not rep["ok"]
    for code in ("BOT-01", "BOT-02", "BOT-04", "BOT-05", "BOT-06"):
        assert code in errs, f"missing {code}: {errs}"
    assert "BOT-07" not in errs  # git SHA must not trigger privacy error
    ptr = _mk_skill(tmp_path, "old-ptr", "Use when redirecting legacy callers to new-skill.", "Moved to `new-skill`.\n")
    assert any("BOT-08" in e for e in sbc.lint_bot_compat(ptr)["errors"])
def test_export_bot_skill_canonicalizes_dedupes_and_writes_provenance(tmp_path: Path) -> None:
    src = _mk_skill(tmp_path, "my-skill", "Use when exporting canonical skill bundles. Do NOT use for CLI hooks.")
    (src / "qa.yaml").write_text("q: 1\n", encoding="utf-8")
    (src / "templates").mkdir(); (src / "templates" / "t.txt").write_text("hello", encoding="utf-8")
    (src / "assets" / "templates").mkdir(parents=True)
    (src / "assets" / "templates" / "t.txt").write_text("hello", encoding="utf-8")
    (src / "references").mkdir(); (src / "references" / "big.txt").write_text("x" * 102_500, encoding="utf-8")
    dst = tmp_path / "exported"
    prov = sbc.export_bot_skill(src, dst, source_repo="AutomatestHQ/chaos-engine", commit_sha="1489285b", alias="my-skill-v2")
    assert prov["slug"] == "my-skill-v2"
    assert (dst / "references" / "qa.yaml").is_file()
    assert (dst / "assets" / "templates" / "t.txt").is_file()
    assert not (dst / "templates" / "t.txt").exists()
    assert len(prov["dropped"]) == 2  # big.txt + duplicate
    disk_prov = json.loads((dst / "references" / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert disk_prov["commit_sha"] == "1489285b"
