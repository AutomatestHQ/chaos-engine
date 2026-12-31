#!/usr/bin/env python3
"""Caliber Design System v2.1 objective QC validator (+0 B L1, stdlib-only)."""
from __future__ import annotations
import argparse, colorsys, io, json, math, os, re, stat, sys, tokenize, unicodedata
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

PASS, FAIL, USAGE = 0, 1, 2
_SKIP = frozenset({".git", "node_modules", "__pycache__", ".chaos-engine-state", ".venv", "venv"})
_SCAN = frozenset({".html", ".htm", ".css", ".scss", ".svg", ".xml", ".kt", ".java", ".py", ".swift", ".js", ".jsx", ".ts", ".tsx", ".mdx", ".json"})
_CSS_EXT, _HTML_EXT, _APP_EXT = frozenset({".css", ".scss"}), frozenset({".html", ".htm", ".jsx", ".tsx", ".mdx"}), frozenset({".kt", ".java", ".py", ".swift"})

_L33_CODES = ("06080D", "10141C", "161C28", "F2F7FF", "FF3B4D", "2F7DFF", "61D4FF", "1B5FD6", "0A6FBF", "0060A8", "006EC0", "0162AB", "00E5FF", "474747", "484848", "083344", "06B6D4", "0B1220", "07111F", "102A31", "00263F", "AF0505", "FFB547", "FFC46B", "7FD8C4", "4CC2FF", "8CC8FF", "7CC4FA", "F5FDFF", "DFF5F4", "0EA5E9", "14B8A6", "E11D48")
LEGACY_33_HEXES: tuple[str, ...] = tuple("#" + c for c in _L33_CODES)
LEGACY_33_SET = frozenset(LEGACY_33_HEXES)
_L33_RGB = tuple((h, (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))) for h in LEGACY_33_HEXES)
SCOPED_DARK_APP_CTA_HEX = "#" + "E11D48"

_OB, _WH, _NV, _SP, _GR, _TI = "#0F172A", "#FFFFFF", "#00335C", "#005596", "#C4162A", "#526378"
STRICT_6_TOKENS = {"stealth_obsidian": _OB, "calm_canvas": _WH, "deep_navy": _NV, "krypton_sapphire": _SP, "cyber_garnet": _GR, "anodized_titanium": _TI}
WCAG_SC_1_4_11_BORDERS = {"dark": "#64748B", "light": _TI}
SC_1_4_11_MIN_RATIO = 3.0
REQUIRED_DISNEY_PRIMITIVES = ("ConfirmPulse", "SharedElementMorph", "OpticalIconSwap")
CANONICAL_FONTS = frozenset({"ibm plex sans", "ibm plex sans arabic", "ibm plex mono", "caliber display", "caliber text", "roboto slab", "cairo"})

_N = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
_SEP = r"(?:\s*,\s*|\s+)"
_HEXH = re.compile(r"(?<![0-9A-Za-z])#([0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})(?![0-9A-Za-z])")
_HEX0 = re.compile(r"(?<![0-9A-Za-z])0[xX]([0-9A-Fa-f][0-9A-Fa-f_]{5,11})[uU]?[lL]?(?![0-9A-Za-z])")
_RGB = re.compile(rf"rgba?\(\s*({_N}%?){_SEP}({_N}%?){_SEP}({_N}%?)[^)]*\)", re.I)
_HSL = re.compile(rf"hsla?\(\s*({_N})(deg|turn|grad|rad)?{_SEP}({_N})%{_SEP}({_N})%[^)]*\)", re.I)
_HU = {"deg": 1 / 360, "turn": 1.0, "grad": 1 / 400, "rad": 1 / (2 * math.pi)}

