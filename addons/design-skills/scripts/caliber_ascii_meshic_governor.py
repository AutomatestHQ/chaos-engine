# SPDX-License-Identifier: MIT
"""Clean-room Meshic 9-effect SVG/PNG/ANSI compiler (+0 B L1)."""
from __future__ import annotations
import math, re, struct, unicodedata, zlib
from dataclasses import dataclass
from typing import Literal

EffectName = Literal["ascii_grid", "halftone_dots", "lego_mosaic", "scanlines", "ordered_dither", "masked_grid_shimmer", "node_graph", "starburst", "flannel"]
ALL_EFFECTS: tuple[EffectName, ...] = ("ascii_grid", "halftone_dots", "lego_mosaic", "scanlines", "ordered_dither", "masked_grid_shimmer", "node_graph", "starburst", "flannel")
BAYER_4X4 = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
BLOCKED_LICENSES_OR_SOURCES = ("chafa", "lgpl", "gpl", "agpl", "meshic", "pyfiglet", "ccbysa", "sharealike")
BLOCKED_EXTS = (".flf", ".tlf")
_HEX_RE = re.compile(r"^#?([0-9A-Fa-f]{6})\Z")
_CONFUSABLES = str.maketrans({"\u0430": "a", "\u0441": "c", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0445": "x", "\u0443": "y", "\u0456": "i", "\u03b1": "a", "\u03bf": "o", "\u03c1": "p", "\u03c7": "x", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k", "\u03bc": "m", "\u03bd": "n", "\u03c4": "t", "\u03c5": "u", "\u3002": "."})
_SEP_RE = re.compile(r"[^a-z0-9]+")

@dataclass(frozen=True)
class ToneControls:
 brightness: float = 0.0
 contrast: float = 1.0
 threshold: float = 0.5
 gamma: float = 1.0
 invert: bool = False

def _sint(v: object, name: str, lo: int, hi: int) -> int:
 if type(v) is not int or not (lo <= v <= hi): raise ValueError(f"{name} out of bounds [{lo},{hi}]: {v!r}")
 return v

def _snum(v: object, name: str, lo: float | None = None, hi: float | None = None) -> float:
 if isinstance(v, bool) or not isinstance(v, (int, float)): raise ValueError(f"{name} must be finite number")
 try: x = float(v)
 except OverflowError as exc: raise ValueError(f"{name} overflow") from exc
 if not math.isfinite(x): raise ValueError(f"{name} must be finite")
 if (lo is not None and x < lo) or (hi is not None and x > hi): raise ValueError(f"{name} out of range [{lo},{hi}]: {x}")
 return x

def _norm_hex(h: str) -> str:
 if not isinstance(h, str) or not (m := _HEX_RE.fullmatch(h)): raise ValueError(f"Expected 6-digit hex color, got {h!r}")
 return f"#{m.group(1).upper()}"

def _hex_to_rgb(h: str) -> tuple[int, int, int]:
 s = _norm_hex(h)[1:]
 return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))

def _check_tone(tone: ToneControls) -> tuple[float, float, float, float, bool]:
 if not isinstance(tone, ToneControls): raise ValueError("expected ToneControls")
 b = _snum(tone.brightness, "brightness", -1.0, 1.0)
 c = _snum(tone.contrast, "contrast", 0.0, 10.0)
 th = _snum(tone.threshold, "threshold", 0.0, 1.0)
 g = _snum(tone.gamma, "gamma", 0.1, 10.0)
 if not isinstance(tone.invert, bool): raise ValueError("invert must be bool")
 return (b, c, th, g, tone.invert)

def apply_tone(value: float, tone: ToneControls) -> float:
 """Apply brightness, contrast, gamma (0.1..10.0), and invert to [0, 1] luminance."""
 v = max(0.0, min(1.0, _snum(value, "value")))
 b, c, _, g, inv = _check_tone(tone)
 v = max(0.0, min(1.0, (v - 0.5) * c + 0.5 + b))
 if v > 0.0: v = pow(v, 1.0 / g)
 return max(0.0, min(1.0, (1.0 - v) if inv else v))

def relative_luminance(hex_color: str) -> float:
 """WCAG 2.2 relative luminance for #RRGGBB."""
 r, g, b = (c / 255.0 for c in _hex_to_rgb(hex_color))
 lin = lambda c: c / 12.92 if c <= 0.03928 else pow((c + 0.055) / 1.055, 2.4)
 return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)

def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
 """Compute WCAG 2.2 contrast ratio (1.0 .. 21.0)."""
 l1, l2 = relative_luminance(fg_hex), relative_luminance(bg_hex)
 return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

def audit_license_firewall(tokens: list[str] | tuple[str, ...] | set[str] | frozenset[str]) -> tuple[bool, list[str]]:
 """Fail-closed license firewall blocking chafa/GPL/LGPL/meshic/pyfiglet/CC-BY-SA/.flf/.tlf."""
 if not isinstance(tokens, (list, tuple, set, frozenset)): return (False, ["invalid_input"])
 bad: list[str] = []
 for item in tokens:
  if not isinstance(item, str): bad.append(repr(item)); continue
  low = "".join(ch for ch in unicodedata.normalize("NFKD", item) if unicodedata.category(ch) not in ("Cc", "Cf", "Zl", "Zp", "Mn")).lower().translate(_CONFUSABLES)
  sq = _SEP_RE.sub("", low)
  compact_ext = re.sub(r"\s+", "", low)
  if any(b in sq for b in BLOCKED_LICENSES_OR_SOURCES) or any(ext in compact_ext for ext in BLOCKED_EXTS): bad.append(item)
 return (not bad, bad)

