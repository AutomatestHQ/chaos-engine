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

    # 3. Migrated docs/assets SVGs must pass full XML/color/security/dark-slab audit too
    assets_dir = root / "docs" / "assets"
    if assets_dir.is_dir():
        for svg in sorted(assets_dir.glob("*.svg")):
            findings.extend(_audit_svg_tree(svg, root, check_mlhvz=False, is_shaft=False))

    # 4. docs/brand/brand-manifest.json bidirectional SVG coverage, SHA-256 & XML viewBox parity
    manifest_path = brand_dir / "brand-manifest.json"
    manifest_doc: object = None
    if manifest_path.is_symlink():
        findings.append("docs/brand/brand-manifest.json: symlink manifest rejected")
    elif not manifest_path.is_file():
        findings.append("missing docs/brand/brand-manifest.json")
    else:
        try:
            manifest_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            findings.append(f"docs/brand/brand-manifest.json: unreadable or malformed JSON ({exc})")
        else:
            if not isinstance(manifest_doc, dict):
                findings.append("docs/brand/brand-manifest.json: root must be a JSON object")
                manifest_doc = None
    if isinstance(manifest_doc, dict):
        manifest = manifest_doc
        entries: list[tuple[str, dict]] = []
        fp_raw = manifest.get("first_party")
        if fp_raw is not None and not isinstance(fp_raw, dict):
            findings.append("docs/brand/brand-manifest.json: first_party must be an object")
        else:
            for brand_key, brand_val in (fp_raw or {}).items():
                if isinstance(brand_val, dict) and isinstance(brand_val.get("assets"), dict):
                    for asset_key, asset_val in brand_val["assets"].items():
                        if isinstance(asset_val, dict):
                            entries.append((f"first_party.{brand_key}.{asset_key}", asset_val))
        cl_raw = manifest.get("clients")
        if cl_raw is not None and not isinstance(cl_raw, dict):
            findings.append("docs/brand/brand-manifest.json: clients must be an object")
        else:
            for client_key, client_val in (cl_raw or {}).items():
                if isinstance(client_val, dict):
                    entries.append((f"clients.{client_key}", client_val))
        manifest_svgs: set[str] = set()
        for label, entry in entries:
            rel_p = Path(str(entry.get("path") or "")).as_posix()
            manifest_svgs.add(rel_p)
            target = brand_dir / rel_p
            if target.is_symlink():
                findings.append(f"brand-manifest:{label}: symlink SVG rejected docs/brand/{rel_p}")
                continue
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

    # 5. addons/design-qc/brand 100% bidirectional SHA-256 parity with docs/brand
    pack_manifest_path = pack_dir / "MANIFEST.json"
    if not pack_manifest_path.is_file():
        findings.append("missing addons/design-qc/brand/MANIFEST.json")
    else:
        pack_manifest = json.loads(pack_manifest_path.read_text(encoding="utf-8"))
        listed_pack: set[str] = set()
        for row in pack_manifest.get("files") or []:
            name = Path(str(row.get("path") or "")).as_posix()
            listed_pack.add(name)
            p_file = pack_dir / name
            d_file = brand_dir / name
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

    # 7. Caliber Duo v1.0.0 font manifest & Space-Separated Title Case gate (#1315)
    font_manifest_path = brand_dir / "fonts" / "caliber-duo-font-manifest.json"
    if not (font_manifest_path.exists() or font_manifest_path.is_symlink()):
        if brand_dir.exists():
            findings.append("missing docs/brand/fonts/caliber-duo-font-manifest.json")
    else:
        import struct as _struct
        _fm_err = object()
        fonts_dir = font_manifest_path.parent
        brand_root = brand_dir.resolve()
        fonts_root = fonts_dir.resolve(strict=False)
        fonts_dir_ok = not fonts_dir.is_symlink() and not font_manifest_path.is_symlink() and fonts_root.is_relative_to(brand_root)
        if not fonts_dir_ok:
            findings.append("docs/brand/fonts: symlink or escaping fonts directory/manifest rejected")
        fm: object = _fm_err
        if fonts_dir_ok:
            try:
                fm = json.loads(font_manifest_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                findings.append(f"caliber-duo-font-manifest.json: unreadable or malformed JSON ({exc})")

        def _validate_font_rel(raw_name: object) -> tuple[Path | None, str | None, str]:
            if not isinstance(raw_name, str) or "\x00" in raw_name or raw_name != raw_name.strip():
                return None, f"docs/brand/fonts/{raw_name!r}: invalid font path", str(raw_name)
            fname = raw_name
            p_rel = Path(fname)
            if not fname or fname.endswith("/") or not p_rel.parts or p_rel.is_absolute() or ".." in p_rel.parts or "\\" in fname:
                return None, f"docs/brand/fonts/{fname}: invalid font path", fname
            norm = p_rel.as_posix()
            fpath = fonts_dir / fname
            cur = fpath
            while cur != fonts_dir and cur != cur.parent:
                if cur.is_symlink():
                    return None, f"docs/brand/fonts/{norm}: symlink font asset rejected", norm
                cur = cur.parent
            if not fpath.resolve(strict=False).is_relative_to(fonts_root):
                return None, f"docs/brand/fonts/{norm}: font path escapes docs/brand/fonts", norm
            return fpath, None, norm

        def _valid_ttf_bytes(traw: bytes) -> bool:
            if len(traw) < 12 or traw[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                return False
            num_tables = _struct.unpack(">H", traw[4:6])[0]
            header_end = 12 + num_tables * 16
            if num_tables == 0 or header_end > len(traw):
                return False
            seen_tags: set[bytes] = set()
            ranges: list[tuple[int, int]] = []
            for ti in range(num_tables):
                tag, _csum, offset, length = _struct.unpack(">4sIII", traw[12 + ti * 16 : 28 + ti * 16])
                if not all(0x20 <= b <= 0x7E for b in tag) or tag in seen_tags or offset < header_end or length == 0 or offset + length > len(traw):
                    return False
                seen_tags.add(tag)
                ranges.append((offset, offset + length))
            ranges.sort()
            for idx_r in range(1, len(ranges)):
                if ranges[idx_r - 1][1] > ranges[idx_r][0]:
                    return False
            return True

        def _valid_size_sha(raw: bytes, entry: dict) -> bool:
            sz, sha = entry.get("bytes"), entry.get("sha256")
            return isinstance(sz, int) and not isinstance(sz, bool) and isinstance(sha, str) and len(raw) == sz and hashlib.sha256(raw).hexdigest() == sha

        if fonts_dir_ok and fm is not _fm_err and not isinstance(fm, dict):
            findings.append("caliber-duo-font-manifest.json: root must be a JSON object")
        elif isinstance(fm, dict):
            if fm.get("fontSuiteId") != "caliber-duo-v1":
                findings.append(f"caliber-duo-font-manifest.json fontSuiteId={fm.get('fontSuiteId')!r}, expected 'caliber-duo-v1'")
            pending: set[str] = set()
            if "pendingUpstream" in fm:
                pending_raw = fm.get("pendingUpstream")
                if not isinstance(pending_raw, dict):
                    findings.append("caliber-duo-font-manifest.json: pendingUpstream must be an object")
                else:
                    corrupt_list = pending_raw.get("corruptWoff2")
                    if not isinstance(corrupt_list, list) or not corrupt_list:
                        findings.append("caliber-duo-font-manifest.json: pendingUpstream.corruptWoff2 must be a non-empty list")
                    else:
                        for item in corrupt_list:
                            if not isinstance(item, dict) or not isinstance(item.get("file"), str) or not item.get("file"):
                                findings.append(f"caliber-duo-font-manifest.json: invalid pendingUpstream.corruptWoff2 item {item!r}")
                                continue
                            ppath, err, norm = _validate_font_rel(item.get("file"))
                            if err:
                                findings.append(err)
                                continue
                            pending.add(norm)
                            if ppath is not None and (ppath.is_symlink() or ppath.exists()):
                                findings.append(f"docs/brand/fonts/{norm}: corrupt pendingUpstream asset must not be committed")
            fonts_list = fm.get("fonts")
            if not isinstance(fonts_list, list):
                findings.append("caliber-duo-font-manifest.json: fonts must be a list")
                fonts_list = []
            seen_weights: set[int] = set()
            seen_pairs: set[tuple[str, int]] = set()
            seen_woff_files: set[str] = set()
            seen_ttf_files: set[str] = set()
            seen_inodes: set[tuple[int, int]] = set()
            seen_shas: set[str] = set()
            pending_weights: set[int] = set()
            expected_faces: set[tuple[str, int, str]] = set()
            for font in fonts_list:
                if not isinstance(font, dict):
                    findings.append("caliber-duo-font-manifest.json: font entry must be an object")
                    continue
                w_val = font.get("weight")
                fam = font.get("family")
                if not isinstance(w_val, int) or isinstance(w_val, bool) or not isinstance(fam, str) or not fam.strip():
                    findings.append(f"caliber-duo-font-manifest.json: invalid family/weight {fam!r}/{w_val!r}")
                    continue
                pair = (fam.strip(), w_val)
                if pair in seen_pairs or w_val in seen_weights or w_val in pending_weights:
                    findings.append(f"caliber-duo-font-manifest.json: duplicate font weight/entry {pair!r}")
                    continue
                seen_pairs.add(pair)
                woff = font.get("woff2")
                woff_ok = False
                woff_pending = False
                woff_norm = ""
                if not isinstance(woff, dict):
                    findings.append(f"caliber-duo-font-manifest.json: weight {w_val} missing woff2 object")
                else:
                    fpath, err, norm = _validate_font_rel(woff.get("file"))
                    if err or fpath is None:
                        findings.append(err or "docs/brand/fonts/: invalid font path")
                    elif norm in seen_woff_files:
                        findings.append(f"docs/brand/fonts/{norm}: duplicate woff2 file reference")
                    else:
                        seen_woff_files.add(norm)
                        woff_norm = norm
                        if norm in pending:
                            woff_pending = True
                            if fpath.is_symlink() or fpath.exists():
                                findings.append(f"docs/brand/fonts/{norm}: corrupt pendingUpstream asset must not be committed")
                            else:
                                woff_ok = True
                        elif not fpath.is_file():
                            findings.append(f"docs/brand/fonts/{norm}: missing valid woff2 font asset")
                        else:
                            raw = fpath.read_bytes()
                            st_f = fpath.stat()
                            ino = (st_f.st_dev, st_f.st_ino)
                            sha_f = hashlib.sha256(raw).hexdigest()
                            if len(raw) < 48 or raw[:4] != b"wOF2" or _struct.unpack(">I", raw[8:12])[0] != len(raw):
                                findings.append(f"docs/brand/fonts/{norm}: invalid woff2 magic or header length")
                            elif not _valid_size_sha(raw, woff):
                                findings.append(f"docs/brand/fonts/{norm}: size/sha256 mismatch against manifest")
                            elif ino in seen_inodes or sha_f in seen_shas:
                                findings.append(f"docs/brand/fonts/{norm}: duplicate/aliased font asset content")
                            else:
                                seen_inodes.add(ino)
                                seen_shas.add(sha_f)
                                woff_ok = True
                                expected_faces.add((fam.strip(), w_val, norm))
                ttf = font.get("ttf")
                ttf_ok = False
                if ttf is None:
                    findings.append(f"caliber-duo-font-manifest.json: weight {w_val} missing ttf master")
                elif not isinstance(ttf, dict):
                    findings.append(f"caliber-duo-font-manifest.json: weight {w_val} invalid ttf object")
                else:
                    tpath, err, tnorm = _validate_font_rel(ttf.get("file"))
                    if err or tpath is None:
                        findings.append(err or "docs/brand/fonts/: invalid font path")
                    elif tnorm in seen_ttf_files:
                        findings.append(f"docs/brand/fonts/{tnorm}: duplicate ttf file reference")
                    else:
                        seen_ttf_files.add(tnorm)
                        if not tpath.is_file():
                            findings.append(f"docs/brand/fonts/{tnorm}: missing valid ttf font asset")
                        else:
                            traw = tpath.read_bytes()
                            st_t = tpath.stat()
                            ino_t = (st_t.st_dev, st_t.st_ino)
                            sha_t = hashlib.sha256(traw).hexdigest()
                            if not _valid_ttf_bytes(traw):
                                findings.append(f"docs/brand/fonts/{tnorm}: invalid ttf magic header or table directory")
                            elif not _valid_size_sha(traw, ttf):
                                findings.append(f"docs/brand/fonts/{tnorm}: size/sha256 mismatch against manifest")
                            elif ino_t in seen_inodes or sha_t in seen_shas:
                                findings.append(f"docs/brand/fonts/{tnorm}: duplicate/aliased font asset content")
                            else:
                                seen_inodes.add(ino_t)
                                seen_shas.add(sha_t)
                                ttf_ok = True
                if woff_ok and ttf_ok:
                    (pending_weights if woff_pending else seen_weights).add(w_val)
                del woff_norm
            listed_font_files = seen_woff_files | seen_ttf_files
            for disk_f in sorted(fonts_dir.rglob("*")):
                if disk_f.is_file() and disk_f.suffix.lower() in {".woff2", ".ttf"}:
                    rel_f = disk_f.relative_to(fonts_dir).as_posix()
                    if rel_f not in listed_font_files:
                        findings.append(f"docs/brand/fonts/{rel_f}: unlisted font asset")
            unmatched_pending = sorted(pending - seen_woff_files)
            if unmatched_pending:
                findings.append(f"caliber-duo-font-manifest.json: pendingUpstream lists undeclared font(s): {unmatched_pending}")
            required_weights = {400, 500, 600, 700}
            if len(pending_weights) > 1:
                findings.append("caliber-duo-font-manifest.json: pendingUpstream cannot exempt more than 1 weight")
            covered_weights = seen_weights | pending_weights
            if not required_weights.issubset(covered_weights):
                findings.append(f"caliber-duo-font-manifest.json missing required weights: {sorted(required_weights - covered_weights)}")
            css_path = fonts_dir / "caliber-duo.css"
            if css_path.exists() or css_path.is_symlink():
                if css_path.is_symlink() or not css_path.is_file():
                    findings.append("docs/brand/fonts/caliber-duo.css: symlink or non-regular CSS rejected")
                else:
                    try:
                        css_text = css_path.read_text(encoding="utf-8")
                    except (OSError, UnicodeError) as exc:
                        findings.append(f"docs/brand/fonts/caliber-duo.css: unreadable or invalid UTF-8 ({exc})")
                    else:
                        css_nc = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
                        if "'JetBrains Mono'" not in css_nc:
                            findings.append("docs/brand/fonts/caliber-duo.css: missing required token \"'JetBrains Mono'\"")
                        found_faces: set[tuple[str, int, str]] = set()
                        for blk in re.findall(r"@font-face\s*\{([^{}]*)\}", css_nc, flags=re.I):
                            mf = re.search(r"font-family\s*:\s*['\"]([^'\"]+)['\"]", blk, re.I)
                            mw = re.search(r"font-weight\s*:\s*(\d+)", blk, re.I)
                            ms = re.search(r"url\(\s*['\"]?(?:\./)?([^'\"()]+)['\"]?\s*\)", blk, re.I)
                            if mf and mw and ms:
                                found_faces.add((mf.group(1).strip(), int(mw.group(1)), ms.group(1).strip()))
                        for face in sorted(expected_faces):
                            if face not in found_faces:
                                findings.append(f"docs/brand/fonts/caliber-duo.css: missing @font-face {face!r}")
                        for p_file in sorted(pending):
                            if p_file in css_nc:
                                findings.append(f"docs/brand/fonts/caliber-duo.css: references pending woff2 {p_file!r}")
                        if not pending_weights and "pending clean re-upload" in css_text.casefold():
                            findings.append("docs/brand/fonts/caliber-duo.css: stale pendingUpstream comment present")
            else:
                findings.append("docs/brand/fonts/caliber-duo.css: missing stylesheet")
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