_NON_APP_LO = re.compile(r"(?:^|[/._-])(?:chaos[-_]?hub|logo|avatar|icon|emblem|brand|favicon|launcher|drawable)(?:$|[/._-])", re.I)
_NON_APP_CC = re.compile(r"(?:^|[/._-])(?:[Cc]haos[-_]?[Hh]ub|[Ll]ogo|[Aa]vatar|[Ii]con|[Ee]mblem|[Bb]rand|[Ff]avicon|[Ll]auncher|[Dd]rawable)(?:[A-Z0-9]|$|[/._-])|(?:^|[/._-])[a-z0-9]+(?:Logo|Avatar|Icon|Mark|Emblem|Brand|Hub)(?:[A-Z0-9]|$|[/._-])")
_DCTA = re.compile(r"0F172A|162033|1E293B|\bdark\b|\bcta\b|jump[-_]?pill|obsidian", re.I)
_LIGHT_CTX = re.compile(r"\blight(?:Theme|Colors|Canvas|Surface|Bg|Cta|_surface|_theme|_bg)?\b|\bisLight\b|logo|avatar|icon|chaos[-_]?hub", re.I)
_CH_R, _SH_R, _AU_R = re.compile(r"\bchaos(?:[-_\s]?(?:engine|control|terminal|vr|cut|hub))?\b", re.I), re.compile(r"\bshaft(?:[-_\s]?engine)?\b", re.I), re.compile(r"\bautomatest\b", re.I)
_DM, _LM = re.compile(r"@media(?=\s|\()[^{]*prefers-color-scheme\s*:\s*dark", re.I), re.compile(r"@media(?=\s|\()[^{]*prefers-color-scheme\s*:\s*light", re.I)
_DS, _LS = re.compile(r"\[data-(?:theme|color-mode)\s*=\s*['\"]?dark['\"]?\]|\.dark(?![\w-])", re.I), re.compile(r"\[data-(?:theme|color-mode)\s*=\s*['\"]?light['\"]?\]|\.light(?![\w-])", re.I)
_ZT = re.compile(r"^(?:0+(?:\.0+)?|\.0+)(?:m?s)?$|^0\.01ms$", re.I)
_TM = re.compile(rf"^({_N})(m?s)$", re.I)
_EZ = re.compile(r"^(?:ease(?:-in|-out|-in-out)?|linear|step-start|step-end|steps\(|cubic-bezier\()", re.I)
_ZL = re.compile(r"^[-+]?(?:0+(?:\.0*)?|\.0+)(?:e[-+]?\d+)?(?:%|px|rem|em|pt|dvh|svh|vh|vw)?$", re.I)
_LAY = re.compile(r"^(?:all|top|left|right|bottom|(?:min-|max-)?(?:width|height|inline-size|block-size)|inset(?:-[a-z-]+)?|margin(?:-[a-z-]+)?|padding(?:-[a-z-]+)?|gap|row-gap|column-gap|grid-template(?:-[a-z-]+)?|flex(?:-[a-z-]+)?|font-size|border(?:-(?:top|right|bottom|left|inline(?:-[a-z]+)?|block(?:-[a-z]+)?))?-width|border)$", re.I)
_PHY = re.compile(r"\b(?:margin|padding|border)-(?:left|right)(?:-[a-z]+)?\s*:|\bborder-(?:top|bottom)-(?:left|right)-radius\s*:|(?<![a-z-])(?:left|right)\s*:|\b(?:text-align|float|clear)\s*:\s*(?:left|right)\b", re.I)
_SC_FN = re.compile(r"\b(scale(?:3d|x|y|z)?|matrix)\(([^)]*)\)", re.I)
_EIN = re.compile(r"(?:transition|animation)(?:-timing-function)?\s*:[^;}]*\bease-in\b(?!-out)", re.I)
_VH = re.compile(r"\b100(?:\.0+)?vh\b", re.I)
_TR = re.compile(r"\btransparent\b|#[0-9a-f]{3}0\b|#[0-9a-f]{6}00\b|(?:rgba?|hsla?)\([^,/)()]+(?:,\s*[^,/)()]+){2}\s*,\s*(?:0+(?:\.0*)?|\.0+)%?\s*\)|(?:rgba?|hsla?)\([^/()]*/\s*(?:0+(?:\.0*)?|\.0+)%?\s*\)", re.I)
_COL_STRIP = re.compile(r"(?:rgba?|hsla?)\([^)]*\)|#[0-9a-f]{3,8}\b", re.I)
_NZ = re.compile(r"[-+]?(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*|\.\d*[1-9]\d*)(?:px|rem|em|pt|%)", re.I)
_CA = re.compile(r"\b(?:animateFloatAsState|animateDpAsState|animateColorAsState|AnimatedVisibility|updateTransition|SpringForce|withAnimation)\b|\.animation\s*\(")
_CR = re.compile(r"reducedMotion|prefersReducedMotion|ANIMATOR_DURATION_SCALE|accessibilityReduceMotion|reduced_motion_ms", re.I)
_CB = (
 (re.compile(r"(?:dark[_-]?(?:focus|control|interactive)?[_-]?border|(?:focus|control|interactive)[_-]?border[_-]?dark|border[_-]?(?:interactive|focus|control)[_-]?dark)(?:\s*:\s*[\w.<>?]+)?\s*[:=]\s*([^\n;]+)", re.I), _OB),
 (re.compile(r"(?:light[_-]?(?:focus|control|interactive)?[_-]?border|(?:focus|control|interactive)[_-]?border[_-]?light|border[_-]?(?:interactive|focus|control)[_-]?light)(?:\s*:\s*[\w.<>?]+)?\s*[:=]\s*([^\n;]+)", re.I), _WH),
)
_BAD_SVG = frozenset({"script", "foreignobject", "image", "iframe"})
_URI_ATTRS = frozenset({"href", "xlink:href", "src", "action", "formaction", "poster"})
_DOCTYPE_PI = re.compile(r"<!(?:DOCTYPE|ENTITY)\b|<\?(?!xml(?:\s|\?>))", re.I)
_BAD_SCHEME = re.compile(r"(?:javascript|vbscript):|data:(?:text/html|image/svg\+xml)|https?://", re.I)
_URL_PROTO_REL = re.compile(r"url\(\s*['\"]?//", re.I)
_POS_DIM = re.compile(r"^\s*\{?\s*([1-9]\d*(?:\.\d+)?|0?\.[1-9]\d*)(?:px)?\s*\}?\s*$", re.I)

def _sint(v: Any) -> bool: return isinstance(v, int) and not isinstance(v, bool)
def _ln(t: str, off: int) -> int: return t.count("\n", 0, off) + 1
def _pdim(s: str | None) -> bool: return bool(s and _POS_DIM.match(s))
def _blank(t: str) -> str: return "\n".join("" if "design-qc: allow" in l else l for l in t.splitlines())
def _norm_txt(s: str) -> str: return "".join(c for c in unicodedata.normalize("NFKC", s) if unicodedata.category(c) != "Cf")

def _lum(hx: str) -> float:
 h = hx.strip().lstrip("#")
 h = "".join(c * 2 for c in h) if len(h) == 3 else h[:6]
 ch = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
 r, g, b = (ch(int(h[i:i + 2], 16) / 255.0) for i in (0, 2, 4))
 return 0.2126 * r + 0.7152 * g + 0.0722 * b

def contrast_ratio(a: str, b: str) -> float:
 la, lb = sorted((_lum(a), _lum(b)), reverse=True)
 return (la + 0.05) / (lb + 0.05)

def _chan(tok: str) -> int:
 v = float(tok[:-1]) * 2.55 if tok.endswith("%") else float(tok)
 if not math.isfinite(v): raise ValueError("non-finite")
 return max(0, min(255, int(round(v))))

