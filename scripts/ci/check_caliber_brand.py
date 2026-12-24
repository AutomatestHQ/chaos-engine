#!/usr/bin/env python3
"""CI validator for Caliber Design System v2.0 (caliber-v1) brand assets (#1270).

Enforces:
- data-geometry="caliber-v1" on all first-party brand SVGs
- pure M/L/H/V/Z path commands (plus <rect> tile/slit primitives)
- 0% #005596 Sapphire in any Chaos* SVG
- 0% #C4162A Garnet and 0% #526378 Titanium in docs/brand/shaft/*
- 0% legacy #06080D, #10141C, #FF3B4D in migrated Caliber SVGs
- docs/brand/palette.json schemaVersion == 4
- 100% SHA-256 and viewBox manifest parity across docs/brand and addons/design-skills/brand
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEGACY_HEX = ("#06080D", "#10141C", "#FF3B4D")
SAPPHIRE = "#005596"
GARNET = "#C4162A"
TITANIUM = "#526378"
_PATH_CMD_RE = re.compile(r"[A-Za-z]")
_ALLOWED_PATH_CMDS = frozenset("MLHVZ")
_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")


def _svg_colors(text: str) -> set[str]:
    return {m.group(0).upper() for m in _HEX_RE.finditer(text)}


def audit_caliber_brand(root: Path = ROOT) -> list[str]:
    findings: list[str] = []
    brand_dir = root / "docs" / "brand"
    pack_dir = root / "addons" / "design-skills" / "brand"

    # 1. palette.json schemaVersion == 4
    palette_path = brand_dir / "palette.json"
    if not palette_path.is_file():
        findings.append("missing docs/brand/palette.json")
    else:
        pal = json.loads(palette_path.read_text(encoding="utf-8"))
        if pal.get("schemaVersion") != 4:
            findings.append(f"docs/brand/palette.json schemaVersion={pal.get('schemaVersion')}, expected 4")
        colors = pal.get("colors") or {}
        expected_hex = {
            "calmCanvas": "#FFFFFF",
            "deepNavy": "#00335C",
            "kryptonSapphire": "#005596",
            "cyberGarnet": "#C4162A",
            "anodizedTitanium": "#526378",
            "stealthObsidian": "#0F172A",
        }
        for key, wanted in expected_hex.items():
            if str(colors.get(key) or "").upper() != wanted:
                findings.append(f"palette.json missing/mismatched token {key} != {wanted}")

    # 2. First-party SVGs under docs/brand (excluding clients/)
    first_party_svgs = sorted(
        p for p in brand_dir.rglob("*.svg") if "clients" not in p.relative_to(brand_dir).parts
    )
    if not first_party_svgs:
        findings.append("no first-party SVGs found under docs/brand")
    for svg in first_party_svgs:
        rel = svg.relative_to(root).as_posix()
        text = svg.read_text(encoding="utf-8")
        if 'data-geometry="caliber-v1"' not in text:
            findings.append(f"{rel}: missing data-geometry=\"caliber-v1\"")
        try:
            tree = ET.fromstring(text)  # nosec B314 - repository brand SVGs only
        except ET.ParseError as exc:
            findings.append(f"{rel}: invalid XML: {exc}")
            continue
        for elem in tree.iter():
            tag = elem.tag.rsplit("}", 1)[-1]
            if tag == "path":
                d_attr = elem.attrib.get("d", "")
                bad_cmds = {cmd for cmd in _PATH_CMD_RE.findall(d_attr) if cmd not in _ALLOWED_PATH_CMDS}
                if bad_cmds:
                    findings.append(f"{rel}: non-MLHVZ path commands {sorted(bad_cmds)}")
        colors = _svg_colors(text)
        for legacy in LEGACY_HEX:
            if legacy in colors:
                findings.append(f"{rel}: legacy Quantum Mandate hex {legacy} found")
        parts = svg.relative_to(brand_dir).parts
        if parts[0] == "shaft":
            if GARNET in colors:
                findings.append(f"{rel}: forbidden Cyber Garnet {GARNET} in SHAFT asset")
            if TITANIUM in colors:
                findings.append(f"{rel}: forbidden Anodized Titanium {TITANIUM} in SHAFT asset")
        else:
            if SAPPHIRE in colors:
                findings.append(f"{rel}: forbidden Krypton Sapphire {SAPPHIRE} in Chaos* asset")

    # 3. Migrated docs/assets SVGs must also have 0% legacy hex and data-geometry="caliber-v1"
    assets_dir = root / "docs" / "assets"
    if assets_dir.is_dir():
        for svg in sorted(assets_dir.glob("*.svg")):
            rel = svg.relative_to(root).as_posix()
            text = svg.read_text(encoding="utf-8")
            if 'data-geometry="caliber-v1"' not in text:
                findings.append(f"{rel}: missing data-geometry=\"caliber-v1\"")
            colors = _svg_colors(text)
            for legacy in LEGACY_HEX:
                if legacy in colors:
                    findings.append(f"{rel}: legacy hex {legacy} found")
            if SAPPHIRE in colors:
                findings.append(f"{rel}: forbidden Krypton Sapphire {SAPPHIRE} in ChaosEngine asset")

    # 4. docs/brand/brand-manifest.json SHA-256 and viewBox parity
    manifest_path = brand_dir / "brand-manifest.json"
    if not manifest_path.is_file():
        findings.append("missing docs/brand/brand-manifest.json")
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries: list[tuple[str, dict]] = []
        for brand_key, brand_val in (manifest.get("first_party") or {}).items():
            if isinstance(brand_val, dict) and isinstance(brand_val.get("assets"), dict):
                for asset_key, asset_val in brand_val["assets"].items():
                    if isinstance(asset_val, dict):
                        entries.append((f"first_party.{brand_key}.{asset_key}", asset_val))
        for client_key, client_val in (manifest.get("clients") or {}).items():
            if isinstance(client_val, dict):
                entries.append((f"clients.{client_key}", client_val))
        for label, entry in entries:
            rel_p = str(entry.get("path") or "")
            target = brand_dir / rel_p
            if not target.is_file():
                findings.append(f"brand-manifest:{label}: missing docs/brand/{rel_p}")
                continue
            raw = target.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            if sha != entry.get("sha256"):
                findings.append(f"brand-manifest:{label}: sha256 mismatch for {rel_p}")
            vb_m = re.search(r'viewBox="([^"]+)"', raw.decode("utf-8", errors="replace"))
            if not vb_m or vb_m.group(1) != entry.get("viewBox"):
                findings.append(f"brand-manifest:{label}: viewBox mismatch for {rel_p}")

    # 5. addons/design-skills/brand 100% SHA-256 parity with docs/brand
    pack_manifest_path = pack_dir / "MANIFEST.json"
    if not pack_manifest_path.is_file():
        findings.append("missing addons/design-skills/brand/MANIFEST.json")
    else:
        pack_manifest = json.loads(pack_manifest_path.read_text(encoding="utf-8"))
        for row in pack_manifest.get("files") or []:
            name = row.get("path", "")
            p_file = pack_dir / name
            d_file = brand_dir / name
            if not p_file.is_file() or not d_file.is_file():
                findings.append(f"design-skills/brand parity missing file: {name}")
                continue
            p_bytes = p_file.read_bytes()
            d_bytes = d_file.read_bytes()
            if p_bytes != d_bytes:
                findings.append(f"design-skills/brand byte mismatch with docs/brand/{name}")
            if hashlib.sha256(p_bytes).hexdigest() != row.get("sha256"):
                findings.append(f"design-skills/brand MANIFEST.json sha256 mismatch for {name}")

    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    findings = audit_caliber_brand(args.root)
    if findings:
        for item in findings:
            print(f"FAIL: {item}", file=sys.stderr)
        return 1
    print("OK: Caliber Design System v2.0 (caliber-v1) brand audit passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
