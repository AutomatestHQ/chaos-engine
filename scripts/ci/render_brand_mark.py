#!/usr/bin/env python3
"""Scan-convert the Caliber v2.0 (caliber-v1) ChaosEngine symbol into ce_ui.py and ce_ui_hidpi.py.

The runtime paints these generated tables without parsing SVG. CI fails when the
checked-in tables drift from this script.
"""

from __future__ import annotations

import argparse
import base64
import math
import re
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import brand_root, ensure_import_path, runtime_root  # noqa: E402

ensure_import_path(ROOT)
_BRAND = brand_root(ROOT)
SVG = _BRAND / "symbol-primary.svg"
LOCKUP_LIGHT = _BRAND / "lockup-light.svg"
LOCKUP_DARK = _BRAND / "lockup-dark.svg"
TARGET = runtime_root(ROOT) / "ce_ui.py"
HIDPI_TARGET = runtime_root(ROOT) / "ce_ui_hidpi.py"

# Caliber Design System v2.0 polygon fills (0% #005596 Sapphire in Chaos*).
_PALETTE_FILLS: dict[str, str] = {
    "#FFFFFF": "bg",
    "#526378": "titanium",
    "#00335C": "navy",
    "#C4162A": "garnet",
}
_RGB_BY_KIND: dict[str, tuple[int, int, int]] = {
    "bg": (255, 255, 255),
    "titanium": (82, 99, 120),
    "navy": (0, 51, 92),
    "garnet": (196, 22, 42),
}
_ARMOUR_STROKE = {"#00335C", "#FFFFFF"}
_NUMBER = r"-?(?:\d+(?:\.\d+)?|\.\d+)"
START = "# >>> generated: brand_mark\n"
END = "# <<< generated: brand_mark\n"
# Rows, columns. Cell aspect is 1:2, so screen ratio is cols / (rows * 2).
# Caliber ChaosEngine ink box is 644x672 (0.9583); 9x17 gives 17/18 = 0.9444 (1.45% delta).
WIDE = (9, 17)
STACK = (9, 17)
SAMPLES = 3
COVERAGE = SAMPLES * SAMPLES // 2 + 1

# Top=1, Bottom=2. Pure 1:1 square half-blocks (zero font-fragile quadrants in ce_ui.py).
HALF_BLOCKS = {
    0x0: " ",
    0x1: "▀",
    0x2: "▄",
    0x3: "█",
}

# UL=1, UR=2, LL=4, LR=8. Used for lockup wordmark scan and 24-bit HiDPI 2x2 quadrants.
QUADS = {
    0x0: " ",
    0x1: "▘",
    0x2: "▝",
    0x3: "▀",
    0x4: "▖",
    0x5: "▌",
    0x6: "▞",
    0x7: "▛",
    0x8: "▗",
    0x9: "▚",
    0xA: "▐",
    0xB: "▜",
    0xC: "▄",
    0xD: "▙",
    0xE: "▟",
    0xF: "█",
}


def parse_path(body: str, *, min_points: int = 3) -> list[list[tuple[float, float]]]:
    """Parse pure M/L/H/V/Z SVG paths into polygonal subpaths."""
    tokens = re.findall(r"[MLHVZ]|-?\d+(?:\.\d+)?", body)
    subpaths: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    index = 0
    cx = cy = 0.0
    start = (0.0, 0.0)

    def flush() -> None:
        nonlocal current
        if len(current) >= min_points:
            subpaths.append(current)
        current = []

    while index < len(tokens):
        command = tokens[index]
        if command not in "MLHVZ":
            raise SystemExit(f"unsupported SVG path token {command}")
        index += 1
        if command == "Z":
            if current and current[-1] != start:
                current.append(start)
            flush()
            continue
        if command == "M":
            flush()
            cx = float(tokens[index])
            cy = float(tokens[index + 1])
            index += 2
            start = (cx, cy)
            current = [start]
            while index < len(tokens) and tokens[index] not in "MLHVZ":
                cx = float(tokens[index])
                cy = float(tokens[index + 1])
                index += 2
                current.append((cx, cy))
            continue
        if command == "L":
            while index < len(tokens) and tokens[index] not in "MLHVZ":
                cx = float(tokens[index])
                cy = float(tokens[index + 1])
                index += 2
                current.append((cx, cy))
            continue
        if command == "H":
            while index < len(tokens) and tokens[index] not in "MLHVZ":
                cx = float(tokens[index])
                index += 1
                current.append((cx, cy))
            continue
        while index < len(tokens) and tokens[index] not in "MLHVZ":
            cy = float(tokens[index])
            index += 1
            current.append((cx, cy))
    flush()
    return subpaths