def _sample(effect: EffectName, x: int, y: int, cols: int, rows: int, tone: ToneControls) -> float:
 cx = 0.0 if cols == 1 else x / (cols - 1) - 0.5
 cy = 0.0 if rows == 1 else y / (rows - 1) - 0.5
 t = apply_tone(1.0 - min(1.0, math.hypot(cx, cy) * 1.65), tone)
 if effect == "ordered_dither": return 1.0 if t > (BAYER_4X4[y % 4][x % 4] + 0.5) / 16.0 else 0.0
 if effect == "scanlines": return t if y % 2 == 0 else t * 0.22
 if effect == "starburst": return max(0.0, min(1.0, t * 0.6 + (0.5 + 0.5 * math.cos(math.atan2(cy, cx) * 12.0)) * 0.4))
 if effect == "flannel": return max(0.0, min(1.0, t * 0.5 + ((0.85 if x % 4 < 2 else 0.35) * (0.85 if y % 4 < 2 else 0.35)) * 0.5))
 if effect == "masked_grid_shimmer": return max(0.0, min(1.0, t * 0.7 + (0.5 + 0.5 * math.sin((x + y) * 0.7)) * 0.3))
 if effect == "node_graph": return max(0.0, min(1.0, t * 0.65 + (1.0 if (x % 4 == 0 or y % 4 == 0) else 0.2) * 0.35))
 return t

def compile_svg_compound(effect: EffectName, cols: int = 32, rows: int = 18, cell_size: int = 10, fg_hex: str = "#FF5722", bg_hex: str | None = "#121212", tone: ToneControls = ToneControls()) -> tuple[str, dict[str, int | float]]:
 """Compile compound <path d='...'> SVG (>94% DOM reduction, strict hex/bounds)."""
 if effect not in ALL_EFFECTS: raise ValueError(f"Unsupported effect: {effect!r}")
 cols, rows, cs = _sint(cols, "cols", 1, 512), _sint(rows, "rows", 1, 512), _sint(cell_size, "cell_size", 1, 256)
 fg, bg, th = _norm_hex(fg_hex), (None if bg_hex is None else _norm_hex(bg_hex)), _check_tone(tone)[2]
 w, h = cols * cs, rows * cs
 d_list: list[str] = []
 for y in range(rows):
  for x in range(cols):
   val = _sample(effect, x, y, cols, rows, tone)
   if val < th: continue
   px, py = x * cs, y * cs
   if effect == "halftone_dots":
    r = max(0.1, min(cs * 0.5, round(val * cs * 0.45, 2)))
    cx, cy = round(px + cs * 0.5, 2), round(py + cs * 0.5, 2)
    d_list.append(f"M{round(cx - r, 2)},{cy}a{r},{r} 0 1,0 {round(2 * r, 2)},0a{r},{r} 0 1,0 {round(-2 * r, 2)},0")
   elif effect == "scanlines":
    d_list.append(f"M{px},{py}h{cs}v{max(1, int(round(cs * 0.55)))}h-{cs}z")
   else:
    s = max(1, cs - (1 if effect == "lego_mosaic" else 0))
    d_list.append(f"M{px},{py}h{s}v{s}h-{s}z")
 parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">']
 if bg is not None: parts.append(f'<rect width="{w}" height="{h}" fill="{bg}"/>')
 if d_list: parts.append(f'<path fill="{fg}" d="{"".join(d_list)}"/>')
 parts.append("</svg>")
 active = len(d_list)
 naive = active + (1 if bg is not None else 0)
 comp = (1 if d_list else 0) + (1 if bg is not None else 0)
 return ("\n".join(parts), {"naive_nodes": naive, "compound_nodes": comp, "reduction_pct": round((1.0 - comp / naive) * 100.0, 2) if naive else 0.0, "active_cells": active})

def _chunk(ct: bytes, data: bytes) -> bytes:
 return struct.pack(">I", len(data)) + ct + data + struct.pack(">I", zlib.crc32(ct + data) & 0xFFFFFFFF)

def render_rgba_png(effect: EffectName, width: int = 64, height: int = 64, fg_hex: str = "#FF5722", transparent_bg: bool = True, tone: ToneControls = ToneControls()) -> bytes:
 """Pure-stdlib 32-bit RGBA PNG (color_type=6)."""
 if effect not in ALL_EFFECTS: raise ValueError(f"Unsupported effect: {effect!r}")
 if not isinstance(transparent_bg, bool): raise ValueError("transparent_bg must be bool")
 w, h = _sint(width, "width", 1, 512), _sint(height, "height", 1, 512)
 fr, fg, fb = _hex_to_rgb(fg_hex)
 th = _check_tone(tone)[2]
 raw = bytearray()
 for y in range(h):
  raw.append(0)
  for x in range(w):
   val = _sample(effect, x, y, w, h, tone)
   raw.extend((fr, fg, fb, max(1, min(255, int(round(val * 255))))) if val >= th else ((0, 0, 0, 0) if transparent_bg else (18, 18, 18, 255)))
 return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + _chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + _chunk(b"IEND", b"")

def render_ansi_preview(effect: EffectName, cols: int = 24, rows: int = 12, tone: ToneControls = ToneControls()) -> str:
 """Compact ASCII preview for terminal inspection."""
 if effect not in ALL_EFFECTS: raise ValueError(f"Unsupported effect: {effect!r}")
 cols, rows = _sint(cols, "cols", 1, 256), _sint(rows, "rows", 1, 128)
 _check_tone(tone)
 ramp = " .:-=+*#%@"
 return "\n".join("".join(ramp[min(9, int(round(_sample(effect, x, y, cols, rows, tone) * 9)))] for x in range(cols)) for y in range(rows))