def extract_colors_in_text(text: str, *, include_argb_hash: bool = False) -> list[str]:
 norm = _norm_txt(text)
 out: list[str] = []
 for m in _HEXH.finditer(norm):
  h = m.group(1).upper()
  if len(h) == 3: out.append("#" + "".join(c * 2 for c in h))
  elif len(h) == 6: out.append("#" + h)
  else:
   out.append("#" + h[:6])
   if include_argb_hash: out.append("#" + h[2:])
 for m in _HEX0.finditer(norm):
  h = m.group(1).replace("_", "").upper()
  if len(h) in (6, 8): out.append("#" + (h[2:] if len(h) == 8 else h))
 for m in _RGB.finditer(norm):
  try: r, g, b = (_chan(m.group(i)) for i in (1, 2, 3))
  except (ValueError, OverflowError): continue
  out.append(f"#{r:02X}{g:02X}{b:02X}")
 for m in _HSL.finditer(norm):
  try:
   hv, sv, lv = float(m.group(1)), float(m.group(3)) / 100.0, float(m.group(4)) / 100.0
   if not (math.isfinite(hv) and math.isfinite(sv) and math.isfinite(lv)): continue
   r, g, b = (max(0, min(255, int(round(c * 255.0)))) for c in colorsys.hls_to_rgb((hv * _HU[(m.group(2) or "deg").lower()]) % 1.0, max(0.0, min(1.0, lv)), max(0.0, min(1.0, sv))))
  except (ValueError, OverflowError): continue
  hx = f"#{r:02X}{g:02X}{b:02X}"
  if hx not in LEGACY_33_SET:
   for bh, (br, bg, bb) in _L33_RGB:
    if abs(r - br) <= 1 and abs(g - bg) <= 1 and abs(b - bb) <= 1: hx = bh; break
  out.append(hx)
 return out

def _strip_comments(text: str, *, slash_line: bool = False) -> str:
 out, q, i, n = [], "", 0, len(text)
 while i < n:
  c = text[i]
  if q:
   out.append(c)
   if c == "\\" and i + 1 < n: i += 1; out.append(text[i])
   elif c == q or c == "\n": q = ""
  elif c in "\"'": q = c; out.append(c)
  elif c == "/" and i + 1 < n and text[i + 1] == "*":
   e = text.find("*/", i + 2)
   out.append("\n" * (text[i:] if e == -1 else text[i:e + 2]).count("\n") + " ")
   if e == -1: break
   i = e + 1
  elif slash_line and c == "/" and i + 1 < n and text[i + 1] == "/":
   e = text.find("\n", i + 2)
   if e == -1: break
   i = e - 1
  else: out.append(c)
  i += 1
 return "".join(out)

def _strip_py_comments(src: str) -> str:
 lines = src.splitlines(keepends=True)
 try:
  toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
 except (tokenize.TokenError, IndentationError):
  return re.sub(r"(?m)#[^\n]*$", "", src)
 for tok in toks:
  if tok.type == tokenize.COMMENT:
   r, c0 = tok.start
   _, c1 = tok.end
   if 1 <= r <= len(lines):
    ln = lines[r - 1]
    lines[r - 1] = ln[:c0] + " " * (c1 - c0) + ln[c1:]
 return "".join(lines)

def _split_top(text: str, sep: str) -> list[str]:
 out, buf, q, d, i, n = [], [], "", 0, 0, len(text)
 while i < n:
  c = text[i]
  if q:
   buf.append(c)
   if c == "\\" and i + 1 < n: i += 1; buf.append(text[i])
   elif c == q or c == "\n": q = ""
  elif c in "\"'": q = c; buf.append(c)
  elif c == "(": d += 1; buf.append(c)
  elif c == ")": d = max(0, d - 1); buf.append(c)
  elif c == sep and d == 0: out.append("".join(buf)); buf.clear()
  else: buf.append(c)
  i += 1
 if buf: out.append("".join(buf))
 return out

def _css_blocks(css: str) -> list[tuple[list[str], str, str, int]]:
 out, st, buf, q, d, i, n, hs = [], [], [], "", 0, 0, len(css), 0
 while i < n:
  c = css[i]
  if q:
   buf.append(c)
   if c == "\\" and i + 1 < n: i += 1; buf.append(css[i])
   elif c == q or c == "\n": q = ""
  elif c in "\"'":
   if not buf: hs = i
   q = c; buf.append(c)
  elif c == "(": d += 1; buf.append(c)
  elif c == ")": d = max(0, d - 1); buf.append(c)
  elif c == "{" and d == 0:
   hdr = "".join(buf).strip(); buf.clear()
   if st:
    ps = _split_top(hdr, ";")
    if len(ps) > 1: st[-1][1].extend(p for p in ps[:-1] if p.strip()); hdr = ps[-1].strip()
   st.append((hdr, [], hs)); hs = i + 1
  elif c == "}" and d == 0:
   tl = "".join(buf).strip(); buf.clear()
   if st:
    hdr, ch, so = st.pop()
    if tl: ch.append(tl)
    out.append(([h for h, _, _ in st], hdr, ";".join(ch), so))
   hs = i + 1
  else:
   if not buf and not c.isspace(): hs = i
   buf.append(c)
  i += 1
 tl = "".join(buf).strip()
 while st:
  hdr, ch, so = st.pop()
  if tl: ch.append(tl); tl = ""
  out.append(([h for h, _, _ in st], hdr, ";".join(ch), so))
 return out

def _decls(body: str) -> list[tuple[str, str]]:
 return [(k.strip().lower(), re.sub(r"!important\b", "", v, flags=re.I).strip()) for p in _split_top(body, ";") if ":" in p for k, v in (p.split(":", 1),) if k.strip()]

def _media_ok(hdr: str, feat: str, val: str) -> bool:
 m = re.match(r"^@media(?=\s|\()(.*)$", hdr.strip().lower(), re.S)
 if not m: return False
 q = m.group(1).strip()
 bs = [b.strip() for b in q.split(",")]
 return bool(q) and not re.search(r"\b(?:not|or|print)\b", q) and all(re.search(rf"\(\s*{feat}\s*:\s*{val}\s*\)", b) and not re.search(r"\(\s*(?:min|max)-width\b", b) for b in bs)

def _rsel(ps: list[str], sel: str) -> str:
 s = sel.strip()
 anc = next((p.strip() for p in reversed(ps) if not p.lstrip().startswith("@")), "") if "&" in s else ""
 return s.replace("&", anc) if anc else s