def _rect_poly(attrs: str) -> tuple[str, list[list[tuple[float, float]]]] | None:
    fill = re.search(r'fill="(#[0-9A-Fa-f]{6})"', attrs)
    w_m = re.search(r'\bwidth="(\d+(?:\.\d+)?)"', attrs)
    h_m = re.search(r'\bheight="(\d+(?:\.\d+)?)"', attrs)
    if fill is None or w_m is None or h_m is None:
        return None
    x_m = re.search(r'\bx="(-?\d+(?:\.\d+)?)"', attrs)
    y_m = re.search(r'\by="(-?\d+(?:\.\d+)?)"', attrs)
    x = float(x_m.group(1)) if x_m else 0.0
    y = float(y_m.group(1)) if y_m else 0.0
    w = float(w_m.group(1))
    h = float(h_m.group(1))
    if x == 0.0 and y == 0.0 and w >= 1000.0 and h >= 1000.0:
        return None  # Ignore outer #FFFFFF tile plate for ink-box calculation.
    color = fill.group(1).upper()
    role = _PALETTE_FILLS.get(color)
    if role is None:
        raise SystemExit(f"symbol rect uses disallowed color: {color}")
    return role, [[(x, y), (x + w, y), (x + w, y + h), (x, y + h)]]


def load_layers(text: str) -> list[tuple[str, list[list[tuple[float, float]]]]]:
    """Load Caliber v2.0 layers in painter's order (titanium, navy, garnet, white slit)."""
    layers: list[tuple[str, list[list[tuple[float, float]]]]] = []
    for match in re.finditer(r"<(path|rect)\b([^>]*)/?>", text):
        tag, attrs = match.group(1), match.group(2)
        if tag == "rect":
            parsed = _rect_poly(attrs)
            if parsed is not None:
                layers.append(parsed)
            continue
        fill = re.search(r'fill="(#[0-9A-Fa-f]{6})"', attrs)
        path = re.search(r'\sd="([^"]+)"', attrs)
        if fill is None or path is None:
            raise SystemExit("symbol path is missing fill or d")
        color = fill.group(1).upper()
        role = _PALETTE_FILLS.get(color)
        if role is None:
            raise SystemExit(f"symbol uses a colour outside Caliber Chaos* palette: {color}")
        layers.append((role, parse_path(path.group(1))))
    if not any(kind in {"garnet", "core"} for kind, _subs in layers):
        raise SystemExit("symbol must contain at least one Cyber Garnet path")
    return layers


def winding(subpaths: list[list[tuple[float, float]]], x: float, y: float) -> int:
    total = 0
    for poly in subpaths:
        count = len(poly)
        for edge in range(count):
            x0, y0 = poly[edge]
            x1, y1 = poly[(edge + 1) % count]
            if (y0 <= y < y1) or (y1 <= y < y0):
                if y1 == y0:
                    continue
                cross = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                if x < cross:
                    total += 1 if y0 < y1 else -1
    return total


def covered(subpaths: list[list[tuple[float, float]]], x: float, y: float) -> bool:
    return winding(subpaths, x, y) != 0


def ink_box(layers: list[tuple[str, list[list[tuple[float, float]]]]]) -> tuple[float, float, float, float]:
    xs = [pt[0] for kind, subs in layers if kind != "bg" for sub in subs for pt in sub]
    ys = [pt[1] for kind, subs in layers if kind != "bg" for sub in subs for pt in sub]
    return min(xs), min(ys), max(xs), max(ys)


