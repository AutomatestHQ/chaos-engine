#!/usr/bin/env python3
"""Default sealed-release readiness gate & CalVer <-> versionCode bijection (#1554)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

EPOCH = date(2026, 1, 1)
CALVER_RE = re.compile(r"^([1-9][0-9]*)\.([0-9]{4})([0-9]{2})([0-9]{2})\.([0-9]{1,3})$")
SECRET_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|(?<![A-Za-z0-9])(?:ghp_|github_pat_|chp_|chci_)[A-Za-z0-9_]{8,}"
)
BANNED_SAPPHIRE_RE = re.compile(r"#005596\b", re.IGNORECASE)
REQUIRED_DOC_TOKENS = ("CalVer", "versionCode", "apksigner", "SHA256SUMS.txt")
MIN_VERSION_CODE = 100_000_000
MAX_VERSION_CODE = 2_100_000_000


def compute_version_code(calver: str) -> int:
    """Convert CalVer ``<major>.<YYYYMMDD>.<idx>`` into deterministic Android versionCode."""
    match = CALVER_RE.fullmatch(str(calver or "").strip())
    if not match:
        raise ValueError(f"invalid CalVer format: {calver!r}")
    major = int(match.group(1))
    year, month, day = int(match.group(2)), int(match.group(3)), int(match.group(4))
    idx = int(match.group(5))
    if idx < 0 or idx > 999:
        raise ValueError(f"CalVer build index out of range [0, 999]: {idx}")
    release_day = date(year, month, day)
    days = (release_day - EPOCH).days
    if days < 0:
        raise ValueError(f"CalVer date precedes epoch {EPOCH.isoformat()}: {release_day.isoformat()}")
    if days > 99_999:
        raise ValueError(f"CalVer date exceeds versionCode range: {release_day.isoformat()}")
    code = major * 100_000_000 + days * 1_000 + idx
    if code < MIN_VERSION_CODE or code > MAX_VERSION_CODE:
        raise ValueError(f"computed versionCode {code} outside [{MIN_VERSION_CODE}, {MAX_VERSION_CODE}]")
    return code


def invert_version_code(code: int) -> tuple[int, date, int]:
    """Invert deterministic Android versionCode back into ``(major, release_date, idx)``."""
    if not isinstance(code, int) or isinstance(code, bool):
        raise ValueError(f"versionCode must be int, got {type(code).__name__}")
    if code < MIN_VERSION_CODE or code > MAX_VERSION_CODE:
        raise ValueError(f"versionCode {code} outside [{MIN_VERSION_CODE}, {MAX_VERSION_CODE}]")
    major, rem = divmod(code, 100_000_000)
    days, idx = divmod(rem, 1_000)
    if major < 1:
        raise ValueError(f"invalid major component: {major}")
    return major, EPOCH + timedelta(days=days), idx


def audit_app_repo(repo_root: Path) -> dict[str, object]:
    """Verify standalone signing guide, README link, CWE-798 hygiene, and zero #005596 launcher XML."""
    root = Path(repo_root).resolve()
    errors: list[str] = []
    guide = root / "docs" / "SIGNING_AND_RELEASE.md"
    if guide.is_symlink():
        errors.append("docs/SIGNING_AND_RELEASE.md must not be a symlink")
    elif not guide.is_file():
        errors.append("missing required docs/SIGNING_AND_RELEASE.md")
    else:
        text = guide.read_text(encoding="utf-8", errors="replace")
        for token in REQUIRED_DOC_TOKENS:
            if token not in text:
                errors.append(f"docs/SIGNING_AND_RELEASE.md missing required token: {token}")
        if SECRET_RE.search(text):
            errors.append("docs/SIGNING_AND_RELEASE.md matches CWE-798 secret pattern")

    readme = root / "README.md"
    if readme.is_file() and not readme.is_symlink():
        readme_text = readme.read_text(encoding="utf-8", errors="replace")
        if "docs/SIGNING_AND_RELEASE.md" not in readme_text:
            errors.append("README.md does not link docs/SIGNING_AND_RELEASE.md")

    for drawable_xml in sorted(root.rglob("ic_launcher*.xml")):
        if drawable_xml.is_symlink() or not drawable_xml.is_file():
            continue
        rel_parts = drawable_xml.relative_to(root).parts
        if "res" not in rel_parts or not any(part.startswith("drawable") for part in rel_parts):
            continue
        xml_text = drawable_xml.read_text(encoding="utf-8", errors="replace")
        if BANNED_SAPPHIRE_RE.search(xml_text):
            rel = drawable_xml.relative_to(root).as_posix()
            errors.append(f"banned #005596 sapphire ink found in {rel}")

    return {"ok": not errors, "repo": root.name, "errors": errors}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="Target app repository root")
    args = parser.parse_args(argv)
    report = audit_app_repo(args.repo)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
