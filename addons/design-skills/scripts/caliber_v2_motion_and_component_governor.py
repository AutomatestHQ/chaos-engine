# SPDX-License-Identifier: MIT
"""Caliber v2.1 deterministic CI regression guard (+0 B L1).

Targets accidental UI/motion/brand regressions, not adversarial CSS obfuscation.
"""
from __future__ import annotations
import argparse, colorsys, json, math, re, unicodedata
from pathlib import Path
from typing import Any

CALIBER_GEOMETRY = "caliber-v1"
_LEGACY_33_CODES = (
 "06080D", "10141C", "161C28", "F2F7FF", "FF3B4D", "2F7DFF", "61D4FF",
 "1B5FD6", "0A6FBF", "0060A8", "006EC0", "0162AB", "00E5FF", "474747",
 "484848", "083344", "06B6D4", "0B1220", "07111F", "102A31", "00263F",
 "AF0505", "FFB547", "FFC46B", "7FD8C4", "4CC2FF", "8CC8FF", "7CC4FA",
 "F5FDFF", "DFF5F4", "0EA5E9", "14B8A6", "E11D48",
)
LEGACY_33_HEXES = tuple("#" + c for c in _LEGACY_33_CODES)
BANNED_LEGACY_HEXES = ("#F2F7FC",) + LEGACY_33_HEXES
STRICT_6_TOKENS = {"stealth_obsidian": "#0F172A", "calm_canvas": "#FFFFFF", "deep_navy": "#00335C", "krypton_sapphire": "#005596", "cyber_garnet": "#C4162A", "anodized_titanium": "#526378"}
WCAG_SC_1_4_11_BORDERS = {"dark": "#64748B", "light": "#526378"}
LIGHT_SURFACES = {"canvas": "#FFFFFF", "raised": "#F8FAFC", "border": "#526378", "ink": "#0F172A"}
DARK_SURFACES = {"canvas": "#0F172A", "raised": "#162033", "border": "#64748B", "ink": "#F8FAFC"}
GREEN_LANTERN_EMBLEM = {"titanium_upper": "#526378", "navy_lower": "#00335C", "moat": "#FFFFFF", "moat_px": 55.57, "moat_dp": 3.907, "emerald_ring": "#3C8527", "voxel_core": "#4ADE32", "forbidden": "#005596"}
REQUIRED_8_STATES = frozenset({"default", "hover", "focus_visible", "active", "disabled", "loading", "empty", "error"})
REQUIRED_SKILL_IDS = frozenset({str(i) for i in range(11, 21)})
MOTION_SKILL_NAMES = ("ConfirmPulse", "SharedElementMorph", "OpticalIconSwap", "RubberBandBoundary", "MaskedDirectionalReveal", "StagedFocusScrim", "FrequencyZeroGate", "FittsHitTargetGuard", "HicksProgressiveDisclosure", "DohertyFlowBudget")
SKILL_BY_ID = {str(11 + i): nm for i, nm in enumerate(MOTION_SKILL_NAMES)}
CALIBER_KIT_COMPONENTS = ("CaliberSquircleBadge", "CaliberActionButton", "CaliberCalmPill", "CaliberCardSurface", "CaliberSharedModalSheet", "CaliberSegmentedSwitch", "CaliberStatusIndicator", "CaliberDisclosurePanel", "CaliberToastBanner", "CaliberSearchCommandBar", "CaliberMetricTile", "CaliberEmptyErrorState")
CALIBER_KIT_SET = frozenset(CALIBER_KIT_COMPONENTS)
FITTS_FLOORS = {"web_px": 40, "android_dp": 48, "ios_pt": 44, "desktop_px": 36}
PROD_STRIP_TOKENS = ("dialkit", "__caliber_tuner__", "impeccable.style")
DESIGN_MD_MAX_TOKENS = 5000

