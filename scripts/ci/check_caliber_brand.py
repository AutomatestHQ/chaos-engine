#!/usr/bin/env python3
"""CI validator for Caliber Design System v2.0 (caliber-v1) brand assets (#1270, #1293).

Enforces:
- data-geometry="caliber-v1" on all first-party brand SVGs
- pure M/L/H/V/Z path commands (plus <rect> tile/slit primitives)
- 0% #005596 Sapphire in any Chaos* SVG
- 0% #C4162A Garnet and 0% #526378 Titanium in docs/brand/shaft/*
- 0% of the 32 banned legacy Caliber hexes (hex, rgb/rgba, hsl/hsla) in SVGs,
  harness/runtime/, addons/design-qc/{scripts,rules}/, addons/design-cards/templates/, and installer/
  (outside exact auditor-blocklist entries)
- Obsidian-first dark-mode surfaces (no #00335C background slabs/full-canvas rects)
- docs/brand/palette.json schemaVersion == 4
- 100% bidirectional SHA-256 and viewBox manifest parity across docs/brand and
  addons/design-qc/brand
"""

from __future__ import annotations

import argparse
import colorsys
import hashlib
import json
import os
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
SAPPHIRE = "#005596"
GARNET = "#C4162A"
TITANIUM = "#526378"
DEEP_NAVY = "#00335C"
_PATH_CMD_RE = re.compile(r"[A-Za-z]")
_ALLOWED_PATH_CMDS = frozenset("MLHVZ")
_FORBIDDEN_TAGS = frozenset({"script", "foreignobject", "image", "iframe"})
_HEX_RE = re.compile(r"(?<![0-9A-Za-z])#([0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})(?![0-9A-Za-z])")
_RGB_RE = re.compile(r"rgba?\(\s*([0-9.]+%?)\s*[,\s]\s*([0-9.]+%?)\s*[,\s]\s*([0-9.]+%?)(?:[^)]*)\)", re.I)
_HSL_RE = re.compile(r"hsla?\(\s*([0-9.]+)(?:deg)?\s*[,\s]\s*([0-9.]+)%\s*[,\s]\s*([0-9.]+)%(?:[^)]*)\)", re.I)
_EXT_URI_RE = re.compile(r"https?://", re.I)
_LIGHT_MEDIA_HDR_RE = re.compile(r"@media\s*\(\s*prefers-color-scheme\s*:\s*light\s*\)\s*\{", re.I)
_CSS_RULE_RE = re.compile(r"([^{};]+)\{([^{}]*)\}")
_DARK_SURFACE_CLS = frozenset({"bg", "term", "panel", "box", "box-core", "pill", "card", "navy"})
_FILL_DECL_RE = re.compile(r"\bfill\s*:\s*([^;!}]+)", re.I)
_CODE_SCAN_ROOTS = (
    "harness/runtime",
    "addons/design-qc/scripts",
    "addons/design-qc/rules",
    "addons/design-cards/templates",
    "installer",
)
_CODE_SCAN_SUFFIXES = frozenset({".py", ".css", ".html", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".svg"})
_AUDITOR_ALLOWLIST = (
    ("addons/design-qc/scripts/surface_qc.py", '("purple-blue-gradient",', frozenset({"#06B6D4"})),
)
_CALIBER_DUO_CSS_PIN = (1237, "a105916d9802824f297cebd7f63131385969975e3d5e955c2b137479acac2d23")
_CALIBER_DUO_EXPECTED = (
    ("Caliber Display", 700, "CaliberDisplay-Bold.woff2", 3504, "d3b3cecc85144a915fd491552df144804591939157b4354d8febcc92c3b3ce31", "CaliberDisplay-Bold.ttf", 8076, "d2bb192e105cab655f994dc8d05ffd6c05692679c4cf8ea3a56c7c1ff9d10103"),
    ("Caliber Display", 600, "CaliberDisplay-SemiBold.woff2", 3480, "83b6920ba5acbdad10f682b60ff8e4a8c27f4c7cea34f96962f5195db43547ec", "CaliberDisplay-SemiBold.ttf", 8152, "c7505163ccbb416bfc1d366fe00483146a7d4f8127d4315f1409f775fc848871"),
    ("Caliber Text", 500, "CaliberText-Medium.woff2", 3952, "17bac170c7a0a3197c4520844452e5ae56e72536401a2b5cd0e386385f67b350", "CaliberText-Medium.ttf", 9404, "e6764964dd36e892f7decf14a3fcdc3b09761014796e950bb8c7bd76226e63d6"),
    ("Caliber Text", 400, "CaliberText-Regular.woff2", 4832, "6f0f5df375a4bb02c858ca0442a0f302f4a0cb47788824372b03003c928bdbe5", "CaliberText-Regular.ttf", 10464, "a090ddf5f2051a67bf31ba1a3b27a580e80c64980e3b3d00f3855a20ad346891"),
)
_CALIBER_DUO_FONT_FILES = frozenset({r[2] for r in _CALIBER_DUO_EXPECTED} | {r[5] for r in _CALIBER_DUO_EXPECTED})