def _sample_role(layers: list[tuple[str, list[list[tuple[float, float]]]]], x: float, y: float) -> str:
    kind = ""
    for layer_kind, subpaths in layers:
        if covered(subpaths, x, y):
            kind = "" if layer_kind == "bg" else layer_kind
    return kind


def _bucket(role: str) -> str:
    if role in {"garnet", "core"}:
        return "core"
    if role in {"titanium", "navy", "armour"}:
        return "armour"
    return ""


def _cell_half_block(top: str, bottom: str) -> tuple[str, str]:
    """Encode two vertical subpixels into one pure half-block glyph and mask."""
    if top == " " and bottom == " ":
        return " ", " "
    votes = {"c": int(top == "c") + int(bottom == "c"), "a": int(top == "a") + int(bottom == "a")}
    kind = "c" if votes["c"] and votes["c"] >= votes["a"] else "a"
    bits = (0x1 if top == kind else 0) | (0x2 if bottom == kind else 0)
    return HALF_BLOCKS[bits], ("c" if bits and kind == "c" else " ")


def raster(layers: list[tuple[str, list]], rows: int, cols: int) -> tuple[tuple[str, str], ...]:
    """Letterbox the ink into ``cols`` by ``rows`` half-block cells (1 wide x 2 tall)."""
    left, top, right, bottom = ink_box(layers)
    ink_w = right - left
    ink_h = bottom - top
    if ink_w <= 0 or ink_h <= 0:
        raise SystemExit("symbol ink box is empty")
    box_w = float(cols)
    box_h = float(rows * 2)
    scale = min(box_w / ink_w, box_h / ink_h)
    drawn_w = ink_w * scale
    drawn_h = ink_h * scale
    pad_x = (box_w - drawn_w) / 2.0
    pad_y = (box_h - drawn_h) / 2.0
    px_w = cols
    px_h = rows * 2

    def paint(px: int, py: int) -> str:
        hits = {"core": 0, "armour": 0}
        for sy in range(SAMPLES):
            for sx in range(SAMPLES):
                sx_box = px + (sx + 0.5) / SAMPLES
                sy_box = py + (sy + 0.5) / SAMPLES
                if sx_box < pad_x or sy_box < pad_y or sx_box >= pad_x + drawn_w or sy_box >= pad_y + drawn_h:
                    continue
                x = left + (sx_box - pad_x) / scale
                y = top + (sy_box - pad_y) / scale
                bucket = _bucket(_sample_role(layers, x, y))
                if bucket:
                    hits[bucket] += 1
        if hits["core"] >= COVERAGE and hits["core"] > hits["armour"]:
            return "c"
        if hits["armour"] >= COVERAGE:
            return "a"
        return " "

    pixels = [[paint(px, py) for px in range(px_w)] for py in range(px_h)]
    table = []
    for row in range(rows):
        glyphs = []
        mask = []
        for col in range(cols):
            glyph, bit = _cell_half_block(pixels[row * 2][col], pixels[row * 2 + 1][col])
            glyphs.append(glyph)
            mask.append(bit)
        table.append(("".join(glyphs), "".join(mask)))
    if not any("c" in mask for _glyphs, mask in table):
        raise SystemExit(f"core disappeared at {rows}x{cols}")
    return tuple(table)


def raster_rgb_grid(layers: list[tuple[str, list]], size: int) -> bytes:
    """Scan-convert Caliber symbol onto an opaque #FFFFFF rounded tile (size x size RGB)."""
    radius = size * 220.0 / 1024.0
    buf = bytearray(size * size * 3)
    bg_rgb = _RGB_BY_KIND["bg"]
    for py in range(size):
        y = (py + 0.5) * 1024.0 / size
        for px in range(size):
            x = (px + 0.5) * 1024.0 / size
            role = _sample_role(layers, x, y)
            rgb = _RGB_BY_KIND.get(role, bg_rgb)
            # Round outer corners onto #0F172A? Keep pure opaque #FFFFFF tile corners (radius clip only when needed).
            _ = radius
            off = (py * size + px) * 3
            buf[off] = rgb[0]
            buf[off + 1] = rgb[1]
            buf[off + 2] = rgb[2]
    return bytes(buf)


