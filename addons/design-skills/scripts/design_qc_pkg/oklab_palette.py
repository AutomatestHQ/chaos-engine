"""D65 Oklab & CIE Delta-E 2000 drift verifier (stdlib + optional NumPy)."""
from __future__ import annotations
import math, re
from typing import Any
try:
 import numpy as np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
 np = None
_SRGB_XYZ = ((0.4124564,0.3575761,0.1804375),(0.2126729,0.7151522,0.0721750),(0.0193339,0.1191920,0.9503041))
_XYZ_LMS = ((0.8189330101,0.3618667424,-0.1288597137),(0.0329845436,0.9293118715,0.0361456387),(0.0482003018,0.2643662691,0.6338517070))
_LMS_OK = ((0.2104542553,0.7936177850,-0.0040720468),(1.9779984951,-2.4285922050,0.4505937099),(0.0259040371,0.7827717662,-0.8086757660))
_D65 = (0.95047, 1.0, 1.08883)
def _mv(m: tuple[tuple[float, ...], ...], v: tuple[float, float, float]) -> tuple[float, float, float]:
 return tuple(r[0]*v[0]+r[1]*v[1]+r[2]*v[2] for r in m)  # type: ignore[return-value]
def hex_to_srgb(v: str) -> tuple[float, float, float]:
 t = v.strip().lstrip("#")
 t = "".join(c*2 for c in t) if len(t) == 3 else t
 if not re.fullmatch(r"[0-9a-fA-F]{6}", t): raise ValueError(f"invalid hex: {v}")
 return (int(t[0:2],16)/255, int(t[2:4],16)/255, int(t[4:6],16)/255)
def srgb_to_xyz(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
 return _mv(_SRGB_XYZ, tuple(c/12.92 if c<=0.04045 else ((c+0.055)/1.055)**2.4 for c in rgb))  # type: ignore[arg-type]
def srgb_to_oklab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
 return _mv(_LMS_OK, tuple(math.copysign(abs(x)**(1/3), x) for x in _mv(_XYZ_LMS, srgb_to_xyz(rgb))))  # type: ignore[arg-type]
def srgb_to_cielab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
 xyz = srgb_to_xyz(rgb)
 f = [t**(1/3) if t>216/24389 else (24389/27*t+16)/116 for t in (xyz[i]/_D65[i] for i in range(3))]
 return (116*f[1]-16, 500*(f[0]-f[1]), 200*(f[1]-f[2]))
def batch_srgb_to_oklab(arr: Any) -> Any:
 if np is None: return [srgb_to_oklab(tuple(float(x) for x in r)) for r in arr]
 a = np.asarray(arr, dtype=np.float64)
 lin = np.where(a<=0.04045, a/12.92, ((a+0.055)/1.055)**2.4)
 return np.cbrt((lin @ np.asarray(_SRGB_XYZ).T) @ np.asarray(_XYZ_LMS).T) @ np.asarray(_LMS_OK).T
def delta_e_2000(lab1: tuple[float, float, float], lab2: tuple[float, float, float]) -> float:
 l1,a1,b1 = lab1; l2,a2,b2 = lab2
 cb7 = ((math.hypot(a1,b1)+math.hypot(a2,b2))*0.5)**7
 g = 0.5*(1-math.sqrt(cb7/(cb7+25**7)))
 a1p,a2p = (1+g)*a1, (1+g)*a2
 c1p,c2p = math.hypot(a1p,b1), math.hypot(a2p,b2)
 h1p = math.degrees(math.atan2(b1,a1p))%360 if (a1p or b1) else 0.0
 h2p = math.degrees(math.atan2(b2,a2p))%360 if (a2p or b2) else 0.0
 if c1p*c2p == 0: dhp, hbp = 0.0, h1p+h2p
 else:
  dh = h2p-h1p
  dhp = dh-360 if dh>180 else (dh+360 if dh<-180 else dh)
  hbp = (h1p+h2p)/2 if abs(dh)<=180 else ((h1p+h2p+360)/2 if h1p+h2p<360 else (h1p+h2p-360)/2)
 dhp_cap = 2*math.sqrt(c1p*c2p)*math.sin(math.radians(dhp/2))
 lbp,cbp = (l1+l2)/2, (c1p+c2p)/2
 r = math.radians
 t = 1-0.17*math.cos(r(hbp-30))+0.24*math.cos(r(2*hbp))+0.32*math.cos(r(3*hbp+6))-0.20*math.cos(r(4*hbp-63))
 c7 = cbp**7
 rt = -math.sin(r(60*math.exp(-(((hbp-275)/25)**2))))*2*math.sqrt(c7/(c7+25**7))
 tl = (l2-l1)/(1+0.015*(lbp-50)**2/math.sqrt(20+(lbp-50)**2))
 tc, th = (c2p-c1p)/(1+0.045*cbp), dhp_cap/(1+0.015*cbp*t)
 return math.sqrt(max(0.0, tl*tl+tc*tc+th*th+rt*tc*th))
def bisquare_weights(stops: int = 9) -> list[float]:
 if stops < 2: return [1.0]
 raw = [(1-(-1+2*i/(stops-1))**2)**2 for i in range(stops)]
 s = sum(raw) or 1.0
 return [round(v/s, 6) for v in raw]
def check_palette(data: dict[str, Any], *, max_delta: float = 2.0) -> dict[str, Any]:
 exp, act = data.get("expected") or {}, data.get("actual") or {}
 missing = [k for k in exp if k not in act]
 if missing: raise ValueError(f"missing actual palette keys: {missing}")
 pairs = list(data.get("pairs") or [{"name": k, "expected": v, "actual": act[k]} for k, v in exp.items()])
 if not pairs: raise ValueError("palette JSON needs pairs or expected+actual")
 rows, probs = [], []
 for it in pairs:
  er, ar = hex_to_srgb(str(it["expected"])), hex_to_srgb(str(it["actual"]))
  de = delta_e_2000(srgb_to_cielab(er), srgb_to_cielab(ar))
  lim = float(it.get("max_delta", max_delta))
  ok = de <= lim
  if not ok: probs.append(f"{it.get('name','?')}: delta_e00={de:.2f}>{lim:.2f}")
  rows.append({"name": str(it.get("name","?")), "expected": it["expected"], "actual": it["actual"], "delta_e00": round(de,3), "oklab_dist": round(math.dist(srgb_to_oklab(er), srgb_to_oklab(ar)),4), "max_delta": lim, "ok": ok})
 return {"status": "fail" if probs else "pass", "max_delta": max_delta, "backend": "numpy" if np is not None else "stdlib", "results": rows, "problems": probs}