def _safe_rel_file(base_dir: Path, raw_name: object, label: str) -> tuple[Path | None, str | None, str]:
    """Validate relative path stays inside ``base_dir`` with no symlinks on leaf or ancestors."""
    if not isinstance(raw_name, str) or "\x00" in raw_name or raw_name != raw_name.strip():
        return None, f"{label}/{raw_name!r}: invalid path", str(raw_name)
    if not raw_name or raw_name.endswith("/") or "\\" in raw_name:
        return None, f"{label}/{raw_name}: invalid path", raw_name
    p_rel = Path(raw_name)
    if not p_rel.parts or p_rel.is_absolute() or ".." in p_rel.parts:
        return None, f"{label}/{raw_name}: invalid path", raw_name
    norm = p_rel.as_posix()
    target = base_dir / raw_name
    cur = target
    while cur != base_dir and cur != cur.parent:
        if cur.is_symlink():
            return None, f"{label}/{norm}: symlink rejected", norm
        cur = cur.parent
    if not target.resolve(strict=False).is_relative_to(base_dir.resolve()):
        return None, f"{label}/{norm}: path escapes {label}", norm
    return target, None, norm


def _load_json_dict(path: Path, label: str) -> tuple[dict | None, str | None]:
    if path.is_symlink():
        return None, f"{label}: symlink rejected"
    if not path.is_file():
        return None, f"missing {label}"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return None, f"{label}: unreadable or malformed JSON ({exc})"
    if not isinstance(doc, dict):
        return None, f"{label}: root must be a JSON object"
    return doc, None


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


def _strip_light_media(text: str) -> str:
    """Remove @media (prefers-color-scheme: light) blocks with arbitrary brace nesting (O(N))."""
    out: list[str] = []
    pos = 0
    while True:
        m = _LIGHT_MEDIA_HDR_RE.search(text, pos)
        if not m:
            out.append(text[pos:])
            break
        out.append(text[pos : m.start()])
        depth = 1
        i = m.end()
        n = len(text)
        while i < n and depth > 0:
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            i += 1
        pos = i
    return "".join(out)


def _dim_matches(raw: str | None, expected: float | None) -> bool:
    if not raw:
        return False
    val = raw.strip()
    if val == "100%":
        return True
    if expected is None:
        return False
    try:
        return abs(float(val) - expected) < 0.5
    except ValueError:
        return False


