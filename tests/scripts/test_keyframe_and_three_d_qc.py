"""Unit tests for keyframe_qc.py (#1167) and three_d_qc.py (#1166)."""
from __future__ import annotations
import gzip, importlib.util, json, re, struct, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DS = ROOT / "addons" / "design-skills" / "scripts"
PKG = DS / "design_qc_pkg"

def _load(path: Path, name: str):
 spec = importlib.util.spec_from_file_location(name, path)
 assert spec and spec.loader
 mod = importlib.util.module_from_spec(spec); sys.modules[name] = mod; spec.loader.exec_module(mod)
 return mod

def _cli(*args: str) -> tuple[int, dict]:
 p = subprocess.run([sys.executable, str(DS / "design_qc.py"), *args], capture_output=True, text=True, check=False)
 return p.returncode, json.loads(p.stdout)

def _cube():
 pts = [(-0.5,-0.5,-0.5),(0.5,-0.5,-0.5),(0.5,0.5,-0.5),(-0.5,0.5,-0.5),(-0.5,-0.5,0.5),(0.5,-0.5,0.5),(0.5,0.5,0.5),(-0.5,0.5,0.5)]
 tris = [(0,2,1),(0,3,2),(4,5,6),(4,6,7),(0,1,5),(0,5,4),(1,2,6),(1,6,5),(2,3,7),(2,7,6),(3,0,4),(3,4,7)]
 return pts, tris

def _build_glb(*, normal=(0.0,0.0,1.0), scale=(1.0,1.0,1.0), rough=0.5, drop_uv=False, open_face=False) -> bytes:
 pts, tris = _cube()
 if open_face: tris = tris[:-2]
 vbuf = b"".join(struct.pack("<8f", *p, *normal, 0.5, 0.5) for p in pts)
 ibuf = b"".join(struct.pack("<3H", *t) for t in tris)
 png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II5B", 4, 4, 8, 6, 0, 0, 0) + b"\x00"*4
 buf = vbuf + ibuf + png
 attrs = {"POSITION": 0, "NORMAL": 1, **({} if drop_uv else {"TEXCOORD_0": 2})}
 gltf = {
  "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "scale": list(scale)}],
  "meshes": [{"primitives": [{"attributes": attrs, "indices": 3, "material": 0}]}],
  "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.2, "roughnessFactor": rough}}],
  "textures": [{"source": 0}], "images": [{"bufferView": 2, "mimeType": "image/png"}], "buffers": [{"byteLength": len(buf)}],
  "bufferViews": [{"buffer":0,"byteOffset":0,"byteLength":len(vbuf),"byteStride":32},{"buffer":0,"byteOffset":len(vbuf),"byteLength":len(ibuf)},{"buffer":0,"byteOffset":len(vbuf)+len(ibuf),"byteLength":len(png)}],
  "accessors": [{"bufferView":0,"byteOffset":0,"componentType":5126,"count":8,"type":"VEC3"},{"bufferView":0,"byteOffset":12,"componentType":5126,"count":8,"type":"VEC3"},{"bufferView":0,"byteOffset":24,"componentType":5126,"count":8,"type":"VEC2"},{"bufferView":1,"byteOffset":0,"componentType":5123,"count":len(tris)*3,"type":"SCALAR"}],
 }
 j = json.dumps(gltf, separators=(",", ":")).encode("utf-8"); j += b" "*((4-len(j)%4)%4)
 b = buf + b"\x00"*((4-len(buf)%4)%4)
 return struct.pack("<III", 0x46546C67, 2, 12+8+len(j)+8+len(b)) + struct.pack("<II", len(j), 0x4E4F534A) + j + struct.pack("<II", len(b), 0x004E4942) + b

