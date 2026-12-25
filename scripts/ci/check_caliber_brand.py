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
import colorsys
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEGACY_HEX = (
    "#06080D", "#10141C", "#161C28", "#F2F7FF", "#FF3B4D", "#2F7DFF", "#61D4FF",
    "#1B5FD6", "#0A6FBF", "#0060A8", "#006EC0", "#0162AB", "#00E5FF", "#474747",
    "#484848", "#083344", "#06B6D4", "#0B1220", "#07111F", "#102A31", "#00263F",
    "#AF0505", "#FFB547", "#FFC46B", "#7FD8C4", "#4CC2FF", "#8CC8FF", "#7CC4FA",
    "#F5FDFF", "#DFF5F4", "#0EA5E9", "#14B8A6",
)
_DARK_SURFACE_NAVY_RE = re.compile(r"\.(?:bg|term|panel|box|box-core|pill)\s*\{[^}]*fill\s*:\s*#00335C\b", re.I)
_LIGHT_MEDIA_RE = re.compile(r"@media\s*\(\s*prefers-color-scheme\s*:\s*light\s*\)\s*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", re.I)
_PY_LEGACY_SCAN_ROOTS = ("harness/runtime", "addons/design-skills/scripts", "installer")
_PY_AUDITOR_ALLOWLIST = frozenset({
    ("addons/design-skills/scripts/surface_qc.py", "purple-blue-gradient"),
})
SAPPHIRE = "#005596"
GARNET = "#C4162A"
TITANIUM = "#526378"
_PATH_CMD_RE = re.compile(r"[A-Za-z]")
_ALLOWED_PATH_CMDS = frozenset("MLHVZ")
_FORBIDDEN_TAGS = frozenset({"script", "foreignobject", "image", "iframe"})
_HEX_RE = re.compile(r"(?<![0-9A-Za-z])#([0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})(?![0-9A-Za-z])")
_RGB_RE = re.compile(r"rgba?\(\s*([0-9.]+%?)\s*[,\s]\s*([0-9.]+%?)\s*[,\s]\s*([0-9.]+%?)(?:[^)]*)\)", re.I)
_HSL_RE = re.compile(r"hsla?\(\s*([0-9.]+)(?:deg)?\s*[,\s]\s*([0-9.]+)%\s*[,\s]\s*([0-9.]+)%(?:[^)]*)\)", re.I)
_EXT_URI_RE = re.compile(r"https?://", re.I)


def _chan(token: str) -> int:
    val = float(token[:-1]) * 2.55 if token.endswith("%") else float(token)
    return max(0, min(255, int(round(val))))


def _extract_colors(text: str) -> set[str]:
    out: set[str] = set()
    for m in _HEX_RE.finditer(text):
        h = m.group(1).upper()
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        elif len(h) == 8:
            h = h[:6]
        out.add(f"#{h}")
    for m in _RGB_RE.finditer(text):
        r, g, b = (_chan(m.group(i)) for i in (1, 2, 3))
        out.add(f"#{r:02X}{g:02X}{b:02X}")
    for m in _HSL_RE.finditer(text):
        hue = (float(m.group(1)) % 360.0) / 360.0
        sat = max(0.0, min(1.0, float(m.group(2)) / 100.0))
        lit = max(0.0, min(1.0, float(m.group(3)) / 100.0))
        r, g, b = colorsys.hls_to_rgb(hue, lit, sat)
        out.add(f"#{int(round(r * 255)):02X}{int(round(g * 255)):02X}{int(round(b * 255)):02X}")
    return out


