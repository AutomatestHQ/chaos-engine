#!/usr/bin/env python3
"""Unit tests for verify_app_release_readiness.py (#1554)."""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "addons" / "secure-by-design" / "scripts" / "verify_app_release_readiness.py"


def _load_mod():
    spec = importlib.util.spec_from_file_location("verify_app_release_readiness", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_calver_bijection_and_repo_audit(tmp_path: Path) -> None:
    mod = _load_mod()
    code = mod.compute_version_code("4.20270101.0")
    assert code == 400365000
    assert mod.invert_version_code(400365000) == (4, date(2027, 1, 1), 0)

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "SIGNING_AND_RELEASE.md").write_text(
        "# Signing & Release\nCalVer versionCode apksigner SHA256SUMS.txt\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text(
        "# App\nSee [Signing](docs/SIGNING_AND_RELEASE.md).\n",
        encoding="utf-8",
    )
    res_dir = tmp_path / "app" / "src" / "main" / "res" / "drawable"
    res_dir.mkdir(parents=True)
    (res_dir / "ic_launcher_foreground.xml").write_text(
        '<vector><path android:fillColor="#C4162A"/></vector>\n',
        encoding="utf-8",
    )
    report = mod.audit_app_repo(tmp_path)
    assert report["ok"] is True
    assert report["errors"] == []


def test_repo_audit_fails_closed_on_violations(tmp_path: Path) -> None:
    mod = _load_mod()
    assert mod.audit_app_repo(tmp_path)["ok"] is False

    (tmp_path / "docs").mkdir()
    guide = tmp_path / "docs" / "SIGNING_AND_RELEASE.md"
    guide.write_text("CalVer only ghp_1234567890abcdef\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# No link\n", encoding="utf-8")
    res_dir = tmp_path / "res" / "drawable-anydpi-v26"
    res_dir.mkdir(parents=True)
    (res_dir / "ic_launcher_background.xml").write_text(
        '<vector><path android:fillColor="#005596"/></vector>\n',
        encoding="utf-8",
    )
    report = mod.audit_app_repo(tmp_path)
    assert report["ok"] is False
    errs = "\n".join(report["errors"])
    assert "versionCode" in errs
    assert "CWE-798" in errs
    assert "README.md" in errs
    assert "#005596" in errs


def test_calver_and_version_code_bounds() -> None:
    mod = _load_mod()
    with pytest.raises(ValueError):
        mod.compute_version_code("0.20270101.0")
    with pytest.raises(ValueError):
        mod.compute_version_code("1.20251231.0")
    with pytest.raises(ValueError):
        mod.invert_version_code(99_999_999)
    with pytest.raises(ValueError):
        mod.invert_version_code(2_100_000_001)
