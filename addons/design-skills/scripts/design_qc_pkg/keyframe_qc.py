"""Clean-room 0 MiB VRAM keyframe animation curve JSON validator."""
from __future__ import annotations
import json, math
from pathlib import Path
from typing import Any

_BOUND = ("opacity", "roughness", "metallic")
_BANNED = ("__TheatreJS_StudioBundle", "@theatre/studio")
_FIN = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))

def solve_unit_bezier(x1: float, y1: float, x2: float, y2: float, u: float) -> float:
 """Evaluate cubic UnitBezier(x1, y1, x2, y2) at u in [0, 1]."""
 if u <= 0.0: return 0.0
 if u >= 1.0: return 1.0
 cx, cy = 3.0 * x1, 3.0 * y1
 bx, by = 3.0 * (x2 - x1) - cx, 3.0 * (y2 - y1) - cy
 ax, ay = 1.0 - cx - bx, 1.0 - cy - by
 t, lo, hi = u, 0.0, 1.0
 for _ in range(8):
  xe = ((ax * t + bx) * t + cx) * t - u
  if abs(xe) < 1e-7: break
  lo, hi = (t, hi) if xe < 0.0 else (lo, t)
  dx = (3.0 * ax * t + 2.0 * bx) * t + cx
  nt = t - xe / dx if abs(dx) >= 1e-7 else -1.0
  t = nt if lo <= nt <= hi else 0.5 * (lo + hi)
 return ((ay * t + by) * t + cy) * t

def _extract(data: Any) -> tuple[list[tuple[str, dict[str, Any], float | None]], list[str]]:
 if not isinstance(data, dict): return [], ["HB_KF_SCHEMA: root must be object"]
 out: list[tuple[str, dict[str, Any], float | None]] = []
 sch, dv = data.get("schema") or data.get("schemaVersion"), data.get("definitionVersion")
 if sch == "ChaosCurveTrack/v1":
  raw, sub = data.get("tracks"), data.get("subUnitsPerUnit")
  items = [(str(t.get("property") or t.get("name") or f"t{i}"), t) for i, t in enumerate(raw)] if isinstance(raw, list) else (list(raw.items()) if isinstance(raw, dict) else [])
  for k, t in items:
   if isinstance(t, dict): out.append((str(k), t, sub))
 elif dv == "0.4.0":
  if not isinstance(data.get("revisionHistory"), list) or not isinstance(data.get("sheetsById"), dict):
   return [], ["HB_KF_SCHEMA: 0.4.0 requires revisionHistory and sheetsById"]
  for sid, sh in data["sheetsById"].items():
   seq = sh.get("sequence") if isinstance(sh, dict) else None
   if not isinstance(seq, dict) or not isinstance(seq.get("tracksByObject"), dict): continue
   sub = seq.get("subUnitsPerUnit")
   for oid, obj in seq["tracksByObject"].items():
    td = obj.get("trackData", obj) if isinstance(obj, dict) else None
    if not isinstance(td, dict): continue
    for p, t in td.items():
     if isinstance(t, dict) and "keyframes" in t:
      if t.get("type") not in ("BasicKeyframedTrack", "QuaternionSlerpTrack"):
       return [], [f"HB_KF_SCHEMA: bad track type {t.get('type')!r}"]
      out.append((f"{sid}.{oid}.{p}", t, sub))
 else:
  return [], [f"HB_KF_SCHEMA: unsupported schema {sch!r}/{dv!r}"]
 return (out, []) if out else ([], ["HB_KF_SCHEMA: no keyframe tracks"])