def _audit_dark_slabs(rel: str, svg: Path, tree: ET.Element, text: str) -> list[str]:
    findings: list[str] = []
    dark_css = _strip_light_media(text)
    is_dark_svg = rel.startswith("docs/assets/") or svg.name.endswith("-dark.svg") or svg.name == "installer-ignition-cockpit.svg"
    if is_dark_svg:
        for style_el in tree.iter():
            if style_el.tag.rsplit("}", 1)[-1] != "style" or not style_el.text:
                continue
            css = _strip_light_media(style_el.text)
            for m in _CSS_RULE_RE.finditer(css):
                sel, body = m.group(1), m.group(2)
                cls_hits = {c.lstrip(".").casefold() for c in re.findall(r"\.[A-Za-z0-9_-]+", sel)}
                if not (cls_hits & _DARK_SURFACE_CLS):
                    continue
                for fm in _FILL_DECL_RE.finditer(body):
                    if DEEP_NAVY in _extract_colors(fm.group(1)):
                        findings.append(f"{rel}: dark-mode surface rule {sel.strip()!r} uses #00335C Deep Navy instead of Stealth Obsidian ladder")
                        break
        vb_parts = (tree.attrib.get("viewBox") or "").split()
        vb_w = float(vb_parts[2]) if len(vb_parts) == 4 else None
        vb_h = float(vb_parts[3]) if len(vb_parts) == 4 else None
        for elem in tree.iter():
            tag = elem.tag.rsplit("}", 1)[-1]
            if tag != "rect":
                continue
            if not (_dim_matches(elem.attrib.get("width"), vb_w) and _dim_matches(elem.attrib.get("height"), vb_h)):
                continue
            fill_src = elem.attrib.get("fill", "")
            style_src = elem.attrib.get("style", "")
            if DEEP_NAVY in _extract_colors(fill_src) or (
                style_src and any(DEEP_NAVY in _extract_colors(fm.group(1)) for fm in _FILL_DECL_RE.finditer(style_src))
            ):
                findings.append(f"{rel}: full-canvas dark <rect> uses #00335C Deep Navy instead of #0F172A Stealth Obsidian")
        # Also catch non-emblem inline Deep Navy rects >= 20% of canvas (outside white tiles)
        if vb_w and vb_h and svg.name == "installer-ignition-cockpit.svg":
            canvas_area = vb_w * vb_h
            for elem in tree.iter():
                if elem.tag.rsplit("}", 1)[-1] != "rect":
                    continue
                try:
                    rw = float(elem.attrib.get("width", "0"))
                    rh = float(elem.attrib.get("height", "0"))
                except ValueError:
                    continue
                if rw * rh >= 0.01 * canvas_area and DEEP_NAVY in _extract_colors(elem.attrib.get("fill", "")):
                    findings.append(f"{rel}: dark surface badge/slab <rect> uses #00335C Deep Navy")
    del dark_css
    return findings


def _audit_svg_tree(svg: Path, root: Path, *, check_mlhvz: bool, is_shaft: bool) -> list[str]:
    rel = svg.relative_to(root).as_posix()
    findings: list[str] = []
    try:
        text = svg.read_text(encoding="utf-8")
        tree = ET.fromstring(text)  # nosec B314 - repository brand SVGs only
    except (UnicodeError, ET.ParseError) as exc:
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
            findings.append(f"{rel}: legacy Caliber v2.0 hex {legacy} found")
    if is_shaft:
        if GARNET in colors:
            findings.append(f"{rel}: forbidden Cyber Garnet {GARNET} in SHAFT asset")
        if TITANIUM in colors:
            findings.append(f"{rel}: forbidden Anodized Titanium {TITANIUM} in SHAFT asset")
    elif SAPPHIRE in colors:
        findings.append(f"{rel}: forbidden Krypton Sapphire {SAPPHIRE} in Chaos* asset")
    findings.extend(_audit_dark_slabs(rel, svg, tree, text))
    return findings