class KeyframeCurveQCTests(unittest.TestCase):
 def test_valid_clean_and_theatre_040_pass(self) -> None:
  kf = _load(PKG / "keyframe_qc.py", "t_kf_qc")
  self.assertAlmostEqual(kf.solve_unit_bezier(0.25, 0.1, 0.25, 1.0, 0.0), 0.0)
  self.assertAlmostEqual(kf.solve_unit_bezier(0.25, 0.1, 0.25, 1.0, 1.0), 1.0)
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   (d/"c.json").write_text(json.dumps({"schema":"ChaosCurveTrack/v1","tracks":[{"property":"opacity","keyframes":[{"position":0,"value":0,"handles":[0.2,0,0.8,1]},{"position":1,"value":1,"type":"hold"},{"position":1+1/30,"value":0}]},{"property":"cam.rot","trackType":"QuaternionSlerpTrack","shortestArc":True,"keyframes":[{"position":0,"value":[0,0,0,1]},{"position":1,"value":[0,0,0,-1]}]}]}), encoding="utf-8")
   rc, out = _cli("keyframe-curve-qc", str(d/"c.json"), "--fps", "30", "--duration-s", "2")
   self.assertEqual(rc, 0, out); self.assertEqual(out["warnings"], [])
   (d/"t.json").write_text(json.dumps({"definitionVersion":"0.4.0","revisionHistory":["r1"],"sheetsById":{"S":{"sequence":{"subUnitsPerUnit":30,"tracksByObject":{"O":{"trackData":{"x":{"type":"BasicKeyframedTrack","keyframes":[{"position":0,"value":0},{"position":1,"value":10}]}}}}}}}}), encoding="utf-8")
   rc2, out2 = _cli("keyframe-curve-qc", str(d/"t.json"), "--fps", "30")
   self.assertEqual(rc2, 0, out2)

 def test_rejections_and_warnings(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   bad = [
    ("s.json", {"schema":"ChaosCurveTrack/v1","meta":"__TheatreJS_StudioBundle","tracks":[{"property":"x","keyframes":[{"position":0,"value":1}]}]}, "HB_KF_SCHEMA"),
    ("v.json", {"definitionVersion":"0.4.0","sheetsById":{}}, "HB_KF_SCHEMA"),
    ("m.json", {"schema":"ChaosCurveTrack/v1","tracks":[{"property":"x","keyframes":[{"position":1,"value":0},{"position":0.5,"value":1}]}]}, "HB_KF_HANDLES"),
    ("x.json", {"schema":"ChaosCurveTrack/v1","tracks":[{"property":"x","keyframes":[{"position":0,"value":0,"handles":[-0.1,0,1.2,1]},{"position":1,"value":1}]}]}, "HB_KF_HANDLES"),
    ("o.json", {"schema":"ChaosCurveTrack/v1","tracks":[{"property":"opacity","keyframes":[{"position":0,"value":0,"handles":[0.2,1.8,0.8,1]},{"position":1,"value":1}]}]}, "HB_KF_QUAT_OVERSHOOT"),
    ("cut.json", {"schema":"ChaosCurveTrack/v1","tracks":[{"property":"cam.x","keyframes":[{"position":0,"value":0},{"position":1/30,"value":5}]}]}, "HB_KF_QUAT_OVERSHOOT"),
    ("q.json", {"schema":"ChaosCurveTrack/v1","tracks":[{"property":"q","trackType":"QuaternionSlerpTrack","keyframes":[{"position":0,"value":[1,1,0,0]}]}]}, "HB_KF_QUAT_OVERSHOOT"),
   ]
   for fn, pay, code in bad:
    (d/fn).write_text(json.dumps(pay), encoding="utf-8")
    r, o = _cli("keyframe-curve-qc", str(d/fn), "--fps", "30")
    self.assertEqual(r, 1, (fn, o))
    self.assertTrue(any(code in e for e in o["errors"]), (fn, o))
   (d/"w.json").write_text(json.dumps({"schema":"ChaosCurveTrack/v1","tracks":[{"property":"q","trackType":"QuaternionSlerpTrack","keyframes":[{"position":0.015,"value":[0,0,0,1]},{"position":1,"value":[0,0,0,-1]}]}]}), encoding="utf-8")
   rw, ow = _cli("keyframe-curve-qc", str(d/"w.json"), "--fps", "30")
   self.assertEqual(rw, 0, ow); self.assertEqual(len(ow["warnings"]), 2, ow)

class ThreeDMeshAndSplatQCTests(unittest.TestCase):
 def test_mesh_glb_and_stl_gates(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   (d/"ok.glb").write_bytes(_build_glb())
   for pr in ("web_hero", "cad_solid"):
    rc, out = _cli("mesh-glb-qc", str(d/"ok.glb"), "--profile", pr)
    self.assertEqual(rc, 0, (pr, out))
   (d/"open.glb").write_bytes(_build_glb(open_face=True))
   self.assertEqual(_cli("mesh-glb-qc", str(d/"open.glb"), "--profile", "web_hero")[0], 0)
   rc, out = _cli("mesh-glb-qc", str(d/"open.glb"), "--profile", "cad_solid")
   self.assertEqual(rc, 1)
   self.assertTrue(any("HB_3D_TOPOLOGY" in e for e in out["errors"]))
   for fn, blob, code in [
    ("bad.glb", b"NOPE1234567890", "HB_3D_CONTAINER"),
    ("neg.glb", _build_glb(scale=(-1,1,1)), "HB_3D_NEG_SCALE"),
    ("nrm.glb", _build_glb(normal=(0,0,2)), "HB_3D_NORMALS"),
    ("uv.glb", _build_glb(drop_uv=True), "HB_3D_UV_PBR"),
    ("pbr.glb", _build_glb(rough=1.5), "HB_3D_UV_PBR"),
    ("nan.glb", _build_glb().replace(struct.pack("<f",-0.5), struct.pack("<f",float("nan")), 1), "HB_3D_NAN_GEOM"),
   ]:
    (d/fn).write_bytes(blob); r, o = _cli("mesh-glb-qc", str(d/fn))
    self.assertEqual(r, 1, (fn, o))
    self.assertTrue(any(code in e for e in o["errors"]), (fn, o))
   (d/"u.gltf").write_text(json.dumps({"asset":{"version":"2.0"},"buffers":[{"uri":"../x.bin","byteLength":4}]}), encoding="utf-8")
   ru, ou = _cli("mesh-glb-qc", str(d/"u.gltf"))
   self.assertEqual(ru, 1)
   self.assertTrue(any("HB_3D_URI" in e for e in ou["errors"]))
   pts, tris = _cube()
   stl = b"".ljust(80, b"\x00") + struct.pack("<I", len(tris)) + b"".join(struct.pack("<12fH",0,0,1,*pts[a],*pts[b],*pts[c],0) for a,b,c in tris)
   (d/"c.stl").write_bytes(stl); (d/"b.stl").write_bytes(stl[:-5])
   self.assertEqual(_cli("mesh-glb-qc", str(d/"c.stl"), "--profile", "cad_solid")[0], 0)
   self.assertEqual(_cli("mesh-glb-qc", str(d/"b.stl"))[0], 1)

 def test_splat_ply_splat_spz_and_gates(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td); okp, badp = d/"ok.json", d/"bad.json"
   okp.write_text(json.dumps({"generator":"gsplat","license":"Apache-2.0"}), encoding="utf-8")
   badp.write_text(json.dumps({"generator":"graphdeco-inria","license":"Inria-NC"}), encoding="utf-8")
   n = 100
   hdr = f"ply\nformat binary_little_endian 1.0\nelement vertex {n}\n" + "".join(f"property float {p}\n" for p in ("x","y","z","opacity","scale_0","scale_1","scale_2","rot_0","rot_1","rot_2","rot_3")) + "end_header\n"
   def _ply(p: Path, *, an=0, dd=0, fl=0, zq=False):
    p.write_bytes(hdr.encode() + b"".join(struct.pack("<11f", 100.0 if i<fl else (i%10)*0.1, ((i//10)%10)*0.1, 0.1, -10.0 if i<dd else 2.0, 10.0 if i<an else -2.0, -2.0, -2.0, *((0,0,0,0) if (zq and i==0) else (0,0,0,1))) for i in range(n)))
   _ply(d/"ok.ply")
   rc, out = _cli("splat-qc", str(d/"ok.ply"), "--provenance-json", str(okp))
   self.assertEqual(rc, 0, out); self.assertIn("fp16_sh0_pruned_vram_mib", out)
   rs, os_ = _cli("splat-qc", str(d/"ok.ply"), "--provenance-json", str(badp))
   self.assertEqual(rs, 1); self.assertTrue(any("HB_SPLAT_SPDX" in e for e in os_["errors"]))
   for fn, kw, code in [("an.ply",{"an":5},"HB_SPLAT_ANISOTROPY"),("dd.ply",{"dd":20},"HB_SPLAT_DEAD_ALPHA"),("fl.ply",{"fl":5},"HB_SPLAT_FLOATERS"),("zq.ply",{"zq":True},"HB_SPLAT_NAN_QUAT")]:
    _ply(d/fn, **kw); rf, of = _cli("splat-qc", str(d/fn), "--provenance-json", str(okp))
    self.assertEqual(rf, 1, (fn, of)); self.assertTrue(any(code in e for e in of["errors"]), (fn, of))
   rv, ov = _cli("splat-qc", str(d/"ok.ply"), "--provenance-json", str(okp), "--width", "16384", "--height", "8192")
   self.assertEqual(rv, 1); self.assertTrue(any("HB_SPLAT_VRAM" in e for e in ov["errors"]))
   (d/"s.splat").write_bytes(b"".join(struct.pack("<6f8B", 0.1*i,0,0,0.1,0.1,0.1,200,200,200,255,128,128,128,255) for i in range(10)))
   self.assertEqual(_cli("splat-qc", str(d/"s.splat"), "--provenance-json", str(okp))[0], 0)
   spz_raw = bytearray(struct.pack("<III4B", 0x5053474E, 2, 4, 0, 12, 0, 0)) + b"".join(int(v).to_bytes(3,"little",signed=True) for i in range(4) for v in (i*400,0,0)) + bytes([255]*4 + [128]*24 + [128]*12)
   with gzip.GzipFile(d/"s.spz", "wb") as gz: gz.write(bytes(spz_raw))
   self.assertEqual(_cli("splat-qc", str(d/"s.spz"), "--provenance-json", str(okp))[0], 0)

 def test_help_exposes_new_commands(self) -> None:
  hp = subprocess.run([sys.executable, str(DS / "design_qc.py"), "--help"], capture_output=True, text=True, check=False)
  self.assertEqual(hp.returncode, 0)
  for c in ("keyframe-curve-qc", "mesh-glb-qc", "splat-qc", "harakat", "detect"): self.assertIn(c, hp.stdout)
  listed = re.search(r"\{([^}]+)\}", hp.stdout)
  self.assertIsNotNone(listed)
  cmds = [c.strip() for c in listed.group(1).split(",") if c.strip()]
  self.assertEqual(len(cmds), 175)

if __name__ == "__main__":
 unittest.main()
