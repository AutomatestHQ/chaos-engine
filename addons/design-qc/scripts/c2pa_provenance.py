#!/usr/bin/env python3
"""C2PA probe & commercial-ToS allowlist (#711; skill: chaos://chaos-cut/skills/ai-generated-asset-provenance/SKILL.md)."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from typing import Any
COMMERCIAL_ALLOWLIST = frozenset({"procedural-zero-license", "proprietary-original", "cc-by-4.0", "cc0-1.0", "mit", "apache-2.0", "commercial-cleared"})
DISALLOWED_MARKERS = ("non-commercial", "cc-by-nc", "research-only", "no-derivatives")
def inspect_c2pa_and_tos(asset_path: Path, *, manifest: dict[str, Any] | None = None) -> dict[str, Any]:
 if not asset_path.is_file():
  return {"status": "FAIL", "errors": [f"missing asset: {asset_path}"], "c2pa_present": False}
 raw = asset_path.read_bytes()
 has_c2pa = (b"c2pa" in raw) or (b"jumb" in raw) or bool((manifest or {}).get("c2pa_claim"))
 lic = str((manifest or {}).get("license") or "").strip().casefold()
 errors = [f"non-commercial/research ToS forbidden: {lic!r}"] if any(b in lic for b in DISALLOWED_MARKERS) else ([f"license {lic!r} not in commercial allowlist"] if lic and lic not in COMMERCIAL_ALLOWLIST else [])
 return {"status": "FAIL" if errors else "PASS", "path": str(asset_path), "c2pa_present": has_c2pa, "license": lic or "unspecified", "errors": errors}
def main(argv: list[str] | None = None) -> int:
 p = argparse.ArgumentParser(description=__doc__)
 p.add_argument("asset", type=Path); p.add_argument("--manifest", type=Path, default=None)
 a = p.parse_args(argv)
 res = inspect_c2pa_and_tos(a.asset, manifest=json.loads(a.manifest.read_text(encoding="utf-8")) if a.manifest and a.manifest.is_file() else {})
 print(json.dumps(res, indent=2)); return 2 if res["status"] == "FAIL" else 0
if __name__ == "__main__":
 raise SystemExit(main())
