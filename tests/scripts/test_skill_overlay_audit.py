"""Tests for cross-repo skill overlay linking and knowledge-audit safeguards (#1207)."""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
if str(ROOT/"harness")not in sys.path:
 sys.path.insert(0,str(ROOT/"harness"))
from runtime import skill_overlay # noqa: E402
from tests.overlay_support import isolate_overlay_env, restore_overlay_env, skill_repo_or_skip
def _preflight():
 p=ROOT/"addons/owned-channel-comms/scripts/preflight.py"
 spec=importlib.util.spec_from_file_location("ce_occ_pf",p)
 assert spec and spec.loader
 mod=importlib.util.module_from_spec(spec)
 sys.modules[spec.name]=mod
 try:
  spec.loader.exec_module(mod)
 except BaseException:
  sys.modules.pop(spec.name,None)
  raise
 return mod
class SkillOverlayAuditTests(unittest.TestCase):
 def test_registry_entries_and_neutral_vars(self)->None:
  reg=skill_overlay.skill_repo_registry()
  self.assertTrue({"chaos-engine","shaft-skills","chaos-cut","chaos-control","chaos-terminal","automatest-docs","automatest-brain","omg-brain","brand-overlay"}.issubset({r["id"]for r in reg}))
  blob=json.dumps(reg)
  self.assertIn("CHAOSCUT_BRAND_OVERLAY_PATH",blob)
  self.assertIn("OMG_BRAIN_DIR",blob)
  by_id={r["id"]:r for r in reg}
  self.assertEqual(by_id["automatest-brain"]["siblings"],())
  self.assertEqual(by_id["omg-brain"]["siblings"],())
  self.assertEqual(by_id["automatest-brain"]["kind"],"private-overlay")
  self.assertEqual(by_id["omg-brain"]["kind"],"private-overlay")
 def test_resolve_local_skill(self)->None:
  p=skill_overlay.resolve_skill_path("chaos-engine",ROOT,include_siblings=False)
  self.assertTrue(p is not None and p.is_file())
 def _check_env_resolve(self,env_key:str,sub:str,sname:str,multi:bool=False)->None:
  with tempfile.TemporaryDirectory()as tmp:
   base=Path(tmp)/"b" if multi else Path(tmp)
   sf=base/sub/sname/"SKILL.md" if sub else base/sname/"SKILL.md"
   sf.parent.mkdir(parents=True)
   sf.write_text("---\nname: x\n---\n",encoding="utf-8")
   val = f"{Path(tmp) / 'a'}{os.pathsep}{base}" if multi else str(base)
   if multi:
    (Path(tmp)/"a").mkdir()
   old=os.environ.get(env_key)
   os.environ[env_key]=val
   try:
    self.assertEqual(skill_overlay.resolve_skill_path(sname,ROOT,include_siblings=False),sf.resolve())
   finally:
    if old is None:
     os.environ.pop(env_key,None)
    else:
     os.environ[env_key]=old
 def test_resolve_brand_overlay_path_list(self)->None:
  self._check_env_resolve("CHAOSCUT_BRAND_OVERLAY_PATH","skills","demo-ov",multi=True)
 def test_resolve_automatest_brain_dir(self)->None:
  self._check_env_resolve("AUTOMATEST_BRAIN_DIR","skills","14-owner-rules")
 def test_resolve_skill_overlay_path(self)->None:
  self._check_env_resolve("SKILL_OVERLAY_PATH","","ext-pack")
  self._check_env_resolve("SKILL_OVERLAY_PATH","from-chaos-cut/skills","cut-ext")
  reg={r["id"]:r for r in skill_overlay.skill_repo_registry()}
  self.assertIn(".",reg["automatest-brain"]["skill_dirs"])
  self.assertIn("from-chaos-cut/skills",reg["brand-overlay"]["skill_dirs"])
  for skip_name in(".chaos-engine-state",".chaos-engine-user","graphify-out","knowledge",".memory"):
   self.assertIn(skip_name,skill_overlay._SKIP_NAMES)
  with tempfile.TemporaryDirectory()as tmp:
   base=Path(tmp)
   ext=base/"ext";ext.mkdir()
   (ext/"SKILL.md").write_text("---\nname: sym\n---\n",encoding="utf-8")
   ov=base/"ov";ov.mkdir()
   (ov/"SKILL.md").symlink_to(ext/"SKILL.md")
   old=os.environ.get("SKILL_OVERLAY_PATH")
   os.environ["SKILL_OVERLAY_PATH"]=str(ov)
   try:
    self.assertNotIn("sym",skill_overlay.discover_external_skills(ROOT,include_siblings=False))
   finally:
    if old is None:
     os.environ.pop("SKILL_OVERLAY_PATH",None)
    else:
     os.environ["SKILL_OVERLAY_PATH"]=old
   (ov/"SKILL.md").unlink()
   sym_repo=base/"symrepo";(sym_repo/"addons"/"s").mkdir(parents=True)
   (sym_repo/"addons"/"s"/"SKILL.md").symlink_to(ext/"SKILL.md")
   self.assertIsNone(skill_overlay.resolve_skill_path("s",sym_repo,include_siblings=False))
   self.assertEqual([],skill_overlay._expand_nested_skill_dirs(ov,("../ext",)))
 def test_sibling_discovery(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   ce=Path(tmp)/"chaos-engine"
   ce.mkdir()
   sf=Path(tmp)/"shaft/shaft-skills/shaft-developer/SKILL.md"
   sf.parent.mkdir(parents=True)
   sf.write_text("---\nname: shaft-developer\n---\n",encoding="utf-8")
   prev=isolate_overlay_env(Path(tmp)/"empty-cache")
   try:
    self.assertEqual(skill_overlay.resolve_skill_path("shaft-developer",ce,include_siblings=True),sf.resolve())
   finally:
    restore_overlay_env(prev)
 def test_missing_or_traversal_returns_none(self)->None:
  self.assertIsNone(skill_overlay.resolve_skill_path("missing-xyz",ROOT,include_siblings=False))
  self.assertIsNone(skill_overlay.resolve_skill_path("../bad",ROOT,include_siblings=False))
 def test_verify_backup_pass(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   s,b=Path(tmp)/"s.txt",Path(tmp)/"ov/sub/s.txt"
   b.parent.mkdir(parents=True)
   s.write_text("ok",encoding="utf-8")
   b.write_text("ok",encoding="utf-8")
   self.assertTrue(skill_overlay.verify_backup_before_delete([s],[Path(tmp)/"ov"])["ok"])
 def test_verify_backup_fail_closed(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   s,b=Path(tmp)/"s.txt",Path(tmp)/"ov/s.txt"
   b.parent.mkdir()
   s.write_text("v1",encoding="utf-8")
   b.write_text("v2",encoding="utf-8")
   self.assertFalse(skill_overlay.verify_backup_before_delete([s],[Path(tmp)/"ov"])["ok"])
 def test_import_manifest_valid(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   dp=Path(tmp)/"skills/d/SKILL.md"
   dp.parent.mkdir(parents=True)
   raw=b"---\nname: d\n---\n"
   dp.write_bytes(raw)
   doc={"schema_version":1,"source_repo":"AutomatestHQ/chaos-cut","source_commit":"3c908744ef69","dest_repo":"AutomatestHQ/automatest-brain","entries":[{"source_path":"skills/d/SKILL.md","dest_path":"skills/d/SKILL.md","sha256":hashlib.sha256(raw).hexdigest(),"license":"MIT","disposition":"private-overlay"}]}
   self.assertEqual(skill_overlay.validate_repo_import_manifest(doc,dest_root=Path(tmp),verify_files=True),[])
 def test_import_manifest_rejects_invalid(self)->None:
  doc={"schema_version":1,"source_repo":"bad","source_commit":"zz","dest_repo":"a/b","entries":[{"source_path":"a","dest_path":"../b","sha256":"0","license":"","disposition":"bad"}]}
  self.assertGreaterEqual(len(skill_overlay.validate_repo_import_manifest(doc)),4)
 def test_inbox_double_send_guard(self)->None:
  pf=_preflight()
  vp={"kind":"org","channels":["org:page"]}
  rec=[{"channel":"org:page","thread_id":"t-1","text":"Hello there!"}]
  self.assertEqual(pf.preflight_post("Other",platform="linkedin",voice_profile=vp,channel="org:page",thread_id="t-1",recent_sends=rec)["status"],"FAIL")
  self.assertEqual(pf.preflight_post("  hello   there! ",platform="linkedin",voice_profile=vp,channel="org:page",recent_sends=rec)["status"],"FAIL")
  self.assertEqual(pf.preflight_post("Fresh reply",platform="linkedin",voice_profile=vp,channel="org:page",thread_id="t-2",recent_sends=rec)["status"],"PASS")
 def test_live_automatest_brain_if_set(self)->None:
  if not os.environ.get("AUTOMATEST_BRAIN_DIR","").strip():
   raise unittest.SkipTest("AUTOMATEST_BRAIN_DIR unset")
  self.assertTrue(any(r["source_id"]=="automatest-brain" for r in skill_overlay.configured_overlay_roots(ROOT,include_siblings=False)))
 def test_live_brand_overlay_path_if_set(self)->None:
  if not os.environ.get("CHAOSCUT_BRAND_OVERLAY_PATH","").strip():
   raise unittest.SkipTest("CHAOSCUT_BRAND_OVERLAY_PATH unset")
  self.assertTrue(any(str(r["source_id"]).startswith("brand-overlay")for r in skill_overlay.configured_overlay_roots(ROOT,include_siblings=False)))
 def test_live_brand_overlay_if_set(self)->None:
  if not os.environ.get("CHAOSCUT_BRAND_OVERLAY","").strip():
   raise unittest.SkipTest("CHAOSCUT_BRAND_OVERLAY unset")
  self.assertTrue(any(r["source_id"]=="brand-overlay" for r in skill_overlay.configured_overlay_roots(ROOT,include_siblings=False)))
 def test_nested_brand_skills_and_from_chaos_cut_discovery(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   ws=Path(tmp)
   brain=ws/"sample-brain"
   s_top=brain/"skills"/"01-formula"/"SKILL.md"
   s_brand=brain/"brand"/"alpha"/"skills"/"alpha-shorts"/"SKILL.md"
   s_fcc=brain/"brand"/"alpha"/"from-chaos-cut"/"fan-control"/"hw-fan-ctl"/"SKILL.md"
   for sf in(s_top,s_brand,s_fcc):
    sf.parent.mkdir(parents=True,exist_ok=True)
    sf.write_text(f"---\nname: {sf.parent.name}\ndescription: ok\n---\n", encoding="utf-8")
   old=os.environ.get("CHAOSCUT_BRAND_OVERLAY_PATH")
   try:
    os.environ["CHAOSCUT_BRAND_OVERLAY_PATH"]=str(brain)
    self.assertEqual(skill_overlay.resolve_skill_path("01-formula",ROOT,include_siblings=False),s_top.resolve())
    self.assertEqual(skill_overlay.resolve_skill_path("alpha-shorts",ROOT,include_siblings=False),s_brand.resolve())
    self.assertEqual(skill_overlay.resolve_skill_path("hw-fan-ctl",ROOT,include_siblings=False),s_fcc.resolve())
    os.environ["CHAOSCUT_BRAND_OVERLAY_PATH"]=str(brain/"brand"/"alpha")
    self.assertEqual(skill_overlay.resolve_skill_path("01-formula",ROOT,include_siblings=False),s_top.resolve())
    self.assertEqual(skill_overlay.resolve_skill_path("alpha-shorts",ROOT,include_siblings=False),s_brand.resolve())
    self.assertEqual(skill_overlay.resolve_skill_path("hw-fan-ctl",ROOT,include_siblings=False),s_fcc.resolve())
   finally:
    if old is None:
     os.environ.pop("CHAOSCUT_BRAND_OVERLAY_PATH",None)
    else:
     os.environ["CHAOSCUT_BRAND_OVERLAY_PATH"]=old
 def test_sibling_generic_brain_and_root_skill_discovery(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   ws=Path(tmp)
   ce_dir=ws/"chaos-engine"
   ce_dir.mkdir()
   cc_md=ws/"chaos-cut"/"SKILL.md"
   cc_md.parent.mkdir()
   cc_md.write_text("---\nname: video-producer\ndescription: entry\n---\n",encoding="utf-8")
   ext_md=ws/"custom-brain"/"brand"/"retro"/"skills"/"retro-pack"/"SKILL.md"
   ext_md.parent.mkdir(parents=True)
   ext_md.write_text("---\nname: retro-pack\ndescription: overlay\n---\n",encoding="utf-8")
   prev=isolate_overlay_env(Path(tmp)/"empty-cache")
   try:
    self.assertEqual(skill_overlay.resolve_skill_path("video-producer",ce_dir,include_siblings=True),cc_md.resolve())
    self.assertIsNone(skill_overlay.resolve_skill_path("retro-pack",ce_dir,include_siblings=True))
    os.environ["CHAOSCUT_BRAND_OVERLAY_PATH"]=str(ws/"custom-brain")
    self.assertEqual(skill_overlay.resolve_skill_path("retro-pack",ce_dir,include_siblings=True),ext_md.resolve())
   finally:
    restore_overlay_env(prev)
 def test_private_brain_sibling_requires_env(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   ws=Path(tmp)
   ce_dir=ws/"chaos-engine"
   ce_dir.mkdir()
   brain_md=ws/"automatest-brain"/"skills"/"14-owner-rules"/"SKILL.md"
   brain_md.parent.mkdir(parents=True)
   brain_md.write_text("---\nname: 14-owner-rules\ndescription: private\n---\n",encoding="utf-8")
   omg_md=ws/"omg-brain"/"skills"/"01-formula"/"SKILL.md"
   omg_md.parent.mkdir(parents=True)
   omg_md.write_text("---\nname: 01-formula\ndescription: private\n---\n",encoding="utf-8")
   prev=isolate_overlay_env(Path(tmp)/"empty-cache")
   try:
    self.assertIsNone(skill_overlay.resolve_skill_path("14-owner-rules",ce_dir,include_siblings=True))
    self.assertIsNone(skill_overlay.resolve_skill_path("01-formula",ce_dir,include_siblings=True))
    os.environ["AUTOMATEST_BRAIN_DIR"]=str(ws/"automatest-brain")
    os.environ["OMG_BRAIN_DIR"]=str(ws/"omg-brain")
    self.assertEqual(skill_overlay.resolve_skill_path("14-owner-rules",ce_dir,include_siblings=True),brain_md.resolve())
    self.assertEqual(skill_overlay.resolve_skill_path("01-formula",ce_dir,include_siblings=True),omg_md.resolve())
   finally:
    restore_overlay_env(prev)
 def test_cache_dir_resolves_public_clone(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   cache=Path(tmp)/"cache"
   skill=cache/"chaos-cut"/"skills"/"brand-overlay-loader"/"SKILL.md"
   skill.parent.mkdir(parents=True)
   skill.write_text("---\nname: brand-overlay-loader\ndescription: overlay\n---\n",encoding="utf-8")
   prev=isolate_overlay_env(cache)
   try:
    self.assertEqual(skill_overlay.resolve_skill_path("brand-overlay-loader",ROOT,include_siblings=False),skill.resolve())
    self.assertEqual(skill_overlay.resolve_skill_repo("chaos-cut",ROOT,include_siblings=False), (cache/"chaos-cut").resolve())
   finally:
    restore_overlay_env(prev)
 def test_fetch_public_skill_repos_uses_git_and_skips_private(self)->None:
  with tempfile.TemporaryDirectory()as tmp:
   cache=Path(tmp)/"cache"
   calls=[]
   def fake_run(cmd,**kwargs):
    calls.append(cmd)
    dest=Path(cmd[-1])
    dest.mkdir(parents=True)
    class P:
     returncode=0
     stdout=""
     stderr=""
    return P()
   from unittest import mock
   with mock.patch.object(skill_overlay.subprocess,"run",side_effect=fake_run):
    report=skill_overlay.fetch_public_skill_repos(cache_dir=cache,repo_ids=["chaos-cut","automatest-brain"])
   self.assertFalse(report["ok"])
   self.assertTrue(any(r["id"]=="chaos-cut" and r["status"]=="fetched" for r in report["results"]))
   self.assertTrue(any(r["id"]=="automatest-brain" and r["status"]=="unknown-or-private" for r in report["results"]))
   self.assertTrue(calls and calls[0][:4]==["git","clone","--depth","1"])
   self.assertTrue((cache/"chaos-cut").is_dir())
   self.assertFalse((cache/"automatest-brain").exists())
 def test_live_public_repo_or_skip(self)->None:
  path=skill_repo_or_skip("chaos-cut")
  self.assertTrue(path.is_dir())
 def test_status_lists_registry_without_requiring_clones(self)->None:
  prev=isolate_overlay_env(Path(tempfile.mkdtemp())/"missing-cache")
  try:
   rows=skill_overlay.skill_repo_status(ROOT,include_siblings=False)
   ids={r["id"] for r in rows}
   self.assertIn("chaos-cut",ids)
   self.assertTrue(any(r["id"]=="chaos-engine" and r["present"] for r in rows))
  finally:
   restore_overlay_env(prev)
 def test_filter_active_source_repos_and_portable_exporter(self)->None:
  import zipfile
  repos=[
{"full_name":"Org/active-repo","archived":False,"fork":False,"disabled":False},
{"full_name":"Org/old-archived","archived":True,"fork":False},
{"full_name":"User/third-party-fork","archived":False,"fork":True},
{"full_name":"Org/disabled-repo","disabled":True},
]
  kept=skill_overlay.filter_active_source_repos(repos)
  self.assertEqual([r["full_name"]for r in kept],["Org/active-repo"])
  with tempfile.TemporaryDirectory()as tmp:
   base=Path(tmp)
   sk=base/"my-skill"
   (sk/"scripts").mkdir(parents=True)
   (sk/"SKILL.md").write_text(
"---\nname: My Skill\ndescription: >-\n  Multi-line: colon description\n  second line\nhost_only: true\n---\nUse scripts/helper.ts, ./scripts/helper.ts, scripts/helper.tsx, scripts/cfg.toml, and scripts/bin_tool.\n",
encoding="utf-8",
)
   (sk/"scripts"/"helper.ts").write_text("export const x = 1;\n",encoding="utf-8")
   (sk/"scripts"/"cfg.toml").write_text("k = 'v'\n",encoding="utf-8")
   (sk/"scripts"/"bin_tool").write_text("#!/bin/sh\n",encoding="utf-8")
   import hashlib
   out=base/"dist"
   rep=skill_overlay.export_portable_skill(sk,out,max_zip_entries=88,repo_meta=repos[0])
   sha1=hashlib.sha256(Path(rep["zip_path"]).read_bytes()).hexdigest()
   rep2=skill_overlay.export_portable_skill(sk,out,max_zip_entries=88,repo_meta=repos[0])
   sha2=hashlib.sha256(Path(rep2["zip_path"]).read_bytes()).hexdigest()
   self.assertEqual(sha1,sha2)
   self.assertTrue(rep["ok"])
   self.assertEqual(rep["total_entries"],5)
   with zipfile.ZipFile(rep["zip_path"])as zf:
    names=set(zf.namelist())
    self.assertIn("SKILL.md",names)
    self.assertIn("scripts/",names)
    self.assertIn("scripts/helper.js",names)
    self.assertIn("scripts/cfg.txt",names)
    self.assertIn("scripts/bin_tool.txt",names)
    for zi in zf.infolist():
     self.assertEqual(zi.date_time,(1980,1,1,0,0,0))
     self.assertEqual(zi.create_system,3)
     self.assertTrue(zi.external_attr)
    md_out=zf.read("SKILL.md").decode("utf-8")
    self.assertIn('description: "Multi-line: colon description second line"',md_out)
    self.assertNotIn("host_only",md_out)
    self.assertIn("Use scripts/helper.js, ./scripts/helper.js, scripts/helper.tsx",md_out)
   sym_out=base/"sym-dist"
   sym_out.mkdir()
   (sym_out/"my-skill.zip").symlink_to(base/"outside.zip")
   with self.assertRaises(ValueError):
    skill_overlay.export_portable_skill(sk,sym_out,max_zip_entries=88,repo_meta=repos[0])
   for bad_name in("../../evil",".hidden","a..b"):
    with self.assertRaises(ValueError):
     skill_overlay.normalize_portable_frontmatter(f"---\nname: {bad_name}\ndescription: x\n---\n", "safe")
   with self.assertRaises(ValueError):
    skill_overlay.export_portable_skill(sk,out,max_zip_entries=3)
   with self.assertRaises(ValueError):
    skill_overlay.export_portable_skill(sk,out,repo_meta=repos[1])
   with self.assertRaises(ValueError):
    skill_overlay.export_portable_skill(sk,out,repo_meta=repos[2])
 def test_local_runtime_verify_wire_suite(self)->None:
  from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
  import threading
  v_path=ROOT/"harness/skills/local-runtimes/scripts/local-openai-compat/verify.py"
  spec=importlib.util.spec_from_file_location("ce_lr_verify_1214",v_path)
  assert spec and spec.loader
  vmod=importlib.util.module_from_spec(spec)
  sys.modules[spec.name]=vmod
  spec.loader.exec_module(vmod)
  class _WireHandler(BaseHTTPRequestHandler):
   def log_message(self,fmt:str,*args:object)->None:
    return
   def do_GET(self)->None: # noqa: N802
    if self.path=="/health":
     body=b'{"status":"ok"}'
    elif self.path=="/v1/models":
     body=b'{"data":[{"id":"mock-moe"}]}'
    else:
     self.send_response(404)
     self.end_headers()
     return
    self.send_response(200)
    self.send_header("Content-Type","application/json")
    self.end_headers()
    self.wfile.write(body)
   def do_POST(self)->None: # noqa: N802
    ln=int(self.headers.get("Content-Length","0"))
    req=json.loads(self.rfile.read(ln).decode("utf-8"))
    if req.get("stream"):
     self.send_response(200)
     self.send_header("Content-Type","text/event-stream")
     self.end_headers()
     chunk={"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"smoke_echo","arguments":"{}"}}]}}]}
     self.wfile.write(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode("utf-8"))
     return
    if req.get("response_format"):
     resp={"choices":[{"message":{"role":"assistant","content":'{"ready":true}'}}]}
    elif any(m.get("role")=="tool" for m in req.get("messages",[])):
     resp={"choices":[{"message":{"role":"assistant","content":"done"}}],"timings":{"cache_n":64}}
    else:
     resp={"choices":[{"message":{"role":"assistant","tool_calls":[{"id":"c1","type":"function","function":{"name":"smoke_echo","arguments":"{}"}}]}}]}
    self.send_response(200)
    self.send_header("Content-Type","application/json")
    self.end_headers()
    self.wfile.write(json.dumps(resp).encode("utf-8"))
  srv=ThreadingHTTPServer(("127.0.0.1",0),_WireHandler)
  th=threading.Thread(target=srv.serve_forever,daemon=True)
  th.start()
  try:
   url = f"http://127.0.0.1:{srv.server_address[1]}"
   res=vmod.run_wire_suite(url,"mock-moe",reasoning_effort="low")
   self.assertTrue(res["ok"],res)
   self.assertTrue(all(res["checks"].values()),res)
   self.assertFalse(vmod.run_wire_suite("https://example.com","mock-moe")["ok"])
  finally:
   srv.shutdown()
   srv.server_close()
if __name__=="__main__":
 unittest.main()
