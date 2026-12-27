"""Regression tests for #1267: user-scope .chaos-engine-state lockout, user-receipt store tool lookup, and Stop hook absent-cache degrade."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import HARNESS, ROOT, _TD, _mk, _rt, _wt  # noqa: E402
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock
if str(HARNESS)not in sys.path:
 sys.path.insert(0,str(HARNESS))
from hooks._part_loader import load_module as _load
def _init_repo(repo:Path)->None:
 _mk(repo)
 for argv in(
["git","init","-b","main"],
["git","config","user.email","dev@example.com"],
["git","config","user.name","Dev"],
):
  subprocess.run(argv,cwd=repo,check=True,capture_output=True)
 (repo/"src").mkdir(exist_ok=True)
 _wt(repo/"src"/"booking.py", "def booking_total(n):\n    return n * 2\n")
 subprocess.run(["git","add","src/booking.py"],cwd=repo,check=True,capture_output=True)
 subprocess.run(["git","commit","-m","init"],cwd=repo,check=True,capture_output=True)
def _write_user_receipt(user_dir:Path,commands:dict[str,str])->Path:
 _mk(user_dir)
 receipt=user_dir/".chaos-engine-dependencies.json"
 receipt.write_text(
json.dumps({"schemaVersion":2,"scope":"user","components":{},"commands":commands})+"\n",
encoding="utf-8",
)
 return receipt
class Issue1267UserScopeTests(unittest.TestCase):
 def test_consecutive_graphify_retrieves_survive_chaos_engine_state_dir(self)->None:
  """First retrieve creates .chaos-engine-state; second retrieve still uses user receipt."""
  retrieve=_load("ce_1267_retrieve",HARNESS/"runtime"/"retrieve.py")
  stores=_load("ce_1267_stores",HARNESS/"runtime"/"stores.py")
  with _TD()as td:
   base=Path(td)
   repo=base/"repo"
   user_dir=base/"user-data"
   state_dir=base/"user-state"
   _init_repo(repo)
   fake_graphify=base/"bin"/"graphify"
   _mk(fake_graphify.parent)
   fake_graphify.write_text(
"#!/bin/sh\n"
"echo 'NODE booking_total [src=src/booking.py loc=L1]'\n",
encoding="utf-8",
)
   fake_graphify.chmod(0o755)
   _write_user_receipt(user_dir,{"graphify":str(fake_graphify)})
   (user_dir/"current").symlink_to(HARNESS)
   graph_out=repo/"graphify-out"
   _mk(graph_out)
   (graph_out/"graph.json").write_text(
json.dumps({"nodes":[{"id":"src/booking.py::booking_total","source_file":"src/booking.py"}]})+"\n",
encoding="utf-8",
)
   (graph_out/"manifest.json").write_text(
json.dumps({"files":{"src/booking.py":1}})+"\n",
encoding="utf-8",
)
   rev=stores.store_revision(repo)
   stores.write_marker(graph_out,rev)
   env={
"CHAOS_ENGINE_USER_DIR":str(user_dir),
"CHAOS_ENGINE_STATE_DIR":str(state_dir),
"CHAOS_ENGINE_STORE_REGISTRY":str(base/"registry"),
"CHAOS_ENGINE_USER_PAYLOAD":str(HARNESS),
}
   with mock.patch.dict(os.environ,env,clear=False):
    buf1=io.StringIO()
    with mock.patch("sys.stdout",buf1):
     rc1=retrieve.main(["--repo",str(repo),"--store","graphify","booking_total"])
    self.assertEqual(0,rc1)
    out1=json.loads(buf1.getvalue())
    self.assertEqual("used",out1["status"])
    self.assertEqual("hits",out1["reason"])
    (repo/".chaos-engine-state").mkdir(exist_ok=True)
    buf2=io.StringIO()
    with mock.patch("sys.stdout",buf2):
     rc2=retrieve.main(["--repo",str(repo),"--store","graphify","booking_total"])
    self.assertEqual(0,rc2)
    out2=json.loads(buf2.getvalue())
    self.assertEqual("used",out2["status"])
    self.assertEqual("hits",out2["reason"])
    self.assertNotEqual("dependency-pointer-missing",out2["reason"])
 def test_stores_tool_reads_user_receipt_binary_when_off_path(self)->None:
  """stores refresh / _store_tool consults user receipt before PATH (including .exe)."""
  stores=_load("ce_1267_stores_tool",HARNESS/"runtime"/"stores.py")
  with _TD()as td:
   base=Path(td)
   proj=base/"proj"
   (proj/".chaos-engine-state").mkdir(parents=True)
   user_dir=base/"user-data"
   local_bin=base/"off-path-bin"
   local_bin.mkdir()
   g_bin=local_bin/"graphify"
   _wt(g_bin, "#!/bin/sh\necho ok\n")
   g_bin.chmod(0o755)
   g_exe=local_bin/"graphify.exe"
   _wt(g_exe, "#!/bin/sh\necho ok\n")
   g_exe.chmod(0o755)
   _write_user_receipt(user_dir,{"graphify":str(g_bin)})
   env={"CHAOS_ENGINE_USER_DIR":str(user_dir),"PATH":str(base/"empty-path")}
   with mock.patch.dict(os.environ,env,clear=False),mock.patch.object(stores.shutil,"which",return_value=None):
    resolved=stores._store_tool("graphify",proj)
    self.assertEqual(str(g_bin),resolved)
   _write_user_receipt(user_dir,{"graphify":str(g_exe)})
   with mock.patch.dict(os.environ,env,clear=False),mock.patch.object(stores.shutil,"which",return_value=None):
    resolved_exe=stores._store_tool("graphify",proj)
    self.assertEqual(str(g_exe),resolved_exe)
 def test_stop_hook_absent_cache_degrades_and_present_cache_uses_dynamic_tool_path(self)->None:
  """Stop hook degrades to skipped(graphify-cache-absent) when unbuilt; uses dynamic tool.py when built."""
  guard=HARNESS/"hooks"/"guard.py"
  rj=_load("ce_1267_rj",HARNESS/"hooks"/"retrieve_justification.py")
  with _TD()as td:
   base=Path(td)
   user_dir=base/"user-data"
   state_dir=base/"user-state"
   current_tool=user_dir/"current"/"tool.py"
   _mk(current_tool.parent)
   _wt(current_tool, "# user tool\n")
   _wt(user_dir/"user-receipt.json", '{"schemaVersion":1}\n')
   repo_absent=base/"repo-absent"
   _init_repo(repo_absent)
   (repo_absent/".chaos-engine-state").mkdir(exist_ok=True)
   env_user={
**os.environ,
"CHAOS_ENGINE_USER_DIR":str(user_dir),
"CHAOS_ENGINE_STATE_DIR":str(state_dir),
"CHAOS_ENGINE_HOOK_LAYER":"user",
"CHAOS_ENGINE_PROJECT_DIR":str(repo_absent),
"CHAOS_ENGINE_STORE_REGISTRY":str(base/"registry"),
"TMPDIR":str(base/"tmp"),
"TEMP":str(base/"tmp"),
"TMP":str(base/"tmp"),
}
   env_user.pop("CHAOS_ENGINE_TOOL_PY",None)
   (base/"tmp").mkdir(exist_ok=True)
   with mock.patch.dict(os.environ,env_user,clear=False):
    rj._mark_session(repo_absent,"s-absent-1267",owe=True)
   proc_absent=subprocess.run(
[sys.executable,str(guard)],
input=json.dumps({
"hook_event_name":"Stop",
"cwd":str(repo_absent),
"session_id":"s-absent-1267",
"stop_hook_active":False,
}),
text=True,
capture_output=True,
env=env_user,
check=False,
timeout=30,
)
   self.assertEqual(0,proc_absent.returncode,proc_absent.stdout+proc_absent.stderr)
   self.assertNotIn("block",proc_absent.stdout)
   with mock.patch.dict(os.environ,env_user,clear=False):
    ledger=json.loads(_rt(rj.receipt_path(repo_absent)))
   outcomes=ledger.get("outcomes")or[]
   self.assertTrue(
any(o.get("status")=="skipped" and o.get("reason")=="graphify-cache-absent" for o in outcomes),
outcomes,
)
   repo_present=base/"repo-present"
   _init_repo(repo_present)
   (repo_present/".chaos-engine-state").mkdir(exist_ok=True)
   (repo_present/"graphify-out").mkdir(exist_ok=True)
   (repo_present/"graphify-out"/"graph.json").write_text(
json.dumps({"nodes":[{"id":"booking.py::booking_total","source_file":"booking.py"}]})+"\n",
encoding="utf-8",
)
   env_present={**env_user,"CHAOS_ENGINE_PROJECT_DIR":str(repo_present)}
   with mock.patch.dict(os.environ,env_present,clear=False):
    rj._mark_session(repo_present,"s-present-1267",owe=True)
   proc_present=subprocess.run(
[sys.executable,str(guard)],
input=json.dumps({
"hook_event_name":"Stop",
"cwd":str(repo_present),
"session_id":"s-present-1267",
"stop_hook_active":False,
}),
text=True,
capture_output=True,
env=env_present,
check=False,
timeout=30,
)
   self.assertEqual(2,proc_present.returncode,proc_present.stdout+proc_present.stderr)
   self.assertIn(current_tool.as_posix(),proc_present.stdout)
   self.assertNotIn(".chaos-engine/tool.py",proc_present.stdout)
   repo_proj=base/"repo-proj"
   _init_repo(repo_proj)
   (repo_proj/".chaos-engine").mkdir(exist_ok=True)
   _wt(repo_proj/".chaos-engine"/"tool.py", "# project tool\n")
   _wt(repo_proj/".chaos-engine"/"install.py", "# install\n")
   (repo_proj/"graphify-out").mkdir(exist_ok=True)
   (repo_proj/"graphify-out"/"graph.json").write_text(
json.dumps({"nodes":[{"id":"booking.py::booking_total","source_file":"booking.py"}]})+"\n",
encoding="utf-8",
)
   env_proj={**env_user,"CHAOS_ENGINE_PROJECT_DIR":str(repo_proj)}
   with mock.patch.dict(os.environ,env_proj,clear=False):
    rj._mark_session(repo_proj,"s-proj-1267",owe=True)
   proc_proj=subprocess.run(
[sys.executable,str(guard)],
input=json.dumps({
"hook_event_name":"Stop",
"cwd":str(repo_proj),
"session_id":"s-proj-1267",
"stop_hook_active":False,
}),
text=True,
capture_output=True,
env=env_proj,
check=False,
timeout=30,
)
   self.assertEqual(2,proc_proj.returncode,proc_proj.stdout+proc_proj.stderr)
   self.assertIn(".chaos-engine/tool.py",proc_proj.stdout)
 def test_linked_worktree_cache_discovery_and_corrupt_graph_fail_closed(self)->None:
  """Stop hook finds primary worktree caches and fails closed on corrupt graph.json."""
  guard=HARNESS/"hooks"/"guard.py"
  rj=_load("ce_1267_rj_wt",HARNESS/"hooks"/"retrieve_justification.py")
  import hashlib
  with _TD()as td:
   base=Path(td)
   user_dir=base/"user-data"
   state_dir=base/"user-state"
   _mk(user_dir/"current")
   _wt(user_dir/"current"/"tool.py", "# tool\n")
   _wt(user_dir/"user-receipt.json", '{"schemaVersion":1}\n')
   (base/"tmp").mkdir(exist_ok=True)
   primary=base/"primary"
   _init_repo(primary)
   wt=base/"linked-wt"
   subprocess.run(["git","worktree","add","-b","wt-branch",str(wt)],cwd=primary,check=True,capture_output=True)
   env_wt={
**os.environ,
"CHAOS_ENGINE_USER_DIR":str(user_dir),
"CHAOS_ENGINE_STATE_DIR":str(state_dir),
"CHAOS_ENGINE_HOOK_LAYER":"user",
"CHAOS_ENGINE_PROJECT_DIR":str(wt),
"CHAOS_ENGINE_STORE_REGISTRY":str(base/"registry"),
"TMPDIR":str(base/"tmp"),"TEMP":str(base/"tmp"),"TMP":str(base/"tmp"),
}
   env_wt.pop("CHAOS_ENGINE_TOOL_PY",None)
   digest=hashlib.sha256(os.path.normcase(str(primary.resolve())).encode()).hexdigest()[:12]
   data_graph=user_dir/"projects"/digest/"graphify-out"/"graph.json"
   _mk(data_graph.parent)
   _wt(data_graph, json.dumps({"nodes":[{"source_file":"src/booking.py"}]})+"\n")
   with mock.patch.dict(os.environ,env_wt,clear=False):
    self.assertEqual("ok",rj.project_index_state(wt))
   data_graph.unlink()
   prim_graph=primary/"graphify-out"/"graph.json"
   _mk(prim_graph.parent)
   _wt(prim_graph, json.dumps({"nodes":[{"source_file":"src/booking.py"}]})+"\n")
   with mock.patch.dict(os.environ,env_wt,clear=False):
    self.assertEqual("ok",rj.project_index_state(wt))
    rj._mark_session(wt,"s-wt-1267",owe=True)
   proc_wt=subprocess.run(
[sys.executable,str(guard)],
input=json.dumps({"hook_event_name":"Stop","cwd":str(wt),"session_id":"s-wt-1267","stop_hook_active":False}),
text=True,capture_output=True,env=env_wt,check=False,timeout=30,
)
   self.assertEqual(2,proc_wt.returncode,proc_wt.stdout+proc_wt.stderr)
   corrupt_repo=base/"repo-corrupt"
   _init_repo(corrupt_repo)
   (corrupt_repo/"graphify-out").mkdir(exist_ok=True)
   _wt(corrupt_repo/"graphify-out"/"graph.json", "{broken json")
   env_c={**env_wt,"CHAOS_ENGINE_PROJECT_DIR":str(corrupt_repo)}
   with mock.patch.dict(os.environ,env_c,clear=False):
    self.assertEqual("corrupt",rj.project_index_state(corrupt_repo))
    rj._mark_session(corrupt_repo,"s-corrupt-1267",owe=True)
   proc_c=subprocess.run(
[sys.executable,str(guard)],
input=json.dumps({"hook_event_name":"Stop","cwd":str(corrupt_repo),"session_id":"s-corrupt-1267","stop_hook_active":False}),
text=True,capture_output=True,env=env_c,check=False,timeout=30,
)
   self.assertEqual(2,proc_c.returncode,proc_c.stdout+proc_c.stderr)
   with mock.patch.dict(os.environ,env_c,clear=False):
    outcomes=json.loads(_rt(rj.receipt_path(corrupt_repo))).get("outcomes")or[]
   self.assertFalse(any(o.get("reason")=="graphify-cache-absent" for o in outcomes),outcomes)
 def test_receipt_tool_security_and_windows_shim_precedence(self)->None:
  """_receipt_tool rejects stem mismatch, symlinks, UNC, metachars; checks shared receipt & prefers .exe on nt."""
  stores=_load("ce_1267_stores_sec",HARNESS/"runtime"/"stores.py")
  from runtime import dependencies as deps
  with _TD()as td:
   base=Path(td)
   proj=base/"proj"
   proj.mkdir()
   user_dir=base/"user-data"
   bin_dir=base/"bin"
   bin_dir.mkdir()
   real_g=bin_dir/"graphify"
   _wt(real_g, "#!/bin/sh\necho ok\n")
   real_g.chmod(0o755)
   real_g_exe=bin_dir/"graphify.exe"
   _wt(real_g_exe, "#!/bin/sh\necho ok\n")
   real_g_exe.chmod(0o755)
   wrong_bin=bin_dir/"sh"
   _wt(wrong_bin, "#!/bin/sh\necho evil\n")
   wrong_bin.chmod(0o755)
   sym_g=bin_dir/"sym"/"graphify"
   sym_g.parent.mkdir()
   sym_g.symlink_to(real_g)
   env={"CHAOS_ENGINE_USER_DIR":str(user_dir)}
   for bad in(str(wrong_bin),str(sym_g),r"\\server\share\graphify.exe",str(bin_dir/"graphify&calc.cmd")):
    _write_user_receipt(user_dir,{"graphify":bad})
    with mock.patch.dict(os.environ,env,clear=False):
     self.assertIsNone(stores._receipt_tool("graphify",proj),bad)
   shared_dir=base/"shared"
   shared_receipt=_write_user_receipt(shared_dir,{"graphify":str(real_g)})
   (user_dir/".chaos-engine-dependencies.json").unlink()
   with mock.patch.dict(os.environ,env,clear=False),mock.patch.object(deps,"_shared_account_receipt",return_value=shared_receipt):
    self.assertEqual(str(real_g.resolve()),stores._receipt_tool("graphify",proj))
   _write_user_receipt(user_dir, {"graphify": f"  {real_g}  "})
   with mock.patch.dict(os.environ,env,clear=False),mock.patch.object(stores,"_is_windows_platform",return_value=True):
    self.assertEqual(str(real_g_exe.resolve()),stores._receipt_tool("graphify",proj))
 def test_1371_cache_write_and_unmutated_cross_repo_exempt(self)->None:
  """#1371: ~/.cache writes skip Graphify receipt in $HOME; unmutated crossRepos skip Stop block."""
  rj=_load("ce_1371_rj",HARNESS/"hooks"/"retrieve_justification.py")
  with _TD()as td:
   home=Path(td)/"home"
   cache_file=home/".cache"/"web-qa-wave.json"
   _mk(cache_file.parent)
   ws=home/"ws"; _init_repo(ws)
   clean_sib=home/"clean-sib"; _init_repo(clean_sib)
   dirty_sib=home/"dirty-sib"; _init_repo(dirty_sib)
   _wt(dirty_sib/"app.py","x=1\n")
   cache_repo=home/".cache"/"real-repo"; _init_repo(cache_repo)
   with mock.patch.object(rj,"_ce_safe_home",return_value=home):
    self.assertIsNone(rj.impact_edit_block_reason(project=home,event_name="PreToolUse",tool_name="Write",session_id="s1371",tool_input={"file_path":str(cache_file)}))
    self.assertIsNone(rj.impact_edit_block_reason(project=ws,event_name="PreToolUse",tool_name="Write",session_id="s1371",tool_input={"file_path":str(cache_file)}))
    self.assertIsNotNone(rj.impact_edit_block_reason(project=cache_repo,event_name="PreToolUse",tool_name="Write",session_id="s1371",tool_input={"file_path":str(cache_repo/"src"/"booking.py")}))
    self.assertIsNotNone(rj.impact_edit_block_reason(project=cache_repo/"src",event_name="PreToolUse",tool_name="Write",session_id="s1371",tool_input={"file_path":str(cache_repo/"src"/"booking.py")}))
   rj.record_cross_repo(ws,clean_sib,session_id="s1371")
   rj._mark_session(clean_sib,"s1371",owe=True)
   self.assertIsNone(rj.session_retrieve_gap(ws,"s1371"))
   rj.record_cross_repo(ws,clean_sib,session_id="s1371m",mutated=True)
   rj._mark_session(clean_sib,"s1371m",owe=True)
   self.assertIsNotNone(rj.session_retrieve_gap(ws,"s1371m"))
   rj.record_cross_repo(ws,dirty_sib,session_id="s1371")
   rj._mark_session(dirty_sib,"s1371",owe=True)
   gap=rj.session_retrieve_gap(ws,"s1371")
   self.assertIsNotNone(gap)
   self.assertIn(str(dirty_sib.resolve()),gap or "")
if __name__=="__main__":
 unittest.main()