_ZR = re.compile(r"^[-+]?(?:0+(?:\.0*)?|\.0+)(?:e[-+]?\d+)?(?:%|m?s|px|rem|em|pt|dvh|svh|vh|vw)?$", re.I)
_HEX = re.compile(r"(?<![0-9A-Za-z])(?:#([0-9A-Fa-f]{8}|[0-9A-Fa-f]{6})|0[xX]([0-9A-Fa-f][0-9A-Fa-f_]{5,11})[uU]?[lL]?)(?![0-9A-Za-z])")
_RGB = re.compile(r"rgba?\(\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?%?)\s*[,\s]\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?%?)\s*[,\s]\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?%?)[^)]*\)", re.I)
_HSL = re.compile(r"hsla?\(\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)(deg|turn|grad|rad)?\s*[,\s]\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)%\s*[,\s]\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)%[^)]*\)", re.I)
_LAY = re.compile(r"^(?:all|top|left|right|bottom|(?:min-|max-)?(?:width|height|inline-size|block-size)|inset(?:-[a-z-]+)?|margin(?:-[a-z-]+)?|padding(?:-[a-z-]+)?|gap|row-gap|column-gap|grid-template(?:-[a-z-]+)?|flex(?:-[a-z-]+)?|font-size|border(?:-(?:top|right|bottom|left|inline(?:-[a-z]+)?|block(?:-[a-z]+)?))?-width|border)$", re.I)
_PHY = re.compile(r"\b(?:margin|padding|border)-(?:left|right)(?:-[a-z]+)?\s*:|\bborder-(?:top|bottom)-(?:left|right)-radius\s*:|(?<![a-z-])(?:left|right)\s*:|\b(?:text-align|float|clear)\s*:\s*(?:left|right)\b", re.I)
_BVH = re.compile(r"\b100(?:\.0+)?vh\b", re.I)
_TM = re.compile(r"^[-+]?(?:\d+(?:\.\d+)?|\.\d+)(m?s)$", re.I)
_EZ = re.compile(r"^(?:ease(?:-in|-out|-in-out)?|linear|step-start|step-end|steps\(|cubic-bezier\()", re.I)
_SC = re.compile(r"\b(scale(?:3d|x|y|z)?|matrix)\(([^)]*)\)", re.I)
_CH = re.compile(r"chaos", re.I)
_TR = re.compile(r"\btransparent\b|(?:rgba?|hsla?)\(\s*[^,/)()]+(?:,\s*[^,/)()]+){2}\s*,\s*(?:0+(?:\.0*)?|\.0+)%?\s*\)|(?:rgba?|hsla?)\([^/()]*/\s*(?:0+(?:\.0*)?|\.0+)%?\s*\)", re.I)
_NZ = re.compile(r"[-+]?(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*|\.\d*[1-9]\d*)(?:px|rem|em|pt|%|vh|vw)?", re.I)
_SAFE_P = ("padding-bottom", "padding-block-end", "margin-bottom", "margin-block-end", "bottom", "height", "min-height", "inset-block-end")
_HUNIT = {"deg": 1 / 360, "turn": 1.0, "grad": 1 / 400, "rad": 1 / (2 * math.pi)}

def _sint(v: Any) -> bool: return isinstance(v, int) and not isinstance(v, bool)
def _snum(v: Any) -> float:
 if isinstance(v, bool) or not isinstance(v, (int, float)): raise ValueError("expected finite number")
 try: x = float(v)
 except OverflowError as e: raise ValueError("number overflow") from e
 if not math.isfinite(x): raise ValueError("non-finite number")
 return x
