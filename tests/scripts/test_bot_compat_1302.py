"""Unit tests for hosted-assistant bot-compat linter & safe export adapter (#1302)."""
from __future__ import annotations
import json, sys
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import skill_bot_compat as sbc  # noqa: E402
def _mk_skill(base: Path, name: str, desc: str, body: str = "Use this skill.\n", *, quoted: bool = True) -> Path:
    d = base / name; d.mkdir(parents=True, exist_ok=True)
    dv = f'"{desc}"' if quoted else desc
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {dv}\n---\n\n{body}", encoding="utf-8")
    return d
def test_lint_flags_all_rules_and_catches_hex_secret_email_bypass(tmp_path: Path) -> None:
    bad = _mk_skill(tmp_path, "job-search", "Use when select tools, and.", "See [card](../../cards/a.md). Delete old files.\n", quoted=False)
    (bad / "qa.yaml").write_text("k: v\n", encoding="utf-8")
    (bad / "templates").mkdir(); (bad / "templates" / "a.txt").write_text("same", encoding="utf-8")
    (bad / "assets").mkdir(); (bad / "assets" / "b.txt").write_text("same", encoding="utf-8")
    (bad / "references").mkdir(); (bad / "references" / "r.md").write_text("See [x](../../out.md) and deadbeef@company.com and sk-0123456789abcdef0123\n", encoding="utf-8")
    (bad / "scripts").mkdir(); (bad / "scripts" / "s.py").write_text("from pathlib import Path\nR = Path(__file__).resolve().parents[3]\n", encoding="utf-8")
    rep = sbc.lint_bot_compat(bad, reserved_names={"job-search"})
    errs, warns = "\n".join(rep["errors"]), "\n".join(rep["warnings"])
    assert not rep["ok"]
    for code in ("BOT-01", "BOT-02", "BOT-04", "BOT-05", "BOT-06", "BOT-07"):
        assert code in errs, f"missing {code}: {errs}"
    assert "BOT-07: email" in errs and "BOT-07: secret" in errs and "BOT-09" in warns
    ptr = _mk_skill(tmp_path, "old-ptr", "Use when redirecting legacy callers to new-skill.", "Moved to `new-skill`.\n")
    assert any("BOT-08" in e for e in sbc.lint_bot_compat(ptr)["errors"])
def test_export_safety_frontmatter_and_100_file_cap(tmp_path: Path) -> None:
    src = _mk_skill(tmp_path, "my-skill", "Use when exporting canonical skill bundles. Do NOT use for CLI hooks.")
    (src / "references").mkdir(); (src / "references" / "PROVENANCE.json").write_text("{}", encoding="utf-8")
    (src / "references" / "big.txt").write_text("x" * 102_500, encoding="utf-8")
    (src / "assets").mkdir(); (src / "assets" / "k.txt").write_text("ok", encoding="utf-8")
    with pytest.raises(ValueError): sbc.export_bot_skill(src, src, source_repo="o/r", commit_sha="1")
    with pytest.raises(ValueError): sbc.export_bot_skill(src, tmp_path, source_repo="o/r", commit_sha="1")
    sym = tmp_path / "sym"; sym.symlink_to(tmp_path)
    with pytest.raises(ValueError): sbc.export_bot_skill(src, sym, source_repo="o/r", commit_sha="1")
    with pytest.raises(ValueError): sbc.export_bot_skill(src, tmp_path / "out", source_repo="o/r", commit_sha="1", alias="bad\nname: evil", enforce_lint=False)
    with pytest.raises(ValueError): sbc.export_bot_skill(src, tmp_path / "out", source_repo="o/r", commit_sha="1", description_override="a\nb", enforce_lint=False)
    dst = tmp_path / "exported"
    prov = sbc.export_bot_skill(src, dst, source_repo="AutomatestHQ/chaos-engine", commit_sha="1489285b", alias="my-skill-v2", description_override='Use when handling "quoted" \\ text. Do NOT use elsewhere.')
    assert prov["slug"] == "my-skill-v2"
    disk_md = (dst / "SKILL.md").read_text(encoding="utf-8")
    assert 'description: "Use when handling \\"quoted\\" \\\\ text. Do NOT use elsewhere."' in disk_md
    assert len(prov["dropped"]) == 2  # big.txt + incoming PROVENANCE.json
    disk_prov = json.loads((dst / "references" / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert disk_prov["commit_sha"] == "1489285b"
    # 99 root files sorting before SKILL.md + SKILL.md + PROVENANCE.json must cap at <= 100
    many = _mk_skill(tmp_path, "many-skill", "Use when testing 100 file export cap. Do NOT use elsewhere.")
    (many / "references").mkdir()
    for i in range(99): (many / "references" / f"{i:02d}.txt").write_text(f"f{i}", encoding="utf-8")
    dst2 = tmp_path / "exp2"
    sbc.export_bot_skill(many, dst2, source_repo="o/r", commit_sha="1489285b")
    assert sum(1 for p in dst2.rglob("*") if p.is_file()) <= 100
