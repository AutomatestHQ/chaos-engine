"""Unit tests for hosted-assistant bot-compat linter & safe export adapter (#1302)."""
from __future__ import annotations
from tests.support import ROOT, _mk, _rt, _wt
import json, sys
from pathlib import Path
import pytest
from runtime import skill_bot_compat as sbc  # noqa: E402
def _mk_skill(base: Path, name: str, desc: str, body: str = "Use this skill.\n", *, quoted: bool = True) -> Path:
 d = base / name; _mk(d)
 dv = f'"{desc}"' if quoted else desc
 _wt(d / "SKILL.md", f"---\nname: {name}\ndescription: {dv}\n---\n\n{body}")
 return d
def test_lint_flags_all_rules_and_privacy_bypasses(tmp_path: Path) -> None:
 bad = _mk_skill(tmp_path, "job-search", "Use when select tools, and.", 'See [card](../../cards/a.md "t"). Delete old files.\n', quoted=False)
 _wt(bad / "qa.yaml", "k: v\n")
 (bad / "templates").mkdir(); _wt(bad / "templates" / "a.txt", "same")
 (bad / "assets").mkdir(); _wt(bad / "assets" / "b.txt", "same")
 (bad / "references").mkdir()
 _wt(bad / "references" / "r.md", "See [x](..\\..\\out.md) deadbeef@github.com sk-0123456789abcdef0123 /home/alice/x\n")
 (bad / "scripts").mkdir(); _wt(bad / "scripts" / "__init__.py", "")
 _wt(bad / "assets" / "__init__.py", "")
 _wt(bad / "scripts" / "s.py", "from pathlib import Path\nR = Path(__file__).resolve().parents[3]\n")
 rep = sbc.lint_bot_compat(bad, reserved_names={"job-search"})
 errs, warns = "\n".join(rep["errors"]), "\n".join(rep["warnings"])
 assert not rep["ok"]
 for code in ("BOT-01", "BOT-02", "BOT-04", "BOT-05", "BOT-06", "BOT-07"):
  assert code in errs, f"missing {code}: {errs}"
 assert "BOT-07: email" in errs and "BOT-07: secret" in errs and "BOT-07: machine/home path" in errs and "BOT-09" in warns
 assert "__init__.py" not in errs  # empty files must not collide on SHA-256
 ptr = _mk_skill(tmp_path, "old-ptr", "Use when redirecting legacy callers to new-skill.", "Moved to `new-skill`.\n")
 assert any("BOT-08" in e for e in sbc.lint_bot_compat(ptr)["errors"])
def test_export_safety_frontmatter_and_100_file_cap(tmp_path: Path) -> None:
 src = _mk_skill(tmp_path, "my-skill", "Use when exporting canonical skill bundles. Do NOT use for CLI hooks.")
 _wt(src / "PROVENANCE.json", "{}")
 (src / "references").mkdir(); _wt(src / "references" / "big.txt", "x" * 102_500)
 (src / "assets").mkdir(); _wt(src / "assets" / "k.txt", "ok")
 with pytest.raises(ValueError): sbc.export_bot_skill(src, src, source_repo="o/r", commit_sha="1")
 with pytest.raises(ValueError): sbc.export_bot_skill(src, tmp_path, source_repo="o/r", commit_sha="1")
 with pytest.raises(ValueError): sbc.export_bot_skill(src, tmp_path / "out", source_repo="o/r", commit_sha="1", alias="bad\nname: evil", enforce_lint=False)
 clean = _mk_skill(tmp_path, "clean-skill", "Use when exporting clean skill bundles. Do NOT use elsewhere.")
 with pytest.raises(ValueError): sbc.export_bot_skill(clean, tmp_path / "out", source_repo="o/r", commit_sha="1", description_override="Use when sk-0123456789abcdef012345", enforce_lint=True)
 dst = tmp_path / "exported"
 prov = sbc.export_bot_skill(src, dst, source_repo="AutomatestHQ/chaos-engine", commit_sha="1489285b", alias="my-skill-v2", description_override='Use when handling "quoted" \\ text. Do NOT use elsewhere.', enforce_lint=False)
 assert prov["slug"] == "my-skill-v2"
 disk_md = _rt(dst / "SKILL.md")
 assert 'description: "Use when handling \\"quoted\\" \\\\ text. Do NOT use elsewhere."' in disk_md
 assert len(prov["dropped"]) == 2  # big.txt + root PROVENANCE.json
 disk_prov = json.loads(_rt(dst / "references" / "PROVENANCE.json"))
 assert disk_prov["commit_sha"] == "1489285b"
 many = _mk_skill(tmp_path, "many-skill", "Use when testing 100 file export cap. Do NOT use elsewhere.")
 (many / "references").mkdir()
 for i in range(99): _wt(many / "references" / f"{i:02d}.txt", f"f{i}")
 dst2 = tmp_path / "exp2"
 sbc.export_bot_skill(many, dst2, source_repo="o/r", commit_sha="1489285b")
 assert sum(1 for p in dst2.rglob("*") if p.is_file()) <= 100