def _clean(s: str) -> str: return "".join(c for c in unicodedata.normalize("NFKC", s) if unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp") or c in "\n\t ")
def _strs(o: Any) -> list[str]:
 if isinstance(o, str): return [o]
 if isinstance(o, dict): return [s for k, v in o.items() for s in _strs(k) + _strs(v)]
 return [s for x in o for s in _strs(x)] if isinstance(o, (list, tuple, set, frozenset)) else []

def _scan(text: str, *, strip: bool = False, sep: str = "") -> list[str]:
 """Quote/paren-aware CSS helper: strip comments or split on sep at depth 0."""
 out, buf, q, d, i, n = [], [], "", 0, 0, len(text)
 while i < n:
  c = text[i]
  if q:
   (out if strip else buf).append(c)
   if c == "\\" and i + 1 < n: i += 1; (out if strip else buf).append(text[i])
   elif c == q or c == "\n": q = ""
  elif c in "\"'": q = c; (out if strip else buf).append(c)
  elif strip and c == "/" and i + 1 < n and text[i + 1] == "*":
   e = text.find("*/", i + 2); out.append(" ")
   if e == -1: break
   i = e + 1
  elif not strip and c == "(": d += 1; buf.append(c)
  elif not strip and c == ")": d = max(0, d - 1); buf.append(c)
  elif not strip and sep and c == sep and d == 0: out.append("".join(buf)); buf.clear()
  else: (out if strip else buf).append(c)
  i += 1
 if strip: return ["".join(out)]
 if buf: out.append("".join(buf))
 return out

def _split(t: str, sep: str) -> list[str]: return _scan(t, sep=sep)
def _blocks(css: str) -> list[tuple[list[str], str, str]]:
 out, st, buf, q, d, i, n = [], [], [], "", 0, 0, len(css)
 while i < n:
  c = css[i]
  if q:
   buf.append(c)
   if c == "\\" and i + 1 < n: i += 1; buf.append(css[i])
   elif c == q or c == "\n": q = ""
  elif c in "\"'": q = c; buf.append(c)
  elif c == "(": d += 1; buf.append(c)
  elif c == ")": d = max(0, d - 1); buf.append(c)
  elif c == "{" and d == 0:
   hdr = "".join(buf).strip(); buf.clear()
   if st:
    ps = _split(hdr, ";")
    if len(ps) > 1: st[-1][1].extend(p for p in ps[:-1] if p.strip()); hdr = ps[-1].strip()
   st.append((hdr, []))
  elif c == "}" and d == 0:
   tl = "".join(buf).strip(); buf.clear()
   if st:
    hdr, ch = st.pop()
    if tl: ch.append(tl)
    out.append(([h for h, _ in st], hdr, ";".join(ch)))
  else: buf.append(c)
  i += 1
 tl = "".join(buf).strip()
 while st:
  hdr, ch = st.pop()
  if tl: ch.append(tl); tl = ""
  out.append(([h for h, _ in st], hdr, ";".join(ch)))
 return out

def _decls(body: str) -> list[tuple[str, str]]:
 return [(k.strip().lower(), re.sub(r"!important\b", "", v, flags=re.I).strip()) for seg in _split(body, ";") if ":" in seg for k, v in (seg.split(":", 1),)]
def _chan(t: str) -> int:
 x = float(t[:-1]) * 2.55 if t.endswith("%") else float(t)
 if not math.isfinite(x): raise ValueError("non-finite")
 return max(0, min(255, int(round(x))))
def _ws_top(text: str) -> list[str]:
 return [p.strip() for p in _split(text, " ") if p.strip()]
def _banned_hex_hits(text: str, banned: tuple[str, ...]) -> list[str]:
 norm = _clean(text)
 tg = {h[1:].upper(): tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in banned}
 hits = {f"#{c}" for m in _HEX.finditer(norm) for r in (((m.group(1) or m.group(2)).replace("_", "")).upper(),) if len(r) in (6, 8) for c in ((r,) if len(r) == 6 else (r[:6], r[2:])) if c in tg}
 for m in _RGB.finditer(norm):
  try: rgb = (_chan(m.group(1)), _chan(m.group(2)), _chan(m.group(3)))
  except (ValueError, OverflowError): continue
  hits.update(f"#{h}" for h, t in tg.items() if rgb == t)
 for m in _HSL.finditer(norm):
  try:
   hv, sv, lv = float(m.group(1)), float(m.group(3)) / 100, float(m.group(4)) / 100
   if not (math.isfinite(hv) and math.isfinite(sv) and math.isfinite(lv)): continue
   hn = (hv * _HUNIT[(m.group(2) or "deg").lower()]) % 1.0
   rgb = tuple(max(0, min(255, int(round(c * 255.0)))) for c in colorsys.hls_to_rgb(hn, max(0.0, min(1.0, lv)), max(0.0, min(1.0, sv))))
  except (ValueError, OverflowError): continue
  hits.update(f"#{h}" for h, t in tg.items() if all(abs(rgb[i] - t[i]) <= 1 for i in range(3)))
 return sorted(hits)

def _media_ok(hdr: str, feat: str, val: str) -> bool:
 m = re.match(r"^@media(?=\s|\()(.*)$", hdr.strip().lower(), re.S)
 if not m: return False
 q = m.group(1).strip()
 bs = [b.strip() for b in q.split(",")]
 return bool(q) and not re.search(r"\b(?:not|or|print)\b", q) and all(re.search(rf"\(\s*{feat}\s*:\s*{val}\s*\)", b) for b in bs)
def _live(ps: list[str]) -> bool: return not any(re.match(r"^@media(?=\s|\()", p.strip().lower()) and re.search(r"\bnot\s+all\b", p.lower()) for p in ps)
def _rsel(ps: list[str], sel: str) -> str:
 s = sel.strip()
 anc = next((p.strip() for p in reversed(ps) if not p.lstrip().startswith("@")), "") if "&" in s else ""
 return s.replace("&", anc) if anc else s
def _base(sel: str) -> str: return re.sub(r"::?[a-z-]+(?:\([^)]*\))?", "", sel.strip().lower()).strip()

def _outline_state(ds: list[tuple[str, str]]) -> tuple[bool, bool]:
 ov = os_ = ow = oc = bx = None
 for k, v in ds:
  l = v.lower()
  if k == "outline": ov, os_, ow, oc = l, None, None, None
  elif k == "outline-style": os_ = l
  elif k == "outline-width": ow = l
  elif k == "outline-color": oc = l
  elif k == "box-shadow": bx = l
 bad_sub = os_ in ("none", "hidden") or bool(ow and _ZR.match(ow.split()[0])) or bool(oc and _TR.search(oc))
 off = bad_sub or (ov is not None and (any(t in ("none", "hidden") or _ZR.match(t) for t in ov.split()) or bool(_TR.search(ov))))
 vis_out = (ov is not None and not off) or (not bad_sub and os_ not in (None, "none", "hidden") and ow is not None)
 vis_bx = bx is not None and bx != "none" and any(ly.strip() and ly.strip() != "none" and not _TR.search(ly) and bool(_NZ.search(re.sub(r"(?:rgba?|hsla?)\([^)]*\)|#[0-9a-f]{3,8}", "", ly))) for ly in _split(bx, ","))
 return off, vis_out or vis_bx

def _check_depth(d: Any) -> list[str]:
 return [f"INVALID_LAUNCH_WATERFALL_DEPTH:{d}"] if (not _sint(d) or d < 1) else ([f"SEQUENTIAL_LAUNCH_WATERFALL_DEPTH:{d}"] if d > 2 else [])

def rubber_band_offset(distance: float, dimension: float, coeff: float = 0.55) -> float:
 d, r, c = _snum(distance), _snum(dimension), _snum(coeff)
 if c < 0: raise ValueError("negative coeff")
 if d <= 0 or r <= 0 or c == 0: return 0.0
 m = max(d, r); dm, rm = d / m, r / m; cr = c * rm
 if not math.isfinite(cr): return d
 o = (cr * dm) / (dm + cr) * m
 return o if math.isfinite(o) else (min(d, c * r) if math.isfinite(c * r) else d)

def concentric_outer_radius(inner_radius_px: float, padding_px: float) -> float:
 ir, pd = _snum(inner_radius_px), _snum(padding_px)
 if ir < 0 or pd < 0: raise ValueError("negative radius or padding")
 if not math.isfinite(ir + pd): raise ValueError("radius overflow")
 return ir + pd

def audit_design_md_taste(text: str, max_tokens: int = DESIGN_MD_MAX_TOKENS, *, is_chaos: bool = False) -> list[str]:
 if not isinstance(text, str) or not _sint(max_tokens) or max_tokens <= 0: return ["INVALID_DESIGN_MD"]
 cl = _clean(text)
 errs = ["DIALKIT_OR_TELEMETRY_PROD_STRIP"] if any(t in cl.lower() for t in PROD_STRIP_TOKENS) else []
 errs.extend(f"NO_LEGACY_HEX:{h}" for h in _banned_hex_hits(cl, BANNED_LEGACY_HEXES + (("#005596",) if (is_chaos or _CH.search(cl)) else ())))
 est = max(len(re.findall(r"\S+", cl)), len(re.findall(r"[^\w\s]|\w+", cl)), (len(cl) + 3) // 4, sum(1 for c in cl if ord(c) > 127))
 return errs + ([f"DESIGN_MD_TOKEN_CAP:{est}>={max_tokens}"] if est >= max_tokens else [])

def audit_caliber_v21_bundle(spec: dict[str, Any], css_text: str, *, prod_build: bool = True) -> list[str]:
 if not isinstance(spec, dict) or not isinstance(css_text, str): return ["INVALID_BUNDLE_INPUT"]
 css = _scan(css_text, strip=True)[0]
 blks = _blocks(css)
 stxt = "\n".join(_strs(spec))
 ban = BANNED_LEGACY_HEXES + (("#005596",) if _CH.search(_clean(str(spec.get("brand", "")))) else ())
 errs = [f"NO_LEGACY_HEX:{h}" for h in sorted(set(_banned_hex_hits(stxt, ban) + _banned_hex_hits(css, ban)))]
 sc0 = lay = hov = red = False
 need, vis_ds = set(), {}
 for ps, sel, body in blks:
  if not body or (sel.lstrip().startswith("@") and not any(":hover" in p.lower() for p in ps if not p.lstrip().startswith("@"))): continue
  ds = _decls(body); live = _live(ps); rs = _rsel(ps, sel); rsl = rs.lower()
  in_kf = any(re.match(r"^@(?:-webkit-)?keyframes\b", p.strip().lower()) for p in ps)
  if (":hover" in rsl or any(":hover" in p.lower() for p in ps if not p.lstrip().startswith("@"))) and not (live and any(_media_ok(p, "hover", "hover") for p in (*ps, sel))): hov = True
  in_red = live and any(_media_ok(p, "prefers-reduced-motion", "reduce") for p in ps)
  for k, v in ds:
   if k == "scale" and any(_ZR.match(t) for t in v.split()): sc0 = True
   for m in _SC.finditer(v):
    fn, ag = m.group(1).lower(), [a.strip() for a in m.group(2).split(",") if a.strip()]
    if (fn.startswith("scale") and any(_ZR.match(a) for a in ag)) or (fn == "matrix" and len(ag) == 6 and all(_ZR.match(ag[i]) for i in range(4))): sc0 = True
   if in_kf and _LAY.match(k): lay = True
   if k in ("transition", "transition-property"):
    for it in _split(v, ","):
     tk = it.strip().split()
     if tk and (_LAY.match(tk[0]) or (k == "transition" and (_TM.match(tk[0]) or _EZ.match(tk[0])))): lay = True
   if in_red:
    if k in ("transition-duration", "animation-duration"):
     items = [t.strip() for t in v.split(",") if t.strip()]
     if not items or not all(_ZR.match(t) for t in items): red = "bad"
     elif red is False: red = True
    elif k in ("transition", "animation"):
     if any((m := _TM.match(t)) and float(t[:-len(m.group(1))]) > 0 for t in re.split(r"[\s,]+", v) if t): red = "bad"
     elif red is False and ("none" in v.lower() or any(_ZR.match(t) for t in v.split())): red = True
  if live and not sel.lstrip().startswith("@"):
   off, _ = _outline_state(ds)
   for pt in _split(rsl, ","):
    b = _base(pt)
    if ":focus-visible" in pt: vis_ds.setdefault(b, []).extend(ds)
    elif off: need.add(b)
 vis = {b: _outline_state(ds)[1] for b, ds in vis_ds.items()}
 for b, ds in vis_ds.items():
  off_v, ok_v = _outline_state(ds)
  if off_v and not ok_v: need.add(b)
 for f, c in ((sc0, "NO_SCALE_ZERO"), (lay, "NO_LAYOUT_ANIM"), (hov, "HOVER_GUARD"), (red is not True, "REDUCED_MOTION"), (bool(_PHY.search(css)), "RTL_LOGICAL"), (bool(_BVH.search(css)), "USE_100SVH_NOT_100VH"), (not all(vis.get(b, False) for b in need), "FOCUS_VISIBLE_REQUIRED")):
  if f: errs.append(c)
 if prod_build and any(t in _clean(stxt + "\n" + css_text).lower() for t in PROD_STRIP_TOKENS): errs.append("DIALKIT_OR_TELEMETRY_PROD_STRIP")
 if "\u2014" in stxt or "\u2014" in css: errs.append("NO_EM_DASH_IN_UI")
 if "geometry" in spec and spec.get("geometry") != CALIBER_GEOMETRY: errs.append("INVALID_GEOMETRY")
 ln = spec.get("launch")
 if ln is not None: errs.extend(_check_depth(ln["waterfall_depth"]) if isinstance(ln, dict) and "waterfall_depth" in ln else (["INVALID_LAUNCH_WATERFALL_DEPTH:invalid"] if not isinstance(ln, dict) else []))
 sk = spec.get("motion_skills")
 if not isinstance(sk, list): errs.append("MISSING_SKILL")
 else:
  sn: list[str] = []
  for s in sk:
   if not isinstance(s, dict): errs.append("INVALID_SKILL_ENTRY"); continue
   sid, nm, dur, sf, rm = s.get("id"), s.get("name"), s.get("duration_ms"), s.get("sync_feedback_ms"), s.get("reduced_motion_ms")
   if not isinstance(sid, str): errs.append(f"INVALID_SKILL_ID:{sid}")
   elif sid in sn: errs.append(f"DUPLICATE_SKILL:{sid}")
   sn.append(str(sid))
   if str(sid) in SKILL_BY_ID and nm != SKILL_BY_ID[str(sid)]: errs.append(f"INVALID_SKILL_NAME:{sid}:{nm}")
   if not _sint(dur) or dur < 0 or dur > 400 or (sid == "17" and dur != 0): errs.append(f"DOHERTY_BUDGET:{nm}")
   if not _sint(sf) or sf < 0 or sf > 100 or (sid == "17" and sf != 0): errs.append(f"DOHERTY_SYNC_BUDGET:{nm}")
   if not _sint(rm) or rm != 0: errs.append(f"SKILL_REDUCED_MOTION:{nm}")
   if s.get("rtl_logical") is not True: errs.append(f"SKILL_RTL:{nm}")
  if set(sn) != REQUIRED_SKILL_IDS or len(sn) != 10: errs.append("MISSING_SKILL")
 cp = spec.get("components")
 if not isinstance(cp, list) or len(cp) < 12: errs.append("COMPONENT_COUNT")
 else:
  nms: set[str] = set()
  for c in cp:
   if not isinstance(c, dict): errs.append("INVALID_COMPONENT_ENTRY"); continue
   nm = c.get("name")
   if not isinstance(nm, str) or not nm.strip() or nm in nms: errs.append(f"DUPLICATE_COMPONENT:{nm}"); continue
   nms.add(nm)
   st = c.get("states")
   if not (isinstance(st, (list, tuple, set, frozenset)) and all(isinstance(x, str) for x in st) and len(st) == 8 and frozenset(st) == REQUIRED_8_STATES): errs.append(f"STATE_COVERAGE:{nm}")
   if not _sint(c.get("primary_cta_count")) or not (0 <= c["primary_cta_count"] <= 1): errs.append(f"HICKS_SINGLE_CTA:{nm}")
   if c.get("focus_visible_ring") is not True: errs.append(f"FOCUS_RING:{nm}")
   hit = c.get("min_hit")
   errs.extend(f"FITTS_FLOOR:{nm}:{k}" for k, fl in FITTS_FLOORS.items() if not isinstance(hit, dict) or not _sint(hit.get(k)) or hit[k] < fl)
  if not CALIBER_KIT_SET.issubset(nms): errs.append("MISSING_CALIBER_KIT_COMPONENTS")
 return errs

def _has_safe(s: str) -> bool:
 l = s.lower()
 return "safe-area-inset-bottom" in l and not re.search(r"calc\(\s*0+(?:\.0+)?\s*\*", l)
def _bot0(ds: list[tuple[str, str]]) -> bool:
 st: dict[str, bool] = {}
 for k, v in ds:
  t = _ws_top(v.lower())
  if not t: continue
  if k in ("bottom", "inset-block-end"): st[k] = bool(_ZR.match(t[0]))
  elif k == "inset-block": st["inset-block-end"] = bool(_ZR.match(t[0 if len(t) == 1 else 1]))
  elif k == "inset": st["bottom"] = bool(_ZR.match(t[0 if len(t) in (1, 2) else 2]))
 return any(st.values())
def _safe_bot(ds: list[tuple[str, str]]) -> bool:
 st: dict[str, bool] = {}
 for k, v in ds:
  t = _ws_top(v)
  if k in _SAFE_P: st[k] = _has_safe(v)
  elif k == "padding-block" and t: st["padding-block-end"] = _has_safe(t[0 if len(t) == 1 else 1])
  elif k == "padding" and t: st["padding-bottom"] = _has_safe(t[0 if len(t) in (1, 2) else 2])
 return any(st.values())

def audit_responsive_and_launch_contracts(css_text: str, launch_waterfall_depth: int = 1) -> list[str]:
 if not isinstance(css_text, str): return ["INVALID_CSS_INPUT"]
 mg: dict[str, list[tuple[str, str]]] = {}
 for ps, sel, body in _blocks(_scan(css_text, strip=True)[0]):
  if not body or sel.lstrip().startswith("@") or not _live(ps): continue
  ds = _decls(body)
  for pt in _split(_rsel(ps, sel), ","): mg.setdefault(pt.strip().lower(), []).extend(ds)
 bad = any(any(k == "position" and v.lower() in ("fixed", "sticky") for k, v in ds) and _bot0(ds) and not _safe_bot(ds) for ds in mg.values())
 return (["MISSING_SAFE_AREA_INSET_BOTTOM"] if bad else []) + _check_depth(launch_waterfall_depth)

def main(argv: list[str] | None = None) -> int:
 ap = argparse.ArgumentParser(description="Caliber v2.1 CI regression guard")
 ap.add_argument("--spec", type=Path, required=True); ap.add_argument("--css", type=Path, required=True)
 ap.add_argument("--design-md", type=Path); ap.add_argument("--depth", type=int, default=1); ap.add_argument("--dev", action="store_true")
 a = ap.parse_args(argv); spec = json.loads(a.spec.read_text(encoding="utf-8"))
 if not isinstance(spec, dict): print(json.dumps({"ok": False, "errors": ["INVALID_BUNDLE_INPUT"]}, sort_keys=True)); return 1
 css = a.css.read_text(encoding="utf-8")
 errs = list(dict.fromkeys(audit_caliber_v21_bundle(spec, css, prod_build=not a.dev) + audit_responsive_and_launch_contracts(css, a.depth) + (audit_design_md_taste(a.design_md.read_text(encoding="utf-8"), is_chaos=bool(_CH.search(_clean(str(spec.get("brand", "")))))) if a.design_md else [])))
 print(json.dumps({"ok": not errs, "errors": errs}, sort_keys=True))
 return 0 if not errs else 1

if __name__ == "__main__": raise SystemExit(main())
