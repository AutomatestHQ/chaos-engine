#!/usr/bin/env python3
"""Mirror the minimal brand pack from docs/brand into addons/design-skills/brand.

docs/brand stays the source of truth. The shipped pack is the six shared files
plus MANIFEST.json (sha256 of each). Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

FILES = (
    "symbol-primary.svg",
    "symbol-light.svg",
    "symbol-dark.svg",
    "lockup-light.svg",
    "lockup-dark.svg",
    "palette.json",
)

def repo_root(start: Path) -> Path:
    for parent in (start, *start.parents):
        if (parent / "docs" / "brand").is_dir() and (parent / "addons" / "design-skills").is_dir():
            return parent
    raise SystemExit("sync_brand_pack: repo root not found")

def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()

def sync(root: Path) -> Path:
    source = root / "docs" / "brand"
    dest = root / "addons" / "design-skills" / "brand"
    dest.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in FILES:
        src = source / name
        if not src.is_file():
            raise SystemExit(f"missing source {src}")
        target = dest / name
        target.write_bytes(src.read_bytes())
        rows.append({"path": name, "sha256": sha256(target)})
    manifest = dest / "MANIFEST.json"
    manifest.write_text(json.dumps({"files": rows}, indent=2) + "\n", encoding="utf-8")
    total = sum(path.stat().st_size for path in dest.iterdir() if path.is_file())
    if total > 100 * 1024:
        raise SystemExit(f"brand pack {total} bytes exceeds 100 KB")
    return dest

def main() -> int:
    root = repo_root(Path(__file__).resolve())
    print(sync(root))
    return 0

if __name__ == "__main__":
    sys.exit(main())