def test_export_rejects_symlink_dest(tmp_path: Path) -> None:
 src = _mk_skill(tmp_path, "sym-skill", "Use when testing symlink destination refusal. Do NOT use elsewhere.")
 sym = tmp_path / "sym"
 try:
  sym.symlink_to(tmp_path)
 except OSError as exc:
  pytest.skip(f"symlink privilege unavailable: {exc}")
 with pytest.raises(ValueError): sbc.export_bot_skill(src, sym, source_repo="o/r", commit_sha="1")
def test_discover_skill_dirs_flat_store_with_skills_and_addons(tmp_path: Path) -> None:
 import importlib.util
 spec = importlib.util.spec_from_file_location("check_bot_compat_test", ROOT / "scripts/ci/check_bot_compat.py")
 assert spec and spec.loader
 mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
 sib = _mk_skill(tmp_path, "alpha-skill", "Use when testing flat store sibling discovery. Do NOT use elsewhere.")
 nested = _mk_skill(tmp_path / "skills", "beta-skill", "Use when testing skills subdir discovery. Do NOT use elsewhere.")
 addon = _mk_skill(tmp_path / "addons", "gamma-skill", "Use when testing addons subdir discovery. Do NOT use elsewhere.")
 got = mod.discover_skill_dirs(tmp_path)
 assert got == sorted([addon.resolve(), sib.resolve(), nested.resolve()]) or set(got) == {sib.resolve(), nested.resolve(), addon.resolve()}
def test_1302_policy_defaults_reserved_overlap_and_nondestructive_templates(tmp_path: Path) -> None:
 assert sbc.RESERVED_NAMES_PATH.is_file()
 res, aliases = sbc.load_reserved_names()
 assert "job-search" in res and aliases.get("job-search") == "job-search-pipeline"
 standalone = _mk_skill(tmp_path, "solo-skill", "Use when running a standalone task with no sibling overlap.")
 assert not any("BOT-12" in w for w in sbc.lint_bot_compat(standalone)["warnings"])
 assert any("BOT-12" in w for w in sbc.lint_bot_compat(standalone, overlapping_slugs={"solo-skill"})["warnings"])
 (standalone / "templates").mkdir(); _wt(standalone / "templates" / "a.txt", "tpl")
 dst = tmp_path / "exp-tpl"
 sbc.export_bot_skill(standalone, dst, source_repo="o/r", commit_sha="1489285b")
 assert (standalone / "templates" / "a.txt").is_file()  # non-destructive
 assert _rt(dst / "assets" / "templates" / "a.txt") == "tpl"
 bad_cfg = tmp_path / "bad.json"
 _wt(bad_cfg, '{"schema":"wrong/v99","reserved":[],"aliases":{}}')
 assert sbc.load_reserved_names(bad_cfg) == (sbc.DEFAULT_RESERVED_NAMES, sbc.DEFAULT_EXPORT_ALIASES)
 _wt(bad_cfg, '{"schema":"ce.reserved-names/v1","reserved":["a",1],"aliases":{"a":"b"}}')
 assert sbc.load_reserved_names(bad_cfg) == (sbc.DEFAULT_RESERVED_NAMES, sbc.DEFAULT_EXPORT_ALIASES)
 (standalone / "assets" / "templates").mkdir(parents=True); _wt(standalone / "assets" / "templates" / "a.txt", "collide")
 with pytest.raises(ValueError, match="remap collision"):
  sbc.export_bot_skill(standalone, tmp_path / "exp-col", source_repo="o/r", commit_sha="1489285b")
