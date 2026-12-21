#!/usr/bin/env python3
"""C2PA manifest probe & commercial-ToS allowlist validator (#711)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

COMMERCIAL_ALLOWLIST = frozenset({
    "procedural-zero-license",
    "proprietary-original",
    "cc-by-4.0",
    "cc0-1.0",
    "mit",
    "apache-2.0",
    "commercial-cleared",
})
DISALLOWED_MARKERS = ("non-commercial", "cc-by-nc", "research-only", "no-derivatives")

def inspect_c2pa_and_tos(asset_path: Path, *, manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    """Probe asset bytes for C2PA/JUMBF box markers and enforce commercial-ToS allowlist."""
    if not asset_path.is_file():
        return {"status": "FAIL", "errors": [f"missing asset: {asset_path}"], "c2pa_present": False}
    raw = asset_path.read_bytes()
    has_c2pa = (b"c2pa" in raw) or (b"jumb" in raw) or bool((manifest or {}).get("c2pa_claim"))
    lic = str((manifest or {}).get("license") or "").strip().casefold()
    errors: list[str] = []
    if any(bad in lic for bad in DISALLOWED_MARKERS):
        errors.append(f"non-commercial/research ToS forbidden: {lic!r}")
    elif lic and lic not in COMMERCIAL_ALLOWLIST:
        errors.append(f"license {lic!r} not in commercial allowlist")
    return {
        "status": "FAIL" if errors else "PASS",
        "path": str(asset_path),
        "c2pa_present": has_c2pa,
        "license": lic or "unspecified",
        "errors": errors,
    }

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("asset", type=Path)
    p.add_argument("--manifest", type=Path, default=None)
    a = p.parse_args(argv)
    doc = json.loads(a.manifest.read_text(encoding="utf-8")) if a.manifest and a.manifest.is_file() else {}
    res = inspect_c2pa_and_tos(a.asset, manifest=doc)
    print(json.dumps(res, indent=2))
    return 2 if res["status"] == "FAIL" else 0

if __name__ == "__main__":
    raise SystemExit(main())