def _outline_state(ds: list[tuple[str, str]]) -> tuple[bool, bool]:
 ov = os_ = ow = oc = bx = None
 for k, v in ds:
  l = v.lower()
  if k == "outline": ov, os_, ow, oc = l, None, None, None
  elif k == "outline-style": os_ = l
  elif k == "outline-width": ow = l
  elif k == "outline-color": oc = l
  elif k == "box-shadow": bx = l
 bad_sub = os_ in ("none", "hidden") or bool(ow and _ZL.match(ow.split()[0])) or bool(oc and _TR.search(oc))
 ov_nc = _COL_STRIP.sub(" ", ov) if ov is not None else ""
 off = bad_sub or (ov is not None and (any(t in ("none", "hidden") or _ZL.match(t) for t in ov_nc.split()) or bool(_TR.search(ov))))
 vis_o = (ov is not None and not off) or (not bad_sub and os_ not in (None, "none", "hidden") and ow is not None)
 vis_b = bx is not None and bx != "none" and any(ly.strip() and ly.strip() != "none" and not _TR.search(ly) and bool(_NZ.search(_COL_STRIP.sub(" ", ly))) for ly in _split_top(bx, ","))
 return off, vis_o or vis_b

def _brand(rel: str, text: str, req: str) -> str:
 if req != "auto": return req
 for scope in (rel, text):
  hc, hs = bool(_CH_R.search(scope)), bool(_SH_R.search(scope))
  if hs and not hc: return "shaft"
  if hc and not hs: return "chaos"
  if _AU_R.search(scope) and not hc and not hs: return "automatest"
 return "neutral"

def _allow_e11_file(path: Path, rel: str, raw: str, brand: str) -> bool:
 return path.suffix.lower() in _APP_EXT and brand == "chaos" and not (_NON_APP_LO.search(rel) or _NON_APP_CC.search(rel)) and bool(_DCTA.search(raw))

def _rvar(val: str, vm: dict[str, str]) -> str | None:
 direct = extract_colors_in_text(val)
 if direct: return direct[0]
 m = re.search(r"var\(\s*(--[\w-]+)(?:\s*,\s*([^)]+))?\)", val)
 if not m: return None
 if m.group(1) in vm: return vm[m.group(1)]
 fb = extract_colors_in_text(m.group(2) or "")
 return fb[0] if fb else None

def _has_scale_zero(k: str, v: str) -> bool:
 if k == "scale" and any(_ZL.match(t) for t in v.split()): return True
 for m in _SC_FN.finditer(v):
  fn, ag = m.group(1).lower(), [a.strip() for a in m.group(2).split(",") if a.strip()]
  if (fn.startswith("scale") and any(_ZL.match(a) for a in ag)) or (fn == "matrix" and len(ag) == 6 and all(_ZL.match(ag[i]) for i in range(4))): return True
 return False

def _font_tokens_ok(val: str, all_vars: dict[str, str], seen: frozenset[str] = frozenset()) -> bool:
 vl = val.strip().lower()
 if vl in ("inherit", "initial", "unset"): return True
 m = re.search(r"var\(\s*(--[\w-]+)(?:\s*,\s*([^)]+))?\)", val)
 if m:
  vname, fb = m.group(1), m.group(2)
  if vname in all_vars and vname not in seen: return _font_tokens_ok(all_vars[vname], all_vars, seen | {vname})
  return _font_tokens_ok(fb, all_vars, seen) if fb else False
 toks = [t.strip().strip("\"'").lower() for t in _split_top(vl, ",") if t.strip()]
 return any(t in CANONICAL_FONTS for t in toks)

def _audit_colors(rel: str, raw: str, sfx: str, eb: str, ok_e11_file: bool, emit) -> None:
 scan = _strip_comments(raw) if sfx in _CSS_EXT else raw
 lines = scan.splitlines()
 argb = sfx == ".xml"
 for ln, line in enumerate(lines, 1):
  if "design-qc: allow" in line: continue
  for col in dict.fromkeys(extract_colors_in_text(line, include_argb_hash=argb)):
   if col in LEGACY_33_SET:
    if col == SCOPED_DARK_APP_CTA_HEX and ok_e11_file:
     win = "\n".join(lines[max(0, ln - 4):min(len(lines), ln + 3)])
     if not _LIGHT_CTX.search(win) and _DCTA.search(win): continue
    emit(rel, ln, f"banned-legacy-hex:{col}", f"Forbidden {col}")
   if eb == "chaos" and col == _SP: emit(rel, ln, "partition-chaos-sapphire", "#005596 in Chaos")
   elif eb == "shaft" and col == _GR: emit(rel, ln, "partition-shaft-garnet", "#C4162A in SHAFT")
   elif eb == "shaft" and col == _TI: emit(rel, ln, "partition-shaft-titanium", "#526378 in SHAFT")
   elif eb == "automatest" and col == _TI: emit(rel, ln, "partition-automatest-titanium", "#526378 in Automatest")

def _check_sc1411(rel: str, ln: int, k: str, v: str, bg: str, vm: dict[str, str], emit) -> None:
 if k == "box-shadow":
  cols = [c for ly in _split_top(v, ",") if (c := _rvar(ly, vm))]
  if cols and max(contrast_ratio(c, bg) for c in cols) < SC_1_4_11_MIN_RATIO:
   emit(rel, ln, "wcag-sc-1-4-11-focus-contrast", f"box-shadow on {bg} < 3.0:1")
 else:
  col = _rvar(v, vm)
  if col and contrast_ratio(col, bg) < SC_1_4_11_MIN_RATIO:
   emit(rel, ln, "wcag-sc-1-4-11-focus-contrast", f"{col} on {bg} < 3.0:1")