def audit_caliber_brand(root: Path = ROOT) -> list[str]:
    findings: list[str] = []
    brand_dir = root / "docs" / "brand"
    pack_dir = root / "addons" / "design-qc" / "brand"
    brand_escaped = brand_dir.is_symlink() or not brand_dir.resolve(strict=False).is_relative_to(root.resolve())
    if brand_escaped:
        return ["docs/brand: symlink or escaping brand directory rejected"]

    # 1. palette.json schemaVersion == 4
    pal, pal_err = _load_json_dict(brand_dir / "palette.json", "docs/brand/palette.json")
    if pal_err or pal is None:
        findings.append(pal_err or "missing docs/brand/palette.json")
    else:
        if pal.get("schemaVersion") != 4:
            findings.append(f"docs/brand/palette.json schemaVersion={pal.get('schemaVersion')}, expected 4")
        colors = pal.get("colors") if isinstance(pal.get("colors"), dict) else {}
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

    # 2. First-party SVGs under docs/brand (excluding clients/, case-insensitive .svg)
    brand_svgs = sorted(p for p in brand_dir.rglob("*") if p.is_file() and p.suffix.casefold() == ".svg") if brand_dir.is_dir() else []
    first_party_svgs = [p for p in brand_svgs if "clients" not in p.relative_to(brand_dir).parts]
    if not first_party_svgs:
        findings.append("no first-party SVGs found under docs/brand")
    for svg in first_party_svgs:
        is_shaft = svg.relative_to(brand_dir).parts[0] == "shaft"
        findings.extend(_audit_svg_tree(svg, root, check_mlhvz=True, is_shaft=is_shaft))

    # 3. Migrated docs/assets SVGs must pass full XML/color/security/dark-slab audit too
    assets_dir = root / "docs" / "assets"
    if assets_dir.is_dir():
        for svg in sorted(p for p in assets_dir.iterdir() if p.is_file() and p.suffix.casefold() == ".svg"):
            findings.extend(_audit_svg_tree(svg, root, check_mlhvz=False, is_shaft=False))

    # 4. docs/brand/brand-manifest.json bidirectional SVG coverage, SHA-256 & XML viewBox parity
    manifest_doc, manifest_err = _load_json_dict(brand_dir / "brand-manifest.json", "docs/brand/brand-manifest.json")
    if manifest_err:
        findings.append(manifest_err)
    if manifest_doc is not None:
        entries: list[tuple[str, dict]] = []
        fp_raw = manifest_doc.get("first_party")
        if fp_raw is not None and not isinstance(fp_raw, dict):
            findings.append("docs/brand/brand-manifest.json: first_party must be an object")
        else:
            for brand_key, brand_val in (fp_raw or {}).items():
                if not isinstance(brand_val, dict):
                    findings.append(f"docs/brand/brand-manifest.json: first_party.{brand_key} must be an object")
                    continue
                assets_raw = brand_val.get("assets")
                if assets_raw is not None and not isinstance(assets_raw, dict):
                    findings.append(f"docs/brand/brand-manifest.json: first_party.{brand_key}.assets must be an object")
                    continue
                for asset_key, asset_val in (assets_raw or {}).items():
                    if isinstance(asset_val, dict):
                        entries.append((f"first_party.{brand_key}.{asset_key}", asset_val))
        cl_raw = manifest_doc.get("clients")
        if cl_raw is not None and not isinstance(cl_raw, dict):
            findings.append("docs/brand/brand-manifest.json: clients must be an object")
        else:
            for client_key, client_val in (cl_raw or {}).items():
                if isinstance(client_val, dict):
                    entries.append((f"clients.{client_key}", client_val))
        manifest_svgs: set[str] = set()
        for label, entry in entries:
            target, p_err, rel_p = _safe_rel_file(brand_dir, entry.get("path"), f"brand-manifest:{label}")
            if p_err or target is None:
                findings.append(p_err or f"brand-manifest:{label}: invalid path")
                continue
            manifest_svgs.add(rel_p)
            if not target.is_file():
                findings.append(f"brand-manifest:{label}: missing docs/brand/{rel_p}")
                continue
            raw = target.read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry.get("sha256"):
                findings.append(f"brand-manifest:{label}: sha256 mismatch for {rel_p}")
            try:
                root_el = ET.fromstring(raw.decode("utf-8"))  # nosec B314
                vb = root_el.attrib.get("viewBox")
            except (UnicodeError, ET.ParseError):
                vb = None
            if vb != entry.get("viewBox"):
                findings.append(f"brand-manifest:{label}: viewBox mismatch for {rel_p}")
        disk_svgs = {p.relative_to(brand_dir).as_posix() for p in brand_svgs}
        for unlisted in sorted(disk_svgs - manifest_svgs):
            findings.append(f"brand-manifest: unlisted SVG docs/brand/{unlisted}")

    # 5. addons/design-qc/brand 100% bidirectional SHA-256 parity with docs/brand
    pack_manifest, pack_err = _load_json_dict(pack_dir / "MANIFEST.json", "addons/design-qc/brand/MANIFEST.json")
    if pack_err or pack_manifest is None:
        findings.append(pack_err or "missing addons/design-qc/brand/MANIFEST.json")
    else:
        listed_pack: set[str] = set()
        files_raw = pack_manifest.get("files")
        if not isinstance(files_raw, list):
            findings.append("addons/design-qc/brand/MANIFEST.json: files must be a list")
            files_raw = []
        for row in files_raw:
            if not isinstance(row, dict):
                findings.append("addons/design-qc/brand/MANIFEST.json: entry must be an object")
                continue
            p_file, p_err, name = _safe_rel_file(pack_dir, row.get("path"), "design-qc/brand")
            d_file, d_err, _ = _safe_rel_file(brand_dir, row.get("path"), "docs/brand")
            if p_err or d_err or p_file is None or d_file is None:
                findings.append(p_err or d_err or "design-qc/brand: invalid path")
                continue
            listed_pack.add(name)
            if not p_file.is_file() or not d_file.is_file():
                findings.append(f"design-qc/brand parity missing file: {name}")
                continue
            p_bytes = p_file.read_bytes()
            d_bytes = d_file.read_bytes()
            if p_bytes != d_bytes:
                findings.append(f"design-qc/brand byte mismatch with docs/brand/{name}")
            if hashlib.sha256(p_bytes).hexdigest() != row.get("sha256"):
                findings.append(f"design-qc/brand MANIFEST.json sha256 mismatch for {name}")
        disk_pack = {
            p.relative_to(pack_dir).as_posix()
            for p in pack_dir.rglob("*")
            if p.is_file() and p.name != "MANIFEST.json"
        }
        for unlisted in sorted(disk_pack - listed_pack):
            findings.append(f"design-qc/brand: unlisted file addons/design-qc/brand/{unlisted}")

    # 6. Runtime, design-QC scripts/rules/templates, and installer source scan (hex, rgb/rgba, hsl/hsla)
    legacy_set = set(LEGACY_HEX)
    for rel_dir in _CODE_SCAN_ROOTS:
        scan_dir = root / rel_dir
        if not scan_dir.is_dir():
            continue
        for src in sorted(scan_dir.rglob("*")):
            if not src.is_file() or src.suffix not in _CODE_SCAN_SUFFIXES:
                continue
            rel = src.relative_to(root).as_posix()
            for lineno, line in enumerate(src.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                found = sorted(_extract_colors(line) & legacy_set)
                if not found:
                    continue
                stripped = line.lstrip()
                allowed = any(
                    path == rel and stripped.startswith(prefix) and set(found) <= allow_hex
                    for path, prefix, allow_hex in _AUDITOR_ALLOWLIST
                )
                if allowed:
                    continue
                findings.append(f"{rel}:{lineno}: legacy Caliber hex {found} found")

    # 7. Caliber Duo v1.0.0 exact-pin font suite gate (#1315)
    fonts_dir = brand_dir / "fonts"
    if fonts_dir.is_symlink() or not fonts_dir.is_dir():
        findings.append("docs/brand/fonts: missing or symlinked fonts directory")
    else:
        allowed_fonts_entries = {"caliber-duo-font-manifest.json", "caliber-duo.css"} | _CALIBER_DUO_FONT_FILES
        for walk_root, dirnames, filenames in os.walk(fonts_dir, followlinks=False):
            wr = Path(walk_root)
            for name in sorted(dirnames):
                dp = wr / name
                rel_d = dp.relative_to(fonts_dir).as_posix()
                findings.append(f"docs/brand/fonts/{rel_d}: {'symlink' if dp.is_symlink() else 'unexpected subdirectory'} rejected")
            for name in sorted(filenames):
                fp = wr / name
                rel_f = fp.relative_to(fonts_dir).as_posix()
                if fp.is_symlink():
                    findings.append(f"docs/brand/fonts/{rel_f}: symlink rejected")
                elif wr == fonts_dir and name not in allowed_fonts_entries:
                    findings.append(f"docs/brand/fonts/{rel_f}: unexpected file rejected")
        fm, fm_err = _load_json_dict(fonts_dir / "caliber-duo-font-manifest.json", "docs/brand/fonts/caliber-duo-font-manifest.json")
        if fm_err or fm is None:
            findings.append(fm_err or "missing docs/brand/fonts/caliber-duo-font-manifest.json")
        else:
            if fm.get("fontSuiteId") != "caliber-duo-v1":
                findings.append(f"caliber-duo-font-manifest.json fontSuiteId={fm.get('fontSuiteId')!r}, expected 'caliber-duo-v1'")
            if "pendingUpstream" in fm:
                findings.append("caliber-duo-font-manifest.json: pendingUpstream is forbidden for caliber-duo-v1")
            fonts_list = fm.get("fonts")
            expected_by_key = {(fam, wt): (wf, wsz, wsha, tf, tsz, tsha) for fam, wt, wf, wsz, wsha, tf, tsz, tsha in _CALIBER_DUO_EXPECTED}
            seen_keys: set[tuple[str, int]] = set()
            if not isinstance(fonts_list, list) or len(fonts_list) != len(expected_by_key):
                findings.append(f"caliber-duo-font-manifest.json: expected exactly {len(expected_by_key)} font entries")
            else:
                for font in fonts_list:
                    if not isinstance(font, dict):
                        findings.append("caliber-duo-font-manifest.json: font entry must be an object")
                        continue
                    fam, w_val = font.get("family"), font.get("weight")
                    key = (fam, w_val) if isinstance(fam, str) and isinstance(w_val, int) and not isinstance(w_val, bool) else None
                    if key is None or key not in expected_by_key or key in seen_keys:
                        findings.append(f"caliber-duo-font-manifest.json: unexpected or duplicate font entry {fam!r}/{w_val!r}")
                        continue
                    seen_keys.add(key)
                    wf, wsz, wsha, tf, tsz, tsha = expected_by_key[key]
                    for slot, exp_f, exp_sz, exp_sha in (("woff2", wf, wsz, wsha), ("ttf", tf, tsz, tsha)):
                        meta = font.get(slot)
                        if not isinstance(meta, dict) or meta.get("file") != exp_f or meta.get("bytes") != exp_sz or isinstance(meta.get("bytes"), bool) or meta.get("sha256") != exp_sha:
                            findings.append(f"caliber-duo-font-manifest.json: {key} {slot} pin mismatch (expected {exp_f}, {exp_sz} B)")
        for _fam, _wt, wf, wsz, wsha, tf, tsz, tsha in _CALIBER_DUO_EXPECTED:
            for fname, exp_sz, exp_sha in ((wf, wsz, wsha), (tf, tsz, tsha)):
                fp, f_err, _ = _safe_rel_file(fonts_dir, fname, "docs/brand/fonts")
                if f_err or fp is None or not fp.is_file():
                    findings.append(f_err or f"docs/brand/fonts/{fname}: missing font asset")
                    continue
                raw = fp.read_bytes()
                if len(raw) != exp_sz or hashlib.sha256(raw).hexdigest() != exp_sha:
                    findings.append(f"docs/brand/fonts/{fname}: exact byte/sha256 pin mismatch")
        css_fp, css_err, _ = _safe_rel_file(fonts_dir, "caliber-duo.css", "docs/brand/fonts")
        if css_err or css_fp is None or not css_fp.is_file():
            findings.append(css_err or "docs/brand/fonts/caliber-duo.css: missing stylesheet")
        else:
            css_raw = css_fp.read_bytes()
            if (len(css_raw), hashlib.sha256(css_raw).hexdigest()) != _CALIBER_DUO_CSS_PIN:
                findings.append("docs/brand/fonts/caliber-duo.css: exact byte/sha256 pin mismatch")
    for lockup_name in ("chaos-engine-lockup-light.svg", "chaos-engine-lockup-dark.svg"):
        lp = brand_dir / lockup_name
        if lp.is_file():
            try:
                aria = ET.fromstring(lp.read_text(encoding="utf-8")).attrib.get("aria-label", "")
            except (UnicodeError, ET.ParseError) as exc:
                findings.append(f"docs/brand/{lockup_name}: malformed SVG ({exc})")
                continue
            if aria != "Chaos Engine":
                findings.append(f"docs/brand/{lockup_name}: aria-label={aria!r}, expected 'Chaos Engine'")
    if isinstance(manifest_doc, dict):
        canon = manifest_doc.get("canonicalNames")
        if not isinstance(canon, dict):
            findings.append("brand-manifest.json: missing or invalid canonicalNames object")
        else:
            expected_canon = {"chaos-engine": "Chaos Engine", "shaft": "SHAFT Engine", "automatest": "Automatest"}
            for k, v in expected_canon.items():
                if canon.get(k) != v:
                    findings.append(f"brand-manifest.json canonicalNames[{k!r}]={canon.get(k)!r}, expected {v!r}")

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
