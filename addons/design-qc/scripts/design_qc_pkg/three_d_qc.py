"""Clean-room 0 MiB VRAM 3D mesh/GLB/STL and 3DGS splat QC (Python stdlib only)."""
from __future__ import annotations
import base64, gzip, json, math, re, struct, zlib
from collections import Counter
from pathlib import Path
from typing import Any

PROFILES_3D = {
 "web_hero": {"max_tris": 100_000, "max_draws": 16, "max_tex": 2048, "max_mib": 10.0, "watertight": False},
 "remotion_insert": {"max_tris": 250_000, "max_draws": 32, "max_tex": 4096, "max_mib": 25.0, "watertight": False},
 "mobile_ar": {"max_tris": 50_000, "max_draws": 8, "max_tex": 2048, "max_mib": 5.0, "watertight": False},
 "cad_solid": {"max_tris": 500_000, "max_draws": 64, "max_tex": 4096, "max_mib": 50.0, "watertight": True},
}
HOST_MAX_VRAM_MIB, CHUNK_ROWS = 4740.0, 65_536
_COMP = {5120: ("b", 1, 127.0), 5121: ("B", 1, 255.0), 5122: ("h", 2, 32767.0), 5123: ("H", 2, 65535.0), 5125: ("I", 4, 4294967295.0), 5126: ("f", 4, 1.0)}
_TN = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
_DENY = ("graphdeco-inria", "diff-gaussian-rasterization", "diffoctreerast", "trellis", "flexicubes", "instantmesh", "hunyuan3d", "cc-by-nc")
_PT = {"char": "b", "int8": "b", "uchar": "B", "uint8": "B", "short": "h", "int16": "h", "ushort": "H", "uint16": "H", "int": "i", "int32": "i", "uint": "I", "uint32": "I", "float": "f", "float32": "f", "double": "d", "float64": "d"}
_det3 = lambda m: m[0]*(m[4]*m[8]-m[5]*m[7]) - m[1]*(m[3]*m[8]-m[5]*m[6]) + m[2]*(m[3]*m[7]-m[4]*m[6])
_mul3 = lambda a, b: [sum(a[r*3+k]*b[k*3+c] for k in range(3)) for r in range(3) for c in range(3)]
_fin = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))

def _nlin3(n: dict[str, Any]) -> tuple[list[float], bool]:
 idm = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
 if "matrix" in n:
  m = n["matrix"]
  return ([m[0], m[4], m[8], m[1], m[5], m[9], m[2], m[6], m[10]], True) if isinstance(m, list) and len(m) == 16 and all(_fin(v) for v in m) else (idm, False)
 t, r, s = n.get("translation", [0, 0, 0]), n.get("rotation", [0, 0, 0, 1]), n.get("scale", [1, 1, 1])
 if any(not isinstance(v, list) or len(v) != k or not all(_fin(x) for x in v) for v, k in ((t, 3), (r, 4), (s, 3))):
  return idm, False
 x, y, z, w = r
 rm = [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w), 2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w), 2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]
 return [rm[c+ri*3]*s[c] for ri in range(3) for c in range(3)], True

def _img_dims(raw: bytes) -> tuple[int, int] | None:
 if raw[:8] == b"\x89PNG\r\n\x1a\n" and len(raw) >= 24: return struct.unpack(">II", raw[16:24])
 if raw[:12] == b"\xabKTX 20\xbb\r\n\x1a\n" and len(raw) >= 28: return struct.unpack("<II", raw[20:28])
 if raw[:2] == b"\xff\xd8":
  i = 2
  while i + 9 < len(raw) and raw[i] == 0xFF:
   m = raw[i + 1]
   if m in (0xC0, 0xC1, 0xC2, 0xC3): return struct.unpack(">HH", raw[i+5:i+9])[::-1]
   if m in (0xD9, 0xDA) or i + 4 > len(raw): break
   i += 2 + struct.unpack(">H", raw[i+2:i+4])[0]
 if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" and len(raw) >= 30:
  if raw[12:16] == b"VP8X": return 1+int.from_bytes(raw[24:27],"little"), 1+int.from_bytes(raw[27:30],"little")
  if raw[12:16] == b"VP8 ": w, h = struct.unpack("<HH", raw[26:30]); return w & 0x3FFF, h & 0x3FFF
 return None