def _audit_css(rel: str, raw: str, loff: int, emit) -> None:
 clean = _strip_comments(_blank(raw))
 blocks = _css_blocks(clean)
 lv: dict[str, str] = {}; dv: dict[str, str] = {}; lv_exp: set[str] = set(); dv_exp: set[str] = set(); all_v: dict[str, str] = {}
 hd_def = hl_def = any_dark = any_light = False
 for ps, sel, body, _ in blocks:
  if not body or sel.lstrip().startswith("@"): continue
  ind = any(_DM.search(p) or _DS.search(p) for p in (*ps, sel))
  inl = any(_LM.search(p) or _LS.search(p) for p in (*ps, sel))
  any_dark |= ind; any_light |= inl
  for k, v in _decls(body):
   if k.startswith("--"):
    all_v[k] = v
    cs = extract_colors_in_text(v)
    if cs:
     if ind: dv[k] = cs[0]; dv_exp.add(k)
     elif inl: lv[k] = cs[0]; lv_exp.add(k)
     else:
      lv.setdefault(k, cs[0]); dv.setdefault(k, cs[0])
   if k in ("background", "background-color", "--bg", "--canvas", "--surface-canvas"):
    cs = extract_colors_in_text(v)
    any_dark |= _OB in cs; any_light |= _WH in cs
    if not ind and not inl: hd_def |= _OB in cs; hl_def |= _WH in cs
 hm = False; rok: bool | None = None; need: dict[str, int] = {}; vis_ds: dict[str, list[tuple[str, str]]] = {}
 for ps, sel, body, off in blocks:
  if not body or sel.lstrip().startswith("@"): continue
  ln, ds, rs = loff + _ln(clean, off) - 1, _decls(body), _rsel(ps, sel)
  ind = any(_DM.search(p) or _DS.search(p) for p in (*ps, sel))
  inl = any(_LM.search(p) or _LS.search(p) for p in (*ps, sel))
  inr = any(_media_ok(p, "prefers-reduced-motion", "reduce") for p in ps)
  ink = any(re.match(r"^@(?:-webkit-)?keyframes\b", p.strip(), re.I) for p in ps)
  hm |= ink; ud = ind or (hd_def and not inl); vm = dv if ud else lv
  for rx, rid, msg in ((_VH, "viewport-use-100svh", "Use 100svh"), (_PHY, "rtl-logical-violation", "Use logical CSS"), (_EIN, "disney-no-ease-in", "No ease-in")):
   if rx.search(body): emit(rel, ln, rid, msg)
  for k, v in ds:
   vl = v.lower()
   if _has_scale_zero(k, v): emit(rel, ln, "disney-no-scale-zero", "No scale(0)")
   if ud and k in ("background", "background-color") and _rvar(v, vm) == _NV: emit(rel, ln, "obsidian-first-dark-slab", "Dark slab #00335C")
   if ink and _LAY.match(k): emit(rel, ln, "disney-no-layout-anim", f"Keyframe '{k}'")
   if k in ("transition", "transition-property"):
    if vl != "none" and not inr: hm = True
    for seg in _split_top(v, ","):
     tks = [t for t in _split_top(seg.strip(), " ") if t.strip()]
     if not tks: continue
     if any(_LAY.match(t) for t in tks): emit(rel, ln, "disney-no-layout-anim", f"Transition '{seg.strip()}'")
     elif k == "transition" and all(_TM.match(t) or _EZ.match(t) for t in tks): emit(rel, ln, "disney-no-layout-anim", f"Implicit-all transition '{seg.strip()}'")
   if k in ("animation", "animation-name") and vl != "none" and not inr: hm = True
   if inr:
    if k in ("transition-duration", "animation-duration"):
     its = [t.strip() for t in v.split(",") if t.strip()]
     rok = (True if rok is None else rok) if (its and all(_ZT.match(t) for t in its)) else False
    elif k in ("transition", "animation"):
     if any((tm := _TM.match(t)) and float(tm.group(1)) * (1.0 if tm.group(2).lower() == "ms" else 1000.0) > 1.0 for t in re.split(r"[\s,]+", v) if t): rok = False
     elif rok is None and ("none" in vl or any(_ZT.match(t) for t in v.split())): rok = True
   is_bvar = k in ("--border-interactive", "--focus-border", "--control-border", "--border-focus")
   is_foc = ":focus" in re.sub(r":not\([^)]*\)", "", rs.lower()) and k in ("outline", "outline-color", "border", "border-color", "box-shadow")
   if is_bvar or is_foc:
    if ind: _check_sc1411(rel, ln, k, v, _OB, dv, emit)
    elif inl: _check_sc1411(rel, ln, k, v, _WH, lv, emit)
    else:
     if hd_def or (any_dark and (not is_bvar or k not in dv_exp)): _check_sc1411(rel, ln, k, v, _OB, dv, emit)
     if hl_def or (any_light and (not is_bvar or k not in lv_exp)): _check_sc1411(rel, ln, k, v, _WH, lv, emit)
   if k in ("font-family", "--font-sans", "--font-mono", "--font-body", "--font-display") and not _font_tokens_ok(v, all_v):
    emit(rel, ln, "typography-missing-ibm-plex", f"Missing IBM Plex in '{v}'")
   elif k == "font" and re.search(r"\d+(?:px|rem|em|pt|%)", v, re.I):
    tail = re.split(r"\d+(?:\.\d+)?(?:px|rem|em|pt|%)(?:\s*/\s*[\d.a-z%]+)?\s+", v, maxsplit=1, flags=re.I)[-1]
    if tail and not _font_tokens_ok(tail, all_v): emit(rel, ln, "typography-missing-ibm-plex", f"Missing IBM Plex in font '{v}'")
  if not inr:
   off_o, _ = _outline_state(ds)
   for pt in _split_top(rs.lower(), ","):
    pt_no_not = re.sub(r":not\([^)]*\)", "", pt)
    b = re.sub(r"::?[a-z-]+(?:\([^)]*\))?", "", pt_no_not.strip()).strip()
    if ":focus-visible" in pt_no_not: vis_ds.setdefault(b, []).extend(ds)
    elif off_o: need.setdefault(b, ln)
 for b, vds in vis_ds.items():
  off_v, ok_v = _outline_state(vds)
  if off_v and not ok_v: need.setdefault(b, loff)
 for b, ln in need.items():
  if not _outline_state(vis_ds.get(b, []))[1]: emit(rel, ln, "wcag-focus-visible-missing", f"'{b}' missing :focus-visible")
 if hm and rok is not True: emit(rel, loff, "missing-prefers-reduced-motion", "Missing reduced-motion")

_SVG_W3C_NS = {"xmlns": "http://www.w3.org/2000/svg", "xmlns:xlink": "http://www.w3.org/1999/xlink"}
_SVG_W3C_NS_PREFIX = {"": "http://www.w3.org/2000/svg", "xlink": "http://www.w3.org/1999/xlink"}
def _svg_unsafe_val(s: str, *, is_uri: bool = False) -> bool:
 compact = re.sub(r"[\x00-\x20]+", "", s)
 if _BAD_SCHEME.search(compact) or "@import" in s.lower() or _URL_PROTO_REL.search(s): return True
 return bool(is_uri and compact.startswith("//"))