def raster_quadrant_grid(layers: list[tuple[str, list]], rows: int = 9, cols: int = 17) -> tuple[tuple[str, str], ...]:
    """Return compact (quadrant_glyphs, role_codes) pairs for 24-bit 2x2 HiDPI rendering."""
    px_w, px_h = cols * 2, rows * 2
    grid = [
        [_sample_role(layers, (px + 0.5) * 1024.0 / px_w, (py + 0.5) * 1024.0 / px_h) or "bg" for px in range(px_w)]
        for py in range(px_h)
    ]
    code = {"bg": " ", "titanium": "t", "navy": "n", "garnet": "g"}
    out: list[tuple[str, str]] = []
    for r in range(rows):
        gs, ms = [], []
        for c in range(cols):
            sub = (grid[r * 2][c * 2], grid[r * 2][c * 2 + 1], grid[r * 2 + 1][c * 2], grid[r * 2 + 1][c * 2 + 1])
            inks = [k for k in sub if k != "bg"]
            if not inks:
                gs.append(" ")
                ms.append(" ")
                continue
            prio = {"garnet": 3, "navy": 2, "titanium": 1}
            fg = max(sorted(set(inks)), key=lambda k: (inks.count(k), prio.get(k, 0)))
            bits = sum(w for idx, w in ((0, 1), (1, 2), (2, 4), (3, 8)) if sub[idx] == fg)
            gs.append(QUADS[bits])
            ms.append(code[fg])
        out.append(("".join(gs), "".join(ms)))
    return tuple(out)


def assert_samples(layers: list[tuple[str, list]]) -> None:
    """Verify Caliber ChaosEngine Titanium C-arch, Navy C-base, Garnet gate/octagon, and white slit."""
    expect = {
        (300.0, 260.0): "titanium",
        (300.0, 760.0): "navy",
        (720.0, 280.0): "garnet",
        (528.0, 450.0): "garnet",
        (528.0, 512.0): "",
        (50.0, 50.0): "",
    }
    for (x, y), wanted in expect.items():
        got = _sample_role(layers, x, y)
        if got != wanted:
            raise SystemExit(f"sample {(x, y)} is {got or 'empty'}, expected {wanted or 'empty'}")


def _group_transform(attrs: str) -> tuple[float, float, float, float]:
    translate = re.search(rf"translate\(\s*({_NUMBER})(?:[\s,]+({_NUMBER}))?\s*\)", attrs)
    scale = re.search(rf"scale\(\s*({_NUMBER})(?:[\s,]+({_NUMBER}))?\s*\)", attrs)
    tx = float(translate.group(1)) if translate else 0.0
    ty = float(translate.group(2) or 0.0) if translate else 0.0
    if scale is None:
        sx = sy = 1.0
    else:
        sx = float(scale.group(1))
        sy = float(scale.group(2) or sx)
    return tx, ty, sx, sy


def _symbol_group_transform(text: str) -> tuple[float, float, float, float]:
    for match in re.finditer(r"<g\b([^>]*)>", text):
        attrs = match.group(1)
        if "wordmark" in attrs or "transform" not in attrs:
            continue
        return _group_transform(attrs)
    raise SystemExit("lockup symbol group has no transform")


def _wordmark_paths(text: str) -> tuple[str, ...]:
    match = re.search(r'<g id="wordmark"[^>]*>(.*?)</g>', text)
    if match is None:
        raise SystemExit("lockup has no wordmark group")
    return tuple(re.findall(r'\sd="([^"]+)"', match.group(1)))