def _res_uri(u: str, root: Path, lbl: str, errs: list[str]) -> bytes | None:
 if u.startswith("data:"):
  _, _, pay = u.partition(",")
  return base64.b64decode(pay) if ";base64," in u else pay.encode("utf-8")
 if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", u) or u.startswith("//") or Path(u).is_absolute() or ".." in Path(u).parts:
  errs.append(f"HB_3D_URI: unsafe {lbl} {u!r}"); return None
 c = root / u
 if c.is_symlink() or not c.resolve().is_relative_to(root) or not c.is_file():
  errs.append(f"HB_3D_URI: escaped/missing {lbl} {u!r}"); return None
 return c.read_bytes()

def _acc(gltf: dict[str, Any], bufs: list[bytes], idx: int) -> list[tuple[float, ...]]:
 a = gltf["accessors"][idx]
 bv = gltf["bufferViews"][a["bufferView"]]
 raw, (fmt, sz, sc), nc = bufs[bv["buffer"]], _COMP[a["componentType"]], _TN[a["type"]]
 st, off, norm = bv.get("byteStride") or (sz * nc), bv.get("byteOffset", 0) + a.get("byteOffset", 0), bool(a.get("normalized"))
 return [tuple(max(v/sc,-1.0) for v in vs) if norm and fmt!="f" else vs for i in range(a["count"]) for vs in [struct.unpack_from("<"+fmt*nc, raw, off+i*st)]]