def _audit_svg_tree(rel: str, raw: str, ln: int, emit, *, name: str = "", standalone: bool = False) -> None:
 if _DOCTYPE_PI.search(raw): emit(rel, ln, "svg-unsafe-content", "DOCTYPE/ENTITY/PI forbidden in SVG"); return
 ns_decls: list[tuple[str, str]] = []
 tree = None
 try:
  for ev, item in ET.iterparse(io.StringIO(raw), events=("start", "start-ns")):  # nosec B314 - DOCTYPE/ENTITY/PI pre-rejected above
   if ev == "start-ns":
    ns_decls.append((str(item[0]), str(item[1])))
   elif tree is None:
    tree = item
 except ET.ParseError as exc: emit(rel, ln, "svg-invalid-xml", str(exc)); return
 if tree is None or tree.tag.rsplit("}", 1)[-1].lower() != "svg": emit(rel, ln, "svg-invalid-xml", "Root not <svg>"); return
 for pfx, uri in ns_decls:
  if pfx in _SVG_W3C_NS_PREFIX and uri == _SVG_W3C_NS_PREFIX[pfx]: continue
  emit(rel, ln, "svg-unsafe-content", f"Forbidden SVG namespace {pfx or 'xmlns'}={uri}")
 vb_raw = (tree.attrib.get("viewBox") or "").strip()
 vbw = vbh = None
 if not vb_raw:
  if standalone: emit(rel, ln, "zero-cls-svg-missing-viewbox", "Missing viewBox")
 else:
  try:
   nums = [float(x) for x in re.split(r"[\s,]+", vb_raw) if x]
   if len(nums) != 4 or not all(math.isfinite(x) for x in nums) or nums[2] <= 0 or nums[3] <= 0: raise ValueError("bad")
   vbw, vbh = nums[2], nums[3]
  except ValueError: emit(rel, ln, "svg-invalid-xml", f"Invalid viewBox '{vb_raw}'")
 fl = raw.splitlines()[0] if raw.splitlines() else ""
 if "design-qc: allow" not in fl and not (_pdim(tree.attrib.get("width")) and _pdim(tree.attrib.get("height"))): emit(rel, ln, "zero-cls-svg-missing-dims", "SVG missing dims")
 if standalone and re.search(r"lockup|symbol|logo|caliber", name, re.I) and tree.attrib.get("data-geometry") != "caliber-v1": emit(rel, ln, "svg-missing-caliber-geometry", 'Missing data-geometry="caliber-v1"')
 dark = "dark" in name.lower()
 for el in tree.iter():
  tag = el.tag.rsplit("}", 1)[-1].lower()
  if tag in _BAD_SVG: emit(rel, ln, "svg-unsafe-content", f"Forbidden <{tag}>")
  for ak, av in el.attrib.items():
   lk = ak.rsplit("}", 1)[-1].lower()
   if "}" not in ak and lk in _SVG_W3C_NS and av == _SVG_W3C_NS[lk]: continue
   if lk.startswith("on") or _svg_unsafe_val(av, is_uri=(lk in _URI_ATTRS)): emit(rel, ln, "svg-unsafe-content", f"Forbidden {lk}")
  for txt in (el.text, el.tail):
   if txt and _svg_unsafe_val(txt): emit(rel, ln, "svg-unsafe-content", f"Unsafe <{tag}> text")
  if tag == "style" and el.text and dark and _NV in extract_colors_in_text(el.text): emit(rel, ln, "obsidian-first-dark-slab", "Dark SVG <style> uses #00335C")
  if tag == "rect" and dark:
   rw, rh = el.attrib.get("width", "").strip(), el.attrib.get("height", "").strip()
   fw = rw == "100%" or (vbw is not None and _pdim(rw) and abs(float(re.sub(r"px$", "", rw, flags=re.I)) - vbw) < 0.5)
   fh = rh == "100%" or (vbh is not None and _pdim(rh) and abs(float(re.sub(r"px$", "", rh, flags=re.I)) - vbh) < 0.5)
   if fw and fh and _NV in extract_colors_in_text(el.attrib.get("fill", "") + " " + el.attrib.get("style", "")): emit(rel, ln, "obsidian-first-dark-slab", "Dark SVG slab #00335C")