def _audit_svg_tree(svg: Path, root: Path, *, check_mlhvz: bool, is_shaft: bool) -> list[str]:
    rel = svg.relative_to(root).as_posix()
    findings: list[str] = []
    text = svg.read_text(encoding="utf-8")
    try:
        tree = ET.fromstring(text)  # nosec B314 - repository brand SVGs only
    except ET.ParseError as exc:
        return [f"{rel}: invalid XML: {exc}"]
    if tree.tag.rsplit("}", 1)[-1] != "svg":
        findings.append(f"{rel}: root element is not <svg>")
    if tree.attrib.get("data-geometry") != "caliber-v1":
        findings.append(f'{rel}: root <svg> missing data-geometry="caliber-v1"')
    if not (tree.attrib.get("viewBox") or "").strip():
        findings.append(f"{rel}: root <svg> missing viewBox")
    color_chunks: list[str] = []
    for elem in tree.iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        if tag.casefold() in _FORBIDDEN_TAGS:
            findings.append(f"{rel}: forbidden SVG element <{tag}>")
        if check_mlhvz and tag == "path":
            d_attr = elem.attrib.get("d", "")
            bad_cmds = {cmd for cmd in _PATH_CMD_RE.findall(d_attr) if cmd not in _ALLOWED_PATH_CMDS}
            if bad_cmds:
                findings.append(f"{rel}: non-MLHVZ path commands {sorted(bad_cmds)}")
        for attr_k, attr_v in elem.attrib.items():
            local_k = attr_k.rsplit("}", 1)[-1].casefold()
            if local_k.startswith("on"):
                findings.append(f"{rel}: forbidden event handler attribute {local_k}")
            if "javascript:" in attr_v.casefold():
                findings.append(f"{rel}: forbidden javascript: URI in {local_k}")
            if _EXT_URI_RE.search(attr_v):
                findings.append(f"{rel}: forbidden external URI in {local_k}")
            color_chunks.append(attr_v)
        for txt in (elem.text, elem.tail):
            if txt:
                if "javascript:" in txt.casefold():
                    findings.append(f"{rel}: forbidden javascript: in <{tag}> text")
                if _EXT_URI_RE.search(txt):
                    findings.append(f"{rel}: forbidden external URI in <{tag}> text")
                color_chunks.append(txt)
    colors = _extract_colors("\n".join(color_chunks))
    for legacy in LEGACY_HEX:
        if legacy in colors:
            findings.append(f"{rel}: legacy Quantum Mandate hex {legacy} found")
    if is_shaft:
        if GARNET in colors:
            findings.append(f"{rel}: forbidden Cyber Garnet {GARNET} in SHAFT asset")
        if TITANIUM in colors:
            findings.append(f"{rel}: forbidden Anodized Titanium {TITANIUM} in SHAFT asset")
    elif SAPPHIRE in colors:
        findings.append(f"{rel}: forbidden Krypton Sapphire {SAPPHIRE} in Chaos* asset")
    # Dark-mode surface classes & full-canvas dark rects must use Stealth Obsidian (#0F172A/#162033/#1E293B), not Deep Navy (#00335C).
    if rel.startswith("docs/assets/"):
        dark_css = _LIGHT_MEDIA_RE.sub("", text)
        if _DARK_SURFACE_NAVY_RE.search(dark_css):
            findings.append(f"{rel}: dark-mode surface rule uses #00335C Deep Navy instead of Stealth Obsidian ladder")
    if svg.name.endswith("-dark.svg"):
        vb_parts = (tree.attrib.get("viewBox") or "").split()
        vb_w = vb_parts[2] if len(vb_parts) == 4 else ""
        vb_h = vb_parts[3] if len(vb_parts) == 4 else ""
        for elem in tree:
            if elem.tag.rsplit("}", 1)[-1] == "rect" and elem.attrib.get("width") == vb_w and elem.attrib.get("height") == vb_h:
                if str(elem.attrib.get("fill") or "").upper() == "#00335C":
                    findings.append(f"{rel}: full-canvas dark <rect> uses #00335C Deep Navy instead of #0F172A Stealth Obsidian")
    return findings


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
        is_shaft = svg.relative_to(brand_dir).parts[0] == "shaft"
        findings.extend(_audit_svg_tree(svg, root, check_mlhvz=True, is_shaft=is_shaft))

    # 3. Migrated docs/assets SVGs must pass full XML/color/security audit too
    assets_dir = root / "docs" / "assets"
    if assets_dir.is_dir():
        for svg in sorted(assets_dir.glob("*.svg")):
            findings.extend(_audit_svg_tree(svg, root, check_mlhvz=False, is_shaft=False))

    # 4. docs/brand/brand-manifest.json bidirectional SVG coverage, SHA-256 & XML viewBox parity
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
        manifest_svgs: set[str] = set()
        for label, entry in entries:
            rel_p = Path(str(entry.get("path") or "")).as_posix()
            manifest_svgs.add(rel_p)
            target = brand_dir / rel_p
            if not target.is_file():
                findings.append(f"brand-manifest:{label}: missing docs/brand/{rel_p}")
                continue
            raw = target.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            if sha != entry.get("sha256"):
                findings.append(f"brand-manifest:{label}: sha256 mismatch for {rel_p}")
            try:
                root_el = ET.fromstring(raw.decode("utf-8"))  # nosec B314
                vb = root_el.attrib.get("viewBox")
            except (UnicodeError, ET.ParseError):
                vb = None
            if vb != entry.get("viewBox"):
                findings.append(f"brand-manifest:{label}: viewBox mismatch for {rel_p}")
        disk_svgs = {p.relative_to(brand_dir).as_posix() for p in brand_dir.rglob("*.svg")}
        for unlisted in sorted(disk_svgs - manifest_svgs):
            findings.append(f"brand-manifest: unlisted SVG docs/brand/{unlisted}")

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

    # 6. Runtime, design-QC scripts, and installer Python modules (zero legacy hex leaks outside explicit auditor blocklists)
    legacy_set = set(LEGACY_HEX)
    for rel_dir in _PY_LEGACY_SCAN_ROOTS:
        scan_dir = root / rel_dir
        if not scan_dir.is_dir():
            continue
        for py in sorted(scan_dir.rglob("*.py")):
            rel = py.relative_to(root).as_posix()
            for lineno, line in enumerate(py.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                found = sorted({f"#{m.group(1).upper()[:6]}" for m in _HEX_RE.finditer(line)} & legacy_set)
                if not found:
                    continue
                if any(path == rel and marker in line for path, marker in _PY_AUDITOR_ALLOWLIST):
                    continue
                findings.append(f"{rel}:{lineno}: legacy Caliber hex {found} found")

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