def _audit(verts: list[tuple[float, float, float]], tris: list[tuple[int, int, int]], errs: list[str], wt: bool) -> None:
 if any(not all(math.isfinite(c) for c in v) for v in verts): errs.append("HB_3D_NAN_GEOM: non-finite vertex"); return
 if not verts: return
 xs, ys, zs = [v[0] for v in verts], [v[1] for v in verts], [v[2] for v in verts]
 mn, mx = (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
 ext = max(mx[k] - mn[k] for k in range(3))
 ctr = [0.5*(mn[k]+mx[k]) for k in range(3)]
 if ext < 0.001 or ext > 500.0 or math.sqrt(sum(c*c for c in ctr))/ext > 2.5:
  errs.append(f"HB_3D_BOUNDS: ext={ext:.4f} ctr={ctr}")
 wmap: dict[tuple[int, int, int], int] = {}
 wid = [wmap.setdefault((round(v[0]*1e5), round(v[1]*1e5), round(v[2]*1e5)), len(wmap)) for v in verts]
 d_e, u_e, deg, slv = Counter(), Counter(), 0, 0
 for i0, i1, i2 in tris:
  u0, u1, u2 = wid[i0], wid[i1], wid[i2]
  if u0 == u1 or u1 == u2 or u2 == u0: deg += 1; continue
  p0, p1, p2 = verts[i0], verts[i1], verts[i2]
  e0, e1, e2 = [p1[k]-p0[k] for k in range(3)], [p2[k]-p0[k] for k in range(3)], [p2[k]-p1[k] for k in range(3)]
  a2 = math.sqrt((e0[1]*e1[2]-e0[2]*e1[1])**2 + (e0[2]*e1[0]-e0[0]*e1[2])**2 + (e0[0]*e1[1]-e0[1]*e1[0])**2)
  if a2 < 1e-12: deg += 1
  elif max(sum(d*d for d in e) for e in (e0, e1, e2)) / a2 > 250.0: slv += 1
  for a, b in ((u0, u1), (u1, u2), (u2, u0)):
   d_e[(a, b)] += 1; u_e[(a, b) if a < b else (b, a)] += 1
 wnd, nm, op = sum(c-1 for c in d_e.values() if c > 1), sum(1 for c in u_e.values() if c > 2), sum(1 for c in u_e.values() if c == 1)
 if deg or slv or wnd or nm or (wt and op):
  errs.append(f"HB_3D_TOPOLOGY: deg={deg} slv={slv} wnd={wnd} nm={nm} open={op}")

def mesh_glb_qc(path: str | Path, *, profile: str = "web_hero") -> dict[str, Any]:
 """Validate .glb, .gltf, or binary .stl against 10 zero-VRAM 3D gates."""
 if profile not in PROFILES_3D: raise ValueError(f"unknown profile {profile!r}")
 p, prof = Path(path), PROFILES_3D[profile]
 raw = p.read_bytes()
 mib, errs, ext = len(raw) / 1048576.0, [], p.suffix.lower()
 if ext == ".stl":
  nt = struct.unpack_from("<I", raw, 80)[0] if len(raw) >= 84 else -1
  if nt < 0 or 84 + 50 * nt != len(raw): return {"status": "fail", "errors": ["HB_3D_CONTAINER: bad binary STL"]}
  vs, ts = [], []
  for i in range(nt):
   v = struct.unpack_from("<9f", raw, 96 + i * 50)
   vs.extend((v[0:3], v[3:6], v[6:9])); ts.append((i*3, i*3+1, i*3+2))
  _audit(vs, ts, errs, prof["watertight"])
  if nt > prof["max_tris"] or mib > prof["max_mib"]: errs.append(f"HB_3D_BUDGET: tris={nt} mib={mib:.2f}")
  return {"status": "fail" if errs else "pass", "profile": profile, "tris": nt, "draws": 1, "size_mib": round(mib, 4), "errors": errs}
 bchk = b""
 if ext == ".glb":
  if len(raw) < 12: return {"status": "fail", "errors": ["HB_3D_CONTAINER: truncated GLB"]}
  mg, ver, tot = struct.unpack_from("<III", raw, 0)
  if mg != 0x46546C67 or ver != 2 or tot != len(raw): return {"status": "fail", "errors": ["HB_3D_CONTAINER: bad GLB header"]}
  off, ch = 12, []
  while off + 8 <= tot:
   cl, ct = struct.unpack_from("<II", raw, off)
   if cl % 4 or off + 8 + cl > tot: return {"status": "fail", "errors": ["HB_3D_CONTAINER: bad GLB chunk"]}
   ch.append((ct, raw[off+8:off+8+cl])); off += 8 + cl
  if off != tot or not ch or ch[0][0] != 0x4E4F534A: return {"status": "fail", "errors": ["HB_3D_CONTAINER: missing JSON chunk"]}
  if len(ch) > 1 and ch[1][0] == 0x004E4942: bchk = ch[1][1]
  gltf = json.loads(ch[0][1].rstrip(b" \x00").decode("utf-8"))
 elif ext == ".gltf": gltf = json.loads(raw.decode("utf-8"))
 else: return {"status": "fail", "errors": [f"HB_3D_CONTAINER: bad ext {ext!r}"]}
 root = p.parent.resolve()
 bufs = [(_res_uri(b["uri"], root, f"buf[{i}]", errs) or b"") if "uri" in b else (bchk if i == 0 and bchk else (errs.append(f"HB_3D_CONTAINER: missing buf[{i}]") or b"")) for i, b in enumerate(gltf.get("buffers", []))]
 nodes, vis = gltf.get("nodes", []), set()
 def _walk(nid: int, pm: list[float]) -> None:
  if nid in vis: errs.append(f"HB_3D_SCENE_DAG: cycle {nid}"); return
  vis.add(nid); lm, ok = _nlin3(nodes[nid])
  if not ok: errs.append(f"HB_3D_SCENE_DAG: bad TRS {nid}")
  wm = _mul3(pm, lm)
  if _det3(wm) < -1e-9: errs.append(f"HB_3D_NEG_SCALE: neg det {nid}")
  for ch in nodes[nid].get("children", []):
   if isinstance(ch, int) and 0 <= ch < len(nodes): _walk(ch, wm)
  vis.remove(nid)
 scs = gltf.get("scenes", [])
 for nid in (scs[gltf.get("scene", 0)].get("nodes", []) if scs else range(len(nodes))):
  if isinstance(nid, int) and 0 <= nid < len(nodes): _walk(nid, [1,0,0,0,1,0,0,0,1])
 max_tex = 0
 for i, im in enumerate(gltf.get("images", [])):
  ib = _res_uri(im["uri"], root, f"img[{i}]", errs) if "uri" in im else (lambda bv: bufs[bv["buffer"]][bv.get("byteOffset",0):bv.get("byteOffset",0)+bv["byteLength"]])(gltf["bufferViews"][im["bufferView"]]) if "bufferView" in im else None
  if ib and (dm := _img_dims(ib)): max_tex = max(max_tex, dm[0], dm[1])
 mats, texs, av, at, dr, tt = gltf.get("materials", []), gltf.get("textures", []), [], [], 0, 0
 for m in gltf.get("meshes", []):
  for pr in m.get("primitives", []):
   dr += 1; attrs = pr.get("attributes", {})
   if "POSITION" not in attrs: continue
   pos = _acc(gltf, bufs, attrs["POSITION"]); vb = len(av); av.extend(pos)
   if "NORMAL" in attrs and any(not all(math.isfinite(c) for c in n) or abs(math.sqrt(sum(c*c for c in n))-1.0)>0.02 for n in _acc(gltf, bufs, attrs["NORMAL"])):
    errs.append("HB_3D_NORMALS: bad normal")
   if "material" in pr and 0 <= pr["material"] < len(mats):
    mt = mats[pr["material"]]; pbr = mt.get("pbrMetallicRoughness", {})
    for fk in ("metallicFactor", "roughnessFactor"):
     if fk in pbr and not (0.0 <= float(pbr[fk]) <= 1.0): errs.append(f"HB_3D_UV_PBR: {fk}={pbr[fk]}")
    for ti in [x for x in (pbr.get("baseColorTexture"), pbr.get("metallicRoughnessTexture"), mt.get("normalTexture"), mt.get("occlusionTexture"), mt.get("emissiveTexture")) if isinstance(x, dict)]:
     tk = f"TEXCOORD_{ti.get('texCoord', 0)}"
     if tk not in attrs: errs.append(f"HB_3D_UV_PBR: missing {tk}")
     elif any(not all(math.isfinite(c) for c in uv) for uv in _acc(gltf, bufs, attrs[tk])): errs.append(f"HB_3D_UV_PBR: non-finite {tk}")
     if "index" in ti and 0 <= ti["index"] < len(texs) and texs[ti["index"]].get("source") is None: errs.append("HB_3D_UV_PBR: texture missing source")
   if pr.get("mode", 4) == 4:
    ix = [int(x[0]) for x in _acc(gltf, bufs, pr["indices"])] if "indices" in pr else list(range(len(pos)))
    for k in range(0, len(ix)-2, 3): at.append((vb+ix[k], vb+ix[k+1], vb+ix[k+2])); tt += 1
 _audit(av, at, errs, prof["watertight"])
 if tt > prof["max_tris"] or dr > prof["max_draws"] or mib > prof["max_mib"] or max_tex > prof["max_tex"]:
  errs.append(f"HB_3D_BUDGET: tris={tt}/{prof['max_tris']} draws={dr}/{prof['max_draws']} tex={max_tex}/{prof['max_tex']} mib={mib:.2f}/{prof['max_mib']}")
 return {"status": "fail" if errs else "pass", "profile": profile, "tris": tt, "draws": dr, "max_tex": max_tex, "size_mib": round(mib, 4), "errors": errs}

def _flat_str(o: Any) -> list[str]:
 return [o.lower()] if isinstance(o, str) else ([s for k, v in o.items() for s in (str(k).lower(), *_flat_str(v))] if isinstance(o, dict) else ([s for x in o for s in _flat_str(x)] if isinstance(o, list) else []))
_med = lambda v: (lambda s: s[len(s)//2] if len(s)%2 else 0.5*(s[len(s)//2-1]+s[len(s)//2]))(sorted(v))

def _splat_chunks(p: Path, errs: list[str]):
 ext = p.suffix.lower()
 if ext == ".splat":
  sz = p.stat().st_size
  if sz == 0 or sz % 32: errs.append("HB_SPLAT_HEADER: bad .splat size"); return 0, 64, iter(())
  def _g():
   with p.open("rb") as f:
    while ch := f.read(CHUNK_ROWS * 32):
     yield [(px, py, pz, ((q0-128)/128.0, (q1-128)/128.0, (q2-128)/128.0, (q3-128)/128.0), max(s0,s1,s2)/max(min(s0,s1,s2),1e-12) if all(math.isfinite(x) for x in (s0,s1,s2)) else math.inf, a < 1) for px,py,pz,s0,s1,s2,_r,_g,_b,a,q0,q1,q2,q3 in struct.iter_unpack("<6f8B", ch)]
  return sz // 32, 64, _g()
 if ext == ".ply":
  with p.open("rb") as f:
   hdr: list[str] = []
   while len(hdr) < 256:
    ln = f.readline().decode("ascii", errors="replace").strip()
    hdr.append(ln)
    if ln == "end_header" or not ln: break
   doff = f.tell()
  if "format binary_little_endian 1.0" not in hdr or "end_header" not in hdr: errs.append("HB_SPLAT_HEADER: bad PLY header"); return 0, 248, iter(())
  n, props, iv = 0, [], False
  for ln in hdr:
   if ln.startswith("element "): ps = ln.split(); iv = ps[1] == "vertex"; n = int(ps[2]) if iv else n
   elif iv and ln.startswith("property "): _, pt, pn = ln.split()[:3]; props.append((pn, _PT.get(pt, "f")))
  req = ("x","y","z","opacity","scale_0","scale_1","scale_2","rot_0","rot_1","rot_2","rot_3")
  pns = [x[0] for x in props]
  if n <= 0 or any(r not in pns for r in req): errs.append("HB_SPLAT_HEADER: missing 3DGS PLY props"); return 0, 248, iter(())
  fmt = "<" + "".join(x[1] for x in props); rsz = struct.calcsize(fmt)
  if p.stat().st_size - doff != n * rsz: errs.append("HB_SPLAT_HEADER: truncated PLY"); return 0, 248, iter(())
  ix = {k: pns.index(k) for k in req}
  def _g():
   with p.open("rb") as f:
    f.seek(doff)
    while ch := f.read(CHUNK_ROWS * rsz):
     yield [(r[ix["x"]], r[ix["y"]], r[ix["z"]], (r[ix["rot_0"]], r[ix["rot_1"]], r[ix["rot_2"]], r[ix["rot_3"]]), math.exp(min(max(r[ix["scale_0"]],r[ix["scale_1"]],r[ix["scale_2"]])-min(r[ix["scale_0"]],r[ix["scale_1"]],r[ix["scale_2"]]),50.0)) if all(math.isfinite(r[ix[k]]) for k in ("scale_0","scale_1","scale_2")) else math.inf, (1.0/(1.0+math.exp(-max(-50.0,min(50.0,r[ix["opacity"]])))))<(1.0/255.0) if math.isfinite(r[ix["opacity"]]) else True) for r in struct.iter_unpack(fmt, ch)]
  return n, max(64, rsz), _g()
 if ext == ".spz":
  try:
   with gzip.GzipFile(p, "rb") as gz: raw = gz.read()
  except (OSError, EOFError, zlib.error): errs.append("HB_SPLAT_HEADER: invalid SPZ gzip"); return 0, 64, iter(())
  if len(raw) < 16: errs.append("HB_SPLAT_HEADER: truncated SPZ"); return 0, 64, iter(())
  mg, ver, n, shd, fb, _fl, _rs = struct.unpack_from("<III4B", raw, 0)
  rb_n, sdim = (4 if ver == 3 else 3), (0, 3, 8, 15)[min(shd, 3)] * 3
  if mg != 0x5053474E or ver not in (2, 3) or n == 0 or len(raw) < 16 + n * (16 + rb_n + sdim):
   errs.append("HB_SPLAT_HEADER: invalid SPZ"); return 0, 64, iter(())
  inv, op, oa = 1.0 / (1 << fb), 16, 16 + 9 * n
  os, orot = oa + 4 * n, oa + 7 * n
  def _g():
   for st in range(0, n, CHUNK_ROWS):
    rows = []
    for i in range(st, min(n, st + CHUNK_ROWS)):
     pb, rb = raw[op+i*9:op+i*9+9], raw[orot+i*rb_n:orot+i*rb_n+rb_n]
     px, py, pz = (int.from_bytes(pb[k:k+3], "little", signed=True) * inv for k in (0, 3, 6))
     sc = [raw[os+i*3+k]/16.0 - 10.0 for k in range(3)]
     if rb_n == 4:
      cp = int.from_bytes(rb, "little"); il, rem, qs = cp >> 30, cp, [0.0]*4
      for k in range(4):
       if k != il: mgv = (rem & 0x1FF)/511.0*0.7071067811865476; qs[k] = -mgv if (rem & 0x200) else mgv; rem >>= 10
      qs[il] = math.sqrt(max(0.0, 1.0 - sum(v*v for v in qs))); q = tuple(qs)
     else:
      qx, qy, qz = (rb[k]/127.5 - 1.0 for k in range(3)); q = (qx, qy, qz, math.sqrt(max(0.0, 1.0 - min(1.0, qx*qx+qy*qy+qz*qz))))
     rows.append((px, py, pz, q, math.exp(min(max(sc)-min(sc), 50.0)), raw[oa+i] < 1))
    yield rows
  return n, 64 + sdim, _g()
 errs.append(f"HB_SPLAT_HEADER: bad ext {ext!r}"); return 0, 64, iter(())

def splat_qc(path: str | Path, provenance_json: str | Path, *, width: int = 1920, height: int = 1080) -> dict[str, Any]:
 """Validate 3DGS .ply/.splat/.spz in 65,536-row streaming chunks across 7 gates."""
 errs: list[str] = []
 flat = " ".join(_flat_str(json.loads(Path(provenance_json).read_text(encoding="utf-8"))))
 for tok in _DENY:
  if tok in flat: errs.append(f"HB_SPLAT_SPDX: blocked {tok!r}"); break
 n, bps, chunks = _splat_chunks(Path(path), errs)
 aniso = dead = nanq = seen = 0
 xs, ys, zs, stride = [], [], [], max(1, n // CHUNK_ROWS)
 for ch in chunks:
  for px, py, pz, q, an, dd in ch:
   if not (math.isfinite(px) and math.isfinite(py) and math.isfinite(pz) and all(math.isfinite(v) for v in q)) or math.sqrt(sum(v*v for v in q)) < 1e-6: nanq += 1
   aniso += an > 100.0; dead += bool(dd)
   if seen % stride == 0 and len(xs) < CHUNK_ROWS and all(math.isfinite(v) for v in (px, py, pz)): xs.append(px); ys.append(py); zs.append(pz)
   seen += 1
 if nanq: errs.append(f"HB_SPLAT_NAN_QUAT: {nanq} invalid")
 if n and aniso / n > 0.02: errs.append(f"HB_SPLAT_ANISOTROPY: {aniso}/{n}")
 if n and dead / n > 0.15: errs.append(f"HB_SPLAT_DEAD_ALPHA: {dead}/{n}")
 ffrac = 0.0
 if xs:
  cx, cy, cz = _med(xs), _med(ys), _med(zs)
  ds = [math.sqrt((x-cx)**2 + (y-cy)**2 + (z-cz)**2) for x, y, z in zip(xs, ys, zs)]
  mad = _med(ds)
  if mad > 0.0 and (ffrac := sum(d > 6.0 * mad for d in ds) / len(ds)) > 0.015: errs.append(f"HB_SPLAT_FLOATERS: {ffrac:.4f}")
 vmib, pmib = (n*bps + width*height*64)/1048576.0, (n*0.85*36 + width*height*32)/1048576.0
 if vmib > HOST_MAX_VRAM_MIB: errs.append(f"HB_SPLAT_VRAM: {vmib:.1f} > {HOST_MAX_VRAM_MIB}")
 return {"status": "fail" if errs else "pass", "splats": n, "estimated_vram_mib": round(vmib, 2), "fp16_sh0_pruned_vram_mib": round(pmib, 2), "anisotropy_ratio": round(aniso/n, 4) if n else 0.0, "dead_alpha_ratio": round(dead/n, 4) if n else 0.0, "floater_ratio": round(ffrac, 4), "errors": errs}
