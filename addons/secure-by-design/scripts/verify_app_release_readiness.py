#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify standalone docs/SIGNING_AND_RELEASE.md, CWE-798 secret hygiene, and CalVer bijection readiness."""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re
import sys

EPOCH = date(2026, 1, 1)
CALVER_RE = re.compile(r"^([1-9][0-9]*)\.([0-9]{4})([0-9]{2})([0-9]{2})\.([0-9]{1,3})$")
SECRET_RE = re.compile(
 r"(?:BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY|(?:ghp_|github_pat_|chp_|chci_)[A-Za-z0-9_-]{12,})"
)
BANNED_SAPPHIRE_RE = re.compile(r"#005596\b", re.IGNORECASE)
REQUIRED_DOC_TOKENS = ("CalVer", "versionCode", "apksigner", "SHA256SUMS.txt")


def compute_version_code(calver: str) -> int:
 m = CALVER_RE.fullmatch(calver.strip())
 if not m:
  raise ValueError(f"Invalid CalVer: {calver!r}")
 major, y, mo, d, idx = (int(g) for g in m.groups())
 days = (date(y, mo, d) - EPOCH).days
 if days < 0 or idx > 999:
  raise ValueError(f"Out-of-range CalVer components: {calver!r}")
 return major * 100_000_000 + days * 1_000 + idx


def invert_version_code(code: int) -> tuple[int, date, int]:
 if code < 100_000_000 or code > 2_100_000_000:
  raise ValueError(f"versionCode out of 32-bit bijection range: {code}")
 major = code // 100_000_000
 rem = code % 100_000_000
 days, idx = divmod(rem, 1_000)
 return major, date.fromordinal(EPOCH.toordinal() + days), idx


def audit_app_repo(repo_root: Path) -> dict[str, object]:
 root = repo_root.resolve()
 doc = root / "docs" / "SIGNING_AND_RELEASE.md"
 readme = root / "README.md"
 errors: list[str] = []
 if doc.is_symlink() or not doc.is_file():
  errors.append("missing docs/SIGNING_AND_RELEASE.md")
 else:
  txt = doc.read_text(encoding="utf-8")
  for tok in REQUIRED_DOC_TOKENS:
   if tok not in txt:
    errors.append(f"docs/SIGNING_AND_RELEASE.md missing token: {tok}")
  if SECRET_RE.search(txt):
   errors.append("docs/SIGNING_AND_RELEASE.md contains CWE-798 secret literal")
 if readme.is_file() and "docs/SIGNING_AND_RELEASE.md" not in readme.read_text(encoding="utf-8"):
  errors.append("README.md missing link to docs/SIGNING_AND_RELEASE.md")
 for xml in root.glob("**/res/drawable*/ic_launcher*.xml"):
  if not xml.is_symlink() and BANNED_SAPPHIRE_RE.search(xml.read_text(encoding="utf-8", errors="ignore")):
   errors.append(f"banned #005596 Sapphire in {xml.relative_to(root)}")
 return {"ok": not errors, "repo": root.name, "errors": errors}


def main(argv: list[str] | None = None) -> int:
 p = argparse.ArgumentParser(description=__doc__)
 p.add_argument("--repo", type=Path, required=True)
 args = p.parse_args(argv)
 res = audit_app_repo(args.repo)
 print(json.dumps(res, sort_keys=True))
 return 0 if res["ok"] else 1


if __name__ == "__main__":
 raise SystemExit(main())