class _HTMLAuditor(HTMLParser):
 def __init__(self, rel: str, emit) -> None:
  super().__init__(convert_charrefs=True)
  self.rel, self.emit = rel, emit
  self.in_style = False; self.style_ln = 1; self.style_buf: list[str] = []
  self.svg_depth = 0; self.svg_start_ln = 1
  self.pic_stack: list[dict[str, Any]] = []
 def _check_svg_tag(self, tag: str, raw_attrs: list[tuple[str, str | None]], ln: int, is_root: bool) -> None:
  first_a: dict[str, str] = {}
  for rk, rv in raw_attrs:
   k = rk.lower()
   if k not in first_a: first_a[k] = rv or ""
  if is_root and not (_pdim(first_a.get("width")) and _pdim(first_a.get("height"))): self.emit(self.rel, ln, "zero-cls-svg-missing-dims", "Inline <svg> missing dims")
  if not is_root and tag in _BAD_SVG: self.emit(self.rel, ln, "svg-unsafe-content", f"Forbidden inline <{tag}>")
  for rk, rv in raw_attrs:
   k, v = rk.lower(), (rv or "")
   if k == "xmlns" or k.startswith("xmlns:"):
    if k in _SVG_W3C_NS and v == _SVG_W3C_NS[k]: continue
    self.emit(self.rel, ln, "svg-unsafe-content", f"Forbidden inline SVG {k}"); continue
   if k.startswith("on") or _svg_unsafe_val(v, is_uri=(k in _URI_ATTRS)): self.emit(self.rel, ln, "svg-unsafe-content", f"Forbidden inline SVG {k}")
 def handle_starttag(self, tag: str, raw_attrs: list[tuple[str, str | None]]) -> None:
  t, ln = tag.lower(), self.getpos()[0]
  a = {k.lower(): (v or "") for k, v in raw_attrs}
  if t == "style" and self.svg_depth == 0: self.in_style, self.style_ln, self.style_buf = True, ln, []; return
  if t == "svg":
   self._check_svg_tag(t, raw_attrs, ln, self.svg_depth == 0); self.svg_depth += 1; self.svg_start_ln = ln; return
  if self.svg_depth > 0: self._check_svg_tag(t, raw_attrs, ln, False); return
  if t == "picture": self.pic_stack.append({"ln": ln, "srcs": [], "imgs": []})
  elif t == "source" and self.pic_stack: self.pic_stack[-1]["srcs"].append(a)
  elif t == "img":
   if self.pic_stack: self.pic_stack[-1]["imgs"].append((ln, a))
   elif a.get("src", "").split("#", 1)[0].split("?", 1)[0].lower().endswith(".svg") and not (_pdim(a.get("width")) and _pdim(a.get("height"))):
    self.emit(self.rel, ln, "zero-cls-svg-missing-dims", "SVG <img> missing dims")
 def handle_startendtag(self, tag: str, raw_attrs: list[tuple[str, str | None]]) -> None:
  t, ln = tag.lower(), self.getpos()[0]
  a = {k.lower(): (v or "") for k, v in raw_attrs}
  if t == "svg": self._check_svg_tag(t, raw_attrs, ln, self.svg_depth == 0); return
  if self.svg_depth > 0: self._check_svg_tag(t, raw_attrs, ln, False); return
  if t in ("source", "img"): self.handle_starttag(tag, raw_attrs)
 def handle_endtag(self, tag: str) -> None:
  t = tag.lower()
  if t == "style" and self.in_style:
   self.in_style = False; _audit_css(self.rel, "".join(self.style_buf), self.style_ln, self.emit); self.style_buf.clear()
  elif t == "svg" and self.svg_depth > 0: self.svg_depth -= 1
  elif t == "picture" and self.pic_stack:
   p = self.pic_stack.pop(); ln, srcs, imgs = p["ln"], p["srcs"], p["imgs"]
   if not imgs: self.emit(self.rel, ln, "zero-cls-picture-missing-dims", "<picture> missing <img>")
   for iln, a in imgs:
    if not (_pdim(a.get("width")) and _pdim(a.get("height"))): self.emit(self.rel, iln, "zero-cls-picture-missing-dims", "<picture> <img> missing dims")
   if any("prefers-color-scheme" in s.get("media", "").lower() or ".svg" in s.get("srcset", "").lower() for s in srcs) or any(".svg" in a.get("src", "").lower() for _, a in imgs):
    hd = any(re.search(r"prefers-color-scheme\s*:\s*dark", s.get("media", ""), re.I) and s.get("srcset", "").strip() for s in srcs)
    hl = any(re.search(r"prefers-color-scheme\s*:\s*light", s.get("media", ""), re.I) and s.get("srcset", "").strip() for s in srcs)
    if not (hd and hl): self.emit(self.rel, ln, "zero-cls-dual-theme-incomplete", "<picture> needs dark+light <source> with srcset")
 def handle_data(self, data: str) -> None:
  if self.in_style: self.style_buf.append(data)
  elif self.svg_depth > 0 and _svg_unsafe_val(data): self.emit(self.rel, self.getpos()[0], "svg-unsafe-content", "Unsafe inline <svg> text")

def _audit_html(rel: str, raw: str, emit) -> None:
 norm = re.sub(r"=\s*\{\s*(\d+(?:\.\d+)?)\s*\}", r'="\1"', _blank(raw))
 parser = _HTMLAuditor(rel, emit)
 parser.feed(norm); parser.close()

def _audit_app(rel: str, raw: str, sfx: str, emit) -> None:
 mt = _strip_py_comments(_blank(raw)) if sfx == ".py" else _strip_comments(_blank(raw), slash_line=True)
 a = _CA.search(mt)
 if a and not _CR.search(mt): emit(rel, _ln(mt, a.start()), "missing-prefers-reduced-motion", "Missing reduced-motion guard")
 for rx, bg in _CB:
  for m in rx.finditer(mt):
   cs = extract_colors_in_text(m.group(1))
   if cs and contrast_ratio(cs[0], bg) < SC_1_4_11_MIN_RATIO: emit(rel, _ln(mt, m.start()), "wcag-sc-1-4-11-focus-contrast", f"{cs[0]} on {bg} < 3.0:1")

def _audit_json(rel: str, data: Any, emit, *, strict_root: bool = False) -> None:
 if not isinstance(data, dict):
  if strict_root: emit(rel, 1, "motion-invalid-spec", "Spec root must be a JSON object")
  return
 if "motion_primitives" in data or "motion_skills" in data:
  ps = data.get("motion_primitives") if "motion_primitives" in data else data.get("motion_skills")
  if not isinstance(ps, list): emit(rel, 1, "motion-invalid-spec", "motion_primitives must be list")
  else:
   seen: set[str] = set()
   for i, it in enumerate(ps):
    if not isinstance(it, dict): emit(rel, 1, "motion-invalid-spec", f"entry[{i}] not object"); continue
    nm = str(it.get("name") or f"entry[{i}]")
    if nm in seen: emit(rel, 1, "motion-duplicate-primitive", f"Duplicate '{nm}'")
    seen.add(nm)
    if not _sint(it.get("reduced_motion_ms")) or it["reduced_motion_ms"] != 0: emit(rel, 1, "motion-reduced-motion-nonzero", f"{nm}: reduced_motion_ms!=0")
    if it.get("rtl_logical") is not True: emit(rel, 1, "motion-rtl-logical-false", f"{nm}: rtl_logical!=true")
    d = it.get("duration_ms")
    if not _sint(d) or d < 0 or d > 400 or (nm == "FrequencyZeroGate" and d != 0): emit(rel, 1, "motion-doherty-budget", f"{nm}: duration_ms={d!r}")
    if "sync_feedback_ms" in it:
     sf = it["sync_feedback_ms"]
     if not _sint(sf) or sf < 0 or sf > 100 or (nm == "FrequencyZeroGate" and sf != 0): emit(rel, 1, "motion-sync-budget", f"{nm}: sync_feedback_ms={sf!r}")
   for rq in REQUIRED_DISNEY_PRIMITIVES:
    if rq not in seen: emit(rel, 1, "motion-missing-primitive", f"Missing '{rq}'")
 toks = data.get("tokens") if isinstance(data.get("tokens"), dict) else data
 for mode, dbg in (("dark", _OB), ("light", _WH)):
  sec = toks.get(mode) if isinstance(toks.get(mode), dict) else None
  if sec and isinstance(sec.get("border"), str):
   bc, bgc = extract_colors_in_text(sec["border"]), extract_colors_in_text(sec.get("canvas") if isinstance(sec.get("canvas"), str) else dbg)
   if bc and bgc and contrast_ratio(bc[0], bgc[0]) < SC_1_4_11_MIN_RATIO: emit(rel, 1, "wcag-sc-1-4-11-focus-contrast", f"tokens.{mode}.border < 3.0:1")

