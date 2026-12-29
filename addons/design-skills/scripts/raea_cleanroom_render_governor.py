# SPDX-License-Identifier: MIT
from collections.abc import Iterable, Mapping
import math
import re

PROFILES = {
  "short_9x16": (540, 960, 30, 4.5, 18),
  "launch_16x9": (960, 540, 30, 4.5, 24),
  "training_16x9": (960, 540, 30, 8.0, 45),
  "omg_9x16": (540, 960, 30, 4.5, 20),
  "turntable_3d": (960, 540, 30, 4.5, 12),
  "canvas": (640, 360, 60, 4.5, 10),
}
_FW = (
  ("fsl", r"\bshinyobjectz/raea\b|\bFSL-1\.1(?:-ALv2)?\b|@raea/"),
  ("raea_io", r"\braea\.io\b"),
  ("skill_inj", r"(?:~[^/\s]*|\$\{?HOME\}?|/(?:[^/\s]+/)*[^/\s]+)/\.claude/skills/raea\b"),
  ("weights", r"\bstable-audio-open\b|\bSA-1\.0\b|\braea\s+make\s+sao\b|\bsmart-turn-v3\b"),
)
_BRAND = {"automatest": "#005596", "shaft": "#005596", "chaos": "#C4162A", "omg": "#C4162A"}


def _num(v):
  if not isinstance(v, (int, float)) or isinstance(v, bool):
    return False
  try:
    return math.isfinite(v)
  except OverflowError:
    return False


def _flatten_text(v):
  out, active = [], set()
  def walk(x):
    if isinstance(x, (bytes, bytearray, memoryview)):
      out.append(bytes(x).decode("utf-8", "replace"))
    elif isinstance(x, str):
      out.append(x)
    elif isinstance(x, (Mapping, Iterable)):
      oid = id(x)
      if oid in active:
        return
      active.add(oid)
      try:
        if isinstance(x, Mapping):
          for k, val in x.items():
            walk(k); walk(val)
        else:
          for item in x:
            walk(item)
      finally:
        active.discard(oid)
    else:
      out.append(str(x))
  walk(v)
  return re.sub(r"\\+", "/", "\n".join(out).replace("\\/", "/"))


def audit_firewall(m):
  text = _flatten_text(m)
  h = [k for k, pat in _FW if re.search(pat, text, re.I)]
  return {"ok": not h, "blocked": h}


def check_render_goal(s, stage="done"):
  if not isinstance(s, Mapping):
    return {"ok": False, "stage": stage, "issues": ["bad_spec"]}
  if stage not in ("edit", "done"):
    return {"ok": False, "stage": stage, "issues": ["bad_stage"]}
  pr = s.get("profile", "short_9x16")
  if not isinstance(pr, str) or pr not in PROFILES:
    return {"ok": False, "stage": stage, "issues": ["bad_profile"]}
  cx, cy, fps, cr, mf = PROFILES[pr]
  e = []
  is_v = pr in ("short_9x16", "omg_9x16")
  if "center" in s:
    c = s["center"]
    if not isinstance(c, (tuple, list)) or len(c) != 2 or not (_num(c[0]) and _num(c[1])) or tuple(c) != (cx, cy):
      e.append("center")
  if "safe_x" in s:
    sx = s["safe_x"]
    lo, hi = (72, 1008) if is_v else (0, 2 * cx)
    if not isinstance(sx, (tuple, list)) or len(sx) != 2 or not (_num(sx[0]) and _num(sx[1])) or not (lo <= sx[0] < sx[1] <= hi):
      e.append("safe_x")
  if "companion_x2" in s:
    x2 = s["companion_x2"]
    lim = 772 if is_v else 2 * cx
    if not _num(x2) or not (0 <= x2 <= lim):
      e.append("companion_x2")
  if stage == "done":
    rg = s.get("reading_grace_s", 0.1)
    if not _num(rg) or rg < 0.1:
      e.append("grace")
    ch = s.get("clause_hold_frames", round(0.4 * fps))
    if not _num(ch) or ch < round(0.4 * fps):
      e.append("hold")
    ct = s.get("contrast", cr)
    if not _num(ct) or ct < cr:
      e.append("wcag")
    fr = s.get("frozen_run_frames", 0)
    if not _num(fr) or not (0 <= fr <= mf):
      e.append("freeze")
    lf = s.get("lufs", -14.0)
    tp = s.get("true_peak_dbtp", -1.5)
    if not _num(lf) or not _num(tp) or abs(lf + 14.0) > 0.25 or tp > -1.5:
      e.append("loudness")
  return {"ok": not e, "stage": stage, "profile": pr, "issues": e}


def decompile_single_clock_cues(b, bpm=120.0, fps=30):
  if not isinstance(b, Mapping) or not _num(bpm) or not _num(fps) or bpm <= 0 or fps <= 0:
    raise ValueError("invalid clock spec")
  cues = b.get("cues", ())
  if isinstance(cues, (str, bytes)) or not isinstance(cues, (list, tuple)):
    raise ValueError("cues must be a list or tuple")
  bar = 240.0 * fps / bpm
  if not math.isfinite(bar) or bar < 1.0:
    raise ValueError("bar duration under 1 frame")
  out = []
  for i, c in enumerate(cues):
    f0, f1 = round(i * bar), round((i + 1) * bar)
    if f1 <= f0:
      raise ValueError("bar duration under 1 frame")
    out.append({"cue": c, "frame": f0, "end": f1, "bar": i + 1})
  return out


def _dedup(seq):
  out = []
  for x in seq:
    if not any(x == y and type(x) is type(y) for y in out):
      out.append(x)
  return out


def score_taste_fingerprint(sb, fp):
  if not isinstance(sb, Mapping) or not isinstance(fp, Mapping):
    return {"ok": False, "score": 0.0, "brand": "", "violations": ["bad_spec"]}
  raw_b = sb.get("brand", "automatest")
  b = raw_b.strip().lower() if isinstance(raw_b, str) else ""
  if b not in _BRAND:
    return {"ok": False, "score": 0.0, "brand": b, "violations": ["unknown_brand"]}
  exp = _BRAND[b]
  raw_av = fp.get("avoid", ())
  raw_tr = sb.get("traits", ())
  bad_types = (str, bytes, bytearray, memoryview, Mapping)
  if isinstance(raw_av, bad_types) or not isinstance(raw_av, Iterable) or isinstance(raw_tr, bad_types) or not isinstance(raw_tr, Iterable):
    return {"ok": False, "score": 0.0, "brand": b, "violations": ["bad_traits"]}
  traits = list(raw_tr)
  avoid = _dedup(raw_av)
  raw_acc = sb.get("accent", exp)
  a = isinstance(raw_acc, str) and raw_acc.strip().upper() == exp
  v = [x for x in avoid if x in traits] + ([] if a else ["bleed"])
  st, ft = sb.get("tone"), fp.get("tone")
  sd, fd = sb.get("density"), fp.get("density")
  tm = st is not None and ft is not None and type(st) is not bool and type(ft) is not bool and st == ft
  dm = sd is not None and fd is not None and type(sd) is not bool and type(fd) is not bool and sd == fd
  sc = round(max(0.0, (int(a) + int(tm) + int(dm)) / 3 - 0.3 * len(v)), 3)
  return {"ok": not v and sc >= 0.6, "score": sc, "brand": b, "violations": v}