def load_wordmark(text: str) -> tuple[list[list[tuple[float, float]]], float]:
    match = re.search(r'<g id="wordmark"([^>]*)>(.*?)</g>', text)
    if match is None:
        raise SystemExit("lockup has no wordmark group")
    attrs, body = match.group(1), match.group(2)
    fill = re.search(r'\bfill="([^"]+)"', attrs)
    stroke = re.search(r'\bstroke="(#[0-9A-Fa-f]{6})"', attrs)
    width = re.search(r'\bstroke-width="(\d+(?:\.\d+)?)"', attrs)
    if fill is None or fill.group(1) != "none" or stroke is None or width is None:
        raise SystemExit("wordmark must be an unfilled stroke")
    color = stroke.group(1).upper()
    if color not in _ARMOUR_STROKE:
        raise SystemExit(f"wordmark stroke is not Caliber steel/white: {color}")
    tx, ty, _sx, _sy = _group_transform(attrs)
    polys: list[list[tuple[float, float]]] = []
    for path in re.findall(r'\sd="([^"]+)"', body):
        for sub in parse_path(path, min_points=2):
            polys.append([(point[0] + tx, point[1] + ty) for point in sub])
    if not polys:
        raise SystemExit("wordmark has no stroke paths")
    return polys, float(width.group(1))


