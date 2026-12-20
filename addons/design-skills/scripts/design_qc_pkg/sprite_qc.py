"""Zero-VRAM NumPy/Pillow sprite QC: chroma residue, pixel pitch, jitter, dHash."""
from __future__ import annotations
import math
from collections import Counter
from pathlib import Path
from typing import Any
KEY_RGB = ((255.0, 0.0, 255.0), (0.0, 255.0, 0.0))
def _libs() -> tuple[Any, Any]:
 try:
  import numpy as np  # type: ignore[import-not-found]
  from PIL import Image  # type: ignore[import-not-found]
 except ImportError as e:
  raise RuntimeError(f"sprite_qc needs numpy+Pillow: {e}") from e
 return np, Image
def _cbcr(rgb: Any) -> tuple[Any, Any]:
 r,g,b = rgb[...,0], rgb[...,1], rgb[...,2]
 return 128-0.168736*r-0.331264*g+0.5*b, 128+0.5*r-0.418688*g-0.081312*b
def ycbcr_chroma_residue(rgba: Any, *, max_dist: float = 55.0) -> float:
 np,_ = _libs()
 a = np.asarray(rgba, dtype=np.float32)
 m = a[...,3] > 16
 n = int(m.sum())
 if not n: return 0.0
 cb,cr = _cbcr(a[...,:3][m])
 hit = np.zeros(n, dtype=bool)
 for kr,kg,kb in KEY_RGB:
  kcb,kcr = 128-0.168736*kr-0.331264*kg+0.5*kb, 128+0.5*kr-0.418688*kg-0.081312*kb
  hit |= np.hypot(cb-kcb, cr-kcr) < max_dist
 return float(hit.sum())/n
def apparent_pixel_pitch(rgba: Any) -> tuple[int, float]:
 np,_ = _libs()
 a = np.asarray(rgba, dtype=np.uint8)
 if a.size == 0 or a.ndim < 3 or a.shape[1] == 0: return 1, 0.0
 q = (a[...,:3]//8).astype(np.int32)
 p = np.where(a[...,3]>16, (q[...,0]<<10)|(q[...,1]<<5)|q[...,2], -1)
 runs: Counter[int] = Counter()
 for row in p:
  cur,ln = int(row[0]), 0
  for v in row:
   iv = int(v)
   if iv == cur: ln += 1
   else:
    if cur >= 0 and ln: runs[ln] += 1
    cur,ln = iv, 1
  if cur >= 0 and ln: runs[ln] += 1
 if not runs: return 1, 0.0
 mp,mc = runs.most_common(1)[0]
 return int(mp), float(mc)/sum(runs.values())
def alpha_centroid_x(rgba: Any) -> float:
 np,_ = _libs()
 a = np.asarray(rgba, dtype=np.float64)[...,3]
 t = float(a.sum())
 return float((a.sum(axis=0)*np.arange(a.shape[1])).sum()/t) if t>0 else 0.0
def dhash_9x8(rgba: Any) -> int:
 np,Image = _libs()
 a = np.asarray(rgba, dtype=np.float32)
 al = a[...,3:4]/255.0
 c = np.clip(a[...,:3]*al+128*(1-al), 0, 255).astype(np.uint8)
 g = np.asarray(Image.fromarray(c,"RGB").convert("L").resize((9,8)), dtype=np.int16)
 bits = 0
 for row in g:
  for i in range(8): bits = (bits<<1)|int(row[i]>row[i+1])
 return bits
def dhash_similarity(h1: int, h2: int) -> float:
 return 1.0 - (h1^h2).bit_count()/64.0
def check_sprite_frames(frames: list[Any], *, max_residue: float = 0.025, min_mode_share: float = 0.50, min_dhash: float = 0.55, max_jitter_x: float | None = None) -> dict[str, Any]:
 if not frames: raise ValueError("no sprite frames")
 res,pts,shr,cx,hs,probs = [],[],[],[],[],[]
 for i,f in enumerate(frames):
  r = ycbcr_chroma_residue(f); pt,sh = apparent_pixel_pitch(f)
  res.append(round(r,4)); pts.append(pt); shr.append(round(sh,4)); cx.append(round(alpha_centroid_x(f),3)); hs.append(dhash_9x8(f))
  if r > max_residue: probs.append(f"frame {i}: chroma residue {r:.3f}>{max_residue:.3f}")
  if sh < min_mode_share: probs.append(f"frame {i}: pitch mode_share {sh:.3f}<{min_mode_share:.3f}")
 if len(pts)>=2 and min(pts)>0 and max(pts)/min(pts)>=1.8: probs.append(f"pitch wobble: {pts}")
 mx = sum(cx)/len(cx)
 jx = math.sqrt(sum((x-mx)**2 for x in cx)/len(cx))
 if max_jitter_x is not None and jx > max_jitter_x: probs.append(f"jitter sigma_x {jx:.3f}>{max_jitter_x:.3f}")
 ms = min((dhash_similarity(hs[0],h) for h in hs[1:]), default=1.0)
 if len(hs)>=2 and ms < min_dhash: probs.append(f"dHash {ms:.3f}<{min_dhash:.3f}")
 return {"status":"fail" if probs else "pass","frames":len(frames),"residues":res,"pitches":pts,"mode_shares":shr,"centroid_jitter_x":round(jx,3),"min_dhash_similarity":round(ms,4),"problems":probs}
def check_sprite_paths(paths: list[str], *, frame_width: int | None = None, **kw: Any) -> dict[str, Any]:
 _,Image = _libs()
 fs: list[Any] = []
 for raw in paths:
  with Image.open(Path(raw)) as _opened:
   im = _opened.convert("RGBA")
  if frame_width and im.width > frame_width:
   fs.extend(im.crop((x,0,x+frame_width,im.height)) for x in range(0,im.width-frame_width+1,frame_width))
  else: fs.append(im)
 return check_sprite_frames(fs, **kw)