def check_keyframe_curves(data: Any, *, raw_text: str = "", fps: float = 30.0, duration_s: float | None = None) -> dict[str, Any]:
 """Validate curves against HB_KF_SCHEMA, HB_KF_HANDLES, and HB_KF_QUAT_OVERSHOOT."""
 if not _FIN(fps) or fps <= 0: raise ValueError("fps must be > 0")
 blob = raw_text or json.dumps(data)
 errs = [f"HB_KF_SCHEMA: forbidden {tok}" for tok in _BANNED if tok in blob]
 warns: list[str] = []
 tracks, se = _extract(data)
 errs.extend(se)
 step = 1.0 / fps
 for tid, tr, ssub in tracks:
  kfs = tr.get("keyframes")
  if not isinstance(kfs, list) or not kfs:
   errs.append(f"HB_KF_HANDLES: {tid} empty"); continue
  tt = tr.get("trackType") or tr.get("type") or "BasicKeyframedTrack"
  sub = tr.get("subUnitsPerUnit", ssub)
  bnd = any(b in tid.lower() or b in str(tr.get("property", "")).lower() for b in _BOUND)
  prev = -math.inf
  for i, kf in enumerate(kfs):
   if not isinstance(kf, dict) or not _FIN(kf.get("position")):
    errs.append(f"HB_KF_HANDLES: {tid}[{i}] bad position"); continue
   pos = float(kf["position"])
   if pos <= prev: errs.append(f"HB_KF_HANDLES: {tid}[{i}] non-monotonic {pos}")
   if duration_s is not None and (pos < -1e-6 or pos > duration_s + 1e-6):
    errs.append(f"HB_KF_HANDLES: {tid}[{i}] {pos} outside [0,{duration_s}]")
   prev = pos
   if (sub is None or abs(float(sub) - fps) < 1e-6) and abs(pos * fps - round(pos * fps)) > 1e-4:
    warns.append(f"HB_KF_HANDLES: {tid}[{i}] sub-frame jitter {pos}")
   hs = kf.get("handles")
   if hs is not None:
    if not isinstance(hs, (list, tuple)) or len(hs) != 4 or not all(_FIN(h) for h in hs):
     errs.append(f"HB_KF_HANDLES: {tid}[{i}] invalid handles")
    elif not (0.0 <= float(hs[0]) <= 1.0 and 0.0 <= float(hs[2]) <= 1.0):
     errs.append(f"HB_KF_HANDLES: {tid}[{i}] X handle out of [0,1]")
   val = kf.get("value")
   if tt == "QuaternionSlerpTrack":
    if not isinstance(val, (list, tuple)) or len(val) != 4 or not all(_FIN(v) for v in val):
     errs.append(f"HB_KF_QUAT_OVERSHOOT: {tid}[{i}] bad quat")
    elif abs(math.sqrt(sum(float(v) ** 2 for v in val)) - 1.0) > 1e-3:
     errs.append(f"HB_KF_QUAT_OVERSHOOT: {tid}[{i}] non-unit quat")
   elif bnd and _FIN(val) and not (-1e-6 <= float(val) <= 1.0 + 1e-6):
    errs.append(f"HB_KF_QUAT_OVERSHOOT: {tid}[{i}] bounded value {val}")
  for i in range(len(kfs) - 1):
   a, b = kfs[i], kfs[i + 1]
   if not (isinstance(a, dict) and isinstance(b, dict)): continue
   va, vb, pa, pb = a.get("value"), b.get("value"), a.get("position"), b.get("position")
   conn = a.get("connectedRight", True) is not False and a.get("type") != "hold"
   if ((a.get("cut") or a.get("isCut")) or (_FIN(pa) and _FIN(pb) and float(pb) - float(pa) <= step + 1e-6 and va != vb and not tr.get("baked"))) and conn:
    errs.append(f"HB_KF_QUAT_OVERSHOOT: {tid}[{i}] cut needs connectedRight=false or hold")
   if tt == "QuaternionSlerpTrack":
    if isinstance(va, (list, tuple)) and isinstance(vb, (list, tuple)) and len(va) == 4 and len(vb) == 4:
     if sum(float(x) * float(y) for x, y in zip(va, vb)) < 0.0 and not (tr.get("shortestArc") or a.get("shortestArc")):
      warns.append(f"HB_KF_QUAT_OVERSHOOT: {tid}[{i}] antipodal flip")
   elif bnd and conn and _FIN(va) and _FIN(vb):
    hs = a.get("handles")
    if isinstance(hs, (list, tuple)) and len(hs) == 4 and all(_FIN(h) for h in hs):
     x1, y1, x2, y2 = (float(h) for h in hs)
     if 0.0 <= x1 <= 1.0 and 0.0 <= x2 <= 1.0 and any(y < 0.0 or y > 1.0 for y in (y1, y2)):
      if any(not (-1e-6 <= float(va) + (float(vb) - float(va)) * solve_unit_bezier(x1, y1, x2, y2, s / 32.0) <= 1.0 + 1e-6) for s in range(1, 32)):
       errs.append(f"HB_KF_QUAT_OVERSHOOT: {tid}[{i}] bounded overshoot")
 return {"status": "fail" if errs else "pass", "tracks_checked": len(tracks), "errors": errs, "warnings": warns}

def check_keyframe_file(path: str | Path, *, fps: float = 30.0, duration_s: float | None = None) -> dict[str, Any]:
 raw = Path(path).read_text(encoding="utf-8")
 return check_keyframe_curves(json.loads(raw), raw_text=raw, fps=fps, duration_s=duration_s)