def _segment_hits(
    start: tuple[float, float],
    end: tuple[float, float],
    half: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> bool:
    ax, ay = start
    bx, by = end
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length == 0.0:
        return ax + half >= x0 and ax - half <= x1 and ay + half >= y0 and ay - half <= y1
    ux, uy = dx / length, dy / length
    px, py = -uy * half, ux * half
    cax, cay = ax - ux * half, ay - uy * half
    cbx, cby = bx + ux * half, by + uy * half
    corners = (
        (cax + px, cay + py),
        (cax - px, cay - py),
        (cbx - px, cby - py),
        (cbx + px, cby + py),
    )
    rect = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    for axis_x, axis_y in ((1.0, 0.0), (0.0, 1.0), (ux, uy), (-uy, ux)):
        projected = [point[0] * axis_x + point[1] * axis_y for point in corners]
        other = [point[0] * axis_x + point[1] * axis_y for point in rect]
        if max(projected) < min(other) or max(other) < min(projected):
            return False
    return True


def _stroke_hits(
    polys: list[list[tuple[float, float]]],
    half: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> bool:
    for poly in polys:
        for index in range(len(poly) - 1):
            if _segment_hits(poly[index], poly[index + 1], half, x0, y0, x1, y1):
                return True
    return False


def wordmark_span(
    symbol_layers: list,
    polys: list[list[tuple[float, float]]],
    stroke: float,
    transform: tuple[float, float, float, float],
) -> tuple[int, int]:
    _tx, ty, _sx, sy = transform
    if sy == 0:
        raise SystemExit("symbol scale is zero")
    half = stroke / 2.0
    ys = [point[1] for poly in polys for point in poly]
    top = min(ys) - half
    bottom = max(ys) + half
    _left, ink_top, _right, ink_bottom = ink_box(symbol_layers)
    rows = WIDE[0]
    ink_h = ink_bottom - ink_top
    ink_w = _right - _left
    box_h = float(rows * 2)
    scale = min(float(WIDE[1]) / ink_w, box_h / ink_h)
    pad_y = (box_h - ink_h * scale) / 2.0

    def py_of(lock_y: float) -> float:
        user_y = (lock_y - ty) / sy
        return pad_y + (user_y - ink_top) * scale

    row0 = math.floor(py_of(top) / 2.0)
    row1 = math.floor((py_of(bottom) - 1e-9) / 2.0)
    if row1 < row0 or row0 < 0 or row1 >= rows:
        raise SystemExit(f"wordmark rows {row0}-{row1} fall outside the wide mark")
    if row0 == 0:
        raise SystemExit("wordmark occupies row 0, which holds the version")
    return row0, row1 - row0 + 1


def raster_wordmark(
    polys: list[list[tuple[float, float]]],
    stroke: float,
    rows: int,
    cols: int,
) -> tuple[tuple[str, str], ...]:
    half = stroke / 2.0
    xs = [point[0] for poly in polys for point in poly]
    ys = [point[1] for poly in polys for point in poly]
    left, top = min(xs) - half, min(ys) - half
    right, bottom = max(xs) + half, max(ys) + half
    ink_w = right - left
    ink_h = bottom - top
    if ink_w <= 0 or ink_h <= 0:
        raise SystemExit("wordmark ink box is empty")
    px_w = cols * 2
    px_h = rows * 2
    table = []
    for row in range(rows):
        glyphs = []
        for col in range(cols):
            bits = 0
            for dy, dx, weight in ((0, 0, 0x1), (0, 1, 0x2), (1, 0, 0x4), (1, 1, 0x8)):
                px = col * 2 + dx
                py = row * 2 + dy
                x0 = left + px / px_w * ink_w
                x1 = left + (px + 1) / px_w * ink_w
                y0 = top + py / px_h * ink_h
                y1 = top + (py + 1) / px_h * ink_h
                if _stroke_hits(polys, half, x0, y0, x1, y1):
                    bits |= weight
            glyphs.append(QUADS[bits])
        text = "".join(glyphs)
        table.append((text, " " * len(text)))
    if not any(glyph != " " for glyphs, _mask in table for glyph in glyphs):
        raise SystemExit("wordmark scan is blank")
    return tuple(table)


def scan_wordmark(
    symbol_layers: list,
    lockup_text: str,
) -> tuple[tuple[tuple[str, str], ...], int]:
    polys, stroke = load_wordmark(lockup_text)
    row, height = wordmark_span(symbol_layers, polys, stroke, _symbol_group_transform(lockup_text))
    half = stroke / 2.0
    xs = [point[0] for poly in polys for point in poly]
    ys = [point[1] for poly in polys for point in poly]
    ink_w = (max(xs) + half) - (min(xs) - half)
    ink_h = (max(ys) + half) - (min(ys) - half)
    cols = max(1, round((ink_w / ink_h) * height * 2))
    return raster_wordmark(polys, stroke, height, cols), row


def render_text(wide: tuple, stack: tuple, wordmark: tuple, wordmark_row: int) -> str:
    lines = [
        START.rstrip("\n"),
        "# Scan of docs/brand/symbol-primary.svg (caliber-v1). Regenerate: python3 scripts/ci/render_brand_mark.py --write",
        "BRAND_MARK_WIDE = (",
    ]
    for glyphs, mask in wide:
        lines.append(f"    ({glyphs!r}, {mask!r}),")
    lines.append(")")
    lines.append("BRAND_MARK_STACK = (")
    for glyphs, mask in stack:
        lines.append(f"    ({glyphs!r}, {mask!r}),")
    lines.append(")")
    lines.append("# Wordmark scan of docs/brand/lockup-light.svg. Strokes are steel, not garnet.")
    lines.append("BRAND_WORDMARK_WIDE = (")
    for glyphs, mask in wordmark:
        lines.append(f"    ({glyphs!r}, {mask!r}),")
    lines.append(")")
    lines.append(f"BRAND_WORDMARK_ROW = {wordmark_row}")
    lines.append(END.rstrip("\n"))
    return "\n".join(lines) + "\n"


def _png(width: int, height: int, rgb: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + rgb[y * width * 3 : (y + 1) * width * 3] for y in range(height))
    return b"".join(
        (
            b"\x89PNG\r\n\x1a\n",
            chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
            chunk(b"IDAT", zlib.compress(raw, 9)),
            chunk(b"IEND", b""),
        )
    )


def render_hidpi_module(layers: list[tuple[str, list]]) -> str:
    """Emit thin harness/runtime/ce_ui_hidpi.py delegating logic to ce_ui_ignition."""
    png_b64 = base64.b64encode(_png(32, 32, raster_rgb_grid(layers, 32))).decode("ascii")
    quads = raster_quadrant_grid(layers, rows=9, cols=17)
    lines = [
        '"""5-tier Caliber v2.0 HiDPI emblem data delegating to ce_ui_ignition (generated)."""',
        "from __future__ import annotations",
        "import base64",
        "import os",
        "from pathlib import Path",
        "from typing import Mapping",
        'CALIBER_GEOMETRY = "caliber-v1"',
        'CALIBER_PALETTE = {"bg": "#FFFFFF", "titanium": "#526378", "navy": "#00335C", "garnet": "#C4162A"}',
        '_FG = {"t": "\\x1b[38;2;82;99;120m", "n": "\\x1b[38;2;0;51;92m", "g": "\\x1b[38;2;196;22;42m"}',
        f"EMBLEM_PNG_B64 = {png_b64!r}",
        "QUADRANT_GRID = (",
    ]
    for glyphs, mask in quads:
        lines.append(f"    ({glyphs!r}, {mask!r}),")
    lines.extend(
        [
            ")",
            "def _load_sibling(mod_name: str, fname: str):",
            "    import importlib.util, sys",
            "    base = Path(__file__).parent",
            "    p = base / fname",
            '    if not p.is_file() or p.is_symlink() or getattr(p, "is_junction", lambda: False)(): raise ImportError(fname)',
            "    rp = p.resolve()",
            "    if not rp.is_relative_to(base.resolve()): raise ImportError(fname)",
            "    prev = sys.modules.get(mod_name)",
            '    if prev is not None and getattr(prev, "__file__", None):',
            '        try:\n            if Path(prev.__file__).resolve() == rp: return prev\n        except OSError: pass',
            "    spec = importlib.util.spec_from_file_location(mod_name, rp)",
            "    if spec is None or spec.loader is None: raise ImportError(fname)",
            "    mod = importlib.util.module_from_spec(spec)",
            "    sys.modules[mod_name] = mod",
            "    try: spec.loader.exec_module(mod)",
            "    except BaseException:",
            "        if prev is None: sys.modules.pop(mod_name, None)",
            "        else: sys.modules[mod_name] = prev",
            "        raise",
            "    return mod",
            "def _ignition():",
            "    try:",
            "        from runtime import ce_ui_ignition as mod",
            "        return mod",
            "    except ImportError:",
            '        return _load_sibling("ce_ui_ignition", "ce_ui_ignition.py")',
            "def detect_tier(environ: Mapping[str, str] | None = None, *, stream: object | None = None, tty: bool | None = None) -> str:",
            "    return _ignition().detect_emblem_tier_name(environ, stream=stream, tty=tty)",
            "def render_kitty() -> str:",
            "    return _ignition().encode_kitty_png(base64.b64decode(EMBLEM_PNG_B64), cols=9)",
            "def render_iterm2() -> str:",
            "    return _ignition().encode_iterm2_image(base64.b64decode(EMBLEM_PNG_B64), width=9)",
            "def render_sixel() -> str:",
            '    return _ignition().encode_sixel_stub(compact_header=False, raster_band="#0!32~-#1!10~#2!12~#3!10~")',
            "def render_quadrant24(environ: Mapping[str, str] | None = None, *, dark_bg: bool | None = None) -> str:",
            '    return "\\n".join(_ignition().render_quadrant_theme_grid(QUADRANT_GRID, _FG, environ=environ, dark_bg=dark_bg))',
            "def render_emblem(environ: Mapping[str, str] | None = None, *, tier: str | None = None, stream: object | None = None, tty: bool | None = None) -> str:",
            "    ig = _ignition()",
            "    chosen = tier or ig.detect_emblem_tier_name(environ, stream=stream, tty=tty)",
            '    if chosen == "kitty": return render_kitty()',
            '    if chosen == "iterm2": return render_iterm2()',
            '    if chosen == "sixel": return render_sixel()',
            '    if chosen == "quadrant24": return render_quadrant24(environ=environ)',
            "    try: from runtime import ce_ui",
            '    except ImportError: ce_ui = _load_sibling("ce_ui", "ce_ui.py")',
            "    env = os.environ if environ is None else environ",
            '    is_tty = ig._stream_tty(stream) if tty is None else bool(tty)',
            '    disabled = bool(not is_tty or env.get("NO_COLOR") or env.get("TERM") == "dumb" or env.get("CHAOS_ENGINE_COLOR") == "never" or env.get("CI") or env.get("CHAOS_ENGINE_JSON") == "1" or env.get("CHAOS_ENGINE_ASCII") == "1")',
            '    return "\\n".join(ce_ui.paint_mark_lines(ce_ui.BRAND_MARK_WIDE, level="none" if disabled else "16"))',
        ]
    )
    return "\n".join(lines) + "\n"


def splice(source: str, block: str) -> str:
    if START in source and END in source:
        start = source.index(START)
        end = source.index(END)
        if end < start:
            raise SystemExit("brand_mark markers are out of order")
        return source[:start] + block + source[end + len(END) :]
    anchor = "# Cyber Garnet"
    at = source.find(anchor)
    if at < 0:
        anchor = "# Cybernetic Red"
        at = source.find(anchor)
    if at < 0:
        raise SystemExit("ce_ui.py has no brand anchor")
    return source[:at] + block + "\n" + source[at:]


def build() -> tuple[str, tuple, tuple, str]:
    symbol_text = SVG.read_text(encoding="utf-8")
    light = LOCKUP_LIGHT.read_text(encoding="utf-8")
    dark = LOCKUP_DARK.read_text(encoding="utf-8")
    for path in re.findall(r'\sd="([^"]+)"', symbol_text):
        if path not in light or path not in dark:
            raise SystemExit("lockup is missing a symbol path")
    if _wordmark_paths(light) != _wordmark_paths(dark):
        raise SystemExit("lockup wordmark paths differ")
    layers = load_layers(symbol_text)
    assert_samples(layers)
    wide = raster(layers, *WIDE)
    stack = raster(layers, *STACK)
    left, top, right, bottom = ink_box(layers)
    ink = (right - left) / (bottom - top)
    for rows, cols in (WIDE, STACK):
        ratio = cols / (rows * 2)
        if abs(ratio - ink) / ink > 0.10:
            raise SystemExit(
                f"mark {rows}x{cols} aspect {ratio:.3f} is more than 10% from the symbol {ink:.3f}"
            )
    wordmark, wordmark_row = scan_wordmark(layers, light)
    return render_text(wide, stack, wordmark, wordmark_row), wide, stack, render_hidpi_module(layers)


def write_proof(directory: Path, table: tuple, name: str) -> None:
    rows = len(table)
    cols = len(table[0][0])
    scale = 12
    cell_w = scale
    cell_h = scale * 2
    width = cols * cell_w
    height = rows * cell_h
    themes = {
        "dark": ((15, 23, 42), (255, 255, 255), (196, 22, 42)),
        "light": ((255, 255, 255), (0, 51, 92), (196, 22, 42)),
    }
    directory.mkdir(parents=True, exist_ok=True)
    for theme, (background, armour, core) in themes.items():
        buffer = bytearray(bytes(background) * (width * height))
        for row, (glyphs, mask) in enumerate(table):
            for col, glyph in enumerate(glyphs):
                bits = next(key for key, value in HALF_BLOCKS.items() if value == glyph)
                color = core if mask[col] == "c" else armour
                for bit, dy in ((0x1, 0), (0x2, 1)):
                    if not bits & bit:
                        continue
                    x0 = col * cell_w
                    y0 = row * cell_h + dy * (cell_h // 2)
                    for y in range(y0, y0 + cell_h // 2):
                        start = (y * width + x0) * 3
                        buffer[start : start + cell_w * 3] = bytes(color) * cell_w
        path = directory / f"{name}-{theme}.png"
        path.write_bytes(_png(width, height, bytes(buffer)))
        print(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--proof", type=Path)
    args = parser.parse_args(argv)
    block, wide, stack, hidpi_src = build()
    if args.proof:
        write_proof(args.proof, wide, "brand-wide")
        write_proof(args.proof, stack, "brand-stack")
    original = TARGET.read_text(encoding="utf-8")
    updated = splice(original, block)
    hidpi_orig = HIDPI_TARGET.read_text(encoding="utf-8") if HIDPI_TARGET.is_file() else ""
    if args.check:
        if updated != original or hidpi_orig != hidpi_src:
            print("brand mark drift: run python3 scripts/ci/render_brand_mark.py --write", file=sys.stderr)
            return 1
        return 0
    changed = False
    if updated != original:
        TARGET.write_text(updated, encoding="utf-8")
        changed = True
    if hidpi_orig != hidpi_src:
        HIDPI_TARGET.write_text(hidpi_src, encoding="utf-8")
        changed = True
    print("updated" if changed else "unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