def _is_reg(p: Path) -> bool:
 try: return stat.S_ISREG(p.lstat().st_mode)
 except OSError: return False

def _collect(tp: Path) -> tuple[Path, list[Path]]:
 if tp.is_symlink(): raise ValueError(f"symlink rejected: {tp}")
 if not tp.exists(): raise ValueError(f"path not found: {tp}")
 if _is_reg(tp): return tp.parent.resolve(), [tp]
 if not tp.is_dir(): raise ValueError(f"non-regular target rejected: {tp}")
 root, files = tp.resolve(), []
 for dirpath, dirnames, filenames in os.walk(tp, followlinks=False):
  cur = Path(dirpath)
  keep: list[str] = []
  for d in sorted(dirnames):
   if d in _SKIP: continue
   dp = cur / d
   if dp.is_symlink(): raise ValueError(f"symlink rejected: {dp}")
   keep.append(d)
  dirnames[:] = keep
  for fn in sorted(filenames):
   p = cur / fn
   if p.is_symlink(): raise ValueError(f"symlink rejected: {p}")
   if not _is_reg(p): continue
   if not p.resolve().is_relative_to(root): raise ValueError(f"path escapes root: {p}")
   if p.suffix.lower() in _SCAN: files.append(p)
 return root, files

def audit_caliber_v21(target: str | Path, *, brand: str = "auto", spec_path: str | Path | None = None, allow: list[str] | None = None) -> dict[str, Any]:
 aset, (root, files), hits = set(allow or ()), _collect(Path(target)), []
 def emit(rf: str, ln: int, rule: str, msg: str) -> None:
  if rule not in aset and rule.split(":", 1)[0] not in aset: hits.append({"file": rf, "line": ln, "rule": rule, "message": msg})
 seen_res: set[Path] = set()
 for fp in files:
  seen_res.add(fp.resolve())
  try: rel = fp.resolve().relative_to(root).as_posix()
  except ValueError: rel = fp.name
  raw = fp.read_text(encoding="utf-8", errors="replace")
  sfx = fp.suffix.lower()
  eb = _brand(rel, raw, brand)
  _audit_colors(rel, raw, sfx, eb, _allow_e11_file(fp, rel, raw, eb), emit)
  if sfx in _CSS_EXT: _audit_css(rel, raw, 1, emit)
  elif sfx in _HTML_EXT: _audit_html(rel, raw, emit)
  elif sfx == ".svg": _audit_svg_tree(rel, raw, 1, emit, name=fp.name, standalone=True)
  elif sfx in _APP_EXT: _audit_app(rel, raw, sfx, emit)
  elif sfx == ".json":
   try: _audit_json(rel, json.loads(raw), emit)
   except json.JSONDecodeError as exc: emit(rel, 1, "invalid-json", str(exc))
 extra = 0
 if spec_path is not None:
  sp = Path(spec_path)
  if sp.is_symlink() or not _is_reg(sp): raise ValueError(f"spec not found or symlink: {sp}")
  if sp.resolve() not in seen_res:
   extra = 1
   sr = sp.read_text(encoding="utf-8", errors="replace")
   _audit_colors(sp.name, sr, ".json", _brand(sp.name, sr, brand), False, emit)
   try: _audit_json(sp.name, json.loads(sr), emit, strict_root=True)
   except json.JSONDecodeError as exc: emit(sp.name, 1, "invalid-json", str(exc))
 return {"check": "caliber", "status": "fail" if hits else "pass", "brand": brand, "files": len(files) + extra, "hits": hits, "rules_triggered": sorted({h["rule"] for h in hits})}

def _add_args(p: argparse.ArgumentParser) -> None:
 p.add_argument("path"); p.add_argument("--brand", choices=("auto", "chaos", "shaft", "automatest", "neutral"), default="auto")
 p.add_argument("--spec", default=None); p.add_argument("--allow", action="append", default=[])

def cmd_caliber(qc, args) -> int:
 res = audit_caliber_v21(args.path, brand=args.brand, spec_path=args.spec, allow=args.allow)
 return qc.report("caliber", qc.FAIL if res["hits"] else qc.PASS, brand=res["brand"], files=res["files"], hits=res["hits"], rules_triggered=res["rules_triggered"])

def register(add, qc) -> None:
 _add_args(add("caliber", lambda args: cmd_caliber(qc, args), "Caliber v2.1 QC (33-hex, 6-token, SC 1.4.11, Disney 12, Zero-CLS SVG, IBM Plex)"))

def main(argv: list[str] | None = None) -> int:
 ap = argparse.ArgumentParser(description="Caliber v2.1 QC validator"); _add_args(ap); args = ap.parse_args(argv)
 try: res = audit_caliber_v21(args.path, brand=args.brand, spec_path=args.spec, allow=args.allow)
 except (OSError, ValueError, json.JSONDecodeError) as exc:
  print(json.dumps({"check": "caliber", "status": "error", "error": str(exc)}, sort_keys=True)); return USAGE
 print(json.dumps(res, sort_keys=True))
 return FAIL if res["hits"] else PASS

if __name__ == "__main__": raise SystemExit(main())
