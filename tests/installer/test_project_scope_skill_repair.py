import importlib.util,json,os,shutil,sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
ROOT=Path(__file__).resolve().parents[2]
from runtime.repo_layout import installer_entry,manifest_path
SKILLS=tuple(f".{n}/skills/chaos-engine"for n in("claude","agents","grok"))
def _load():
 spec=importlib.util.spec_from_file_location("ce_sk",installer_entry(ROOT,"install.py"))
 mod=importlib.util.module_from_spec(spec)
 if spec.loader is None:raise RuntimeError("loader")
 spec.loader.exec_module(mod)
 return mod
INSTALL=_load()
def _account(spec):
 def acct(p,_sp,**_k):
  receipt={"schemaVersion":2,"scope":"user","components":{},"commands":{n:sys.executable for n in("memory-mcp","mempalace-mcp","node","python3")}}
  (p/".chaos-engine-dependencies.json").write_text(json.dumps(receipt),encoding="utf-8")
  return receipt
 return SimpleNamespace(load_specification=lambda _p:spec,install_account_dependencies=acct)
def test_skill_repair(tmp_path):
 p,h,d=tmp_path/"c",tmp_path/"h",tmp_path/"d"
 p.mkdir();h.mkdir()
 sp=json.loads(manifest_path(ROOT,"dependencies.json").read_text(encoding="utf-8"))
 real=INSTALL.load_installed_controller
 def load(root,name):
  ctl=real(root,name)
  if name=="hosts":
   def refuse(*_a,**_k):
    raise AssertionError("install_with_dependencies called activate_detected_plugins under pytest")
   ctl.activate_detected_plugins=refuse
  return ctl
 def install():
  P=mock.patch.object
  with P(INSTALL,"load_dependency_controller",return_value=_account(sp)),P(INSTALL.shutil,"which",return_value=None),P(INSTALL,"load_installed_controller",side_effect=load):
   INSTALL.install_with_dependencies(p,ROOT,"1"*40,with_maven_tools=False)
 m={"USER_HOME":h,"USER_DIR":d,"CONFIG_HOME":tmp_path/"config","STATE_DIR":tmp_path/"state","CACHE_DIR":tmp_path/"cache"};env={f"CHAOS_ENGINE_{k}":str(v)for k,v in m.items()};env["GROK_HOME"]=str(h/".grok")
 with mock.patch.dict(os.environ,env):
  install()
  got=[p/rel for rel in SKILLS if(p/rel).is_dir()]
  assert len(got)>=2,[p.name for p in got]
  for path in got:
   shutil.rmtree(path)
   assert not path.exists()
  install()
  ok=INSTALL.load_installed_controller(p/".chaos-engine","hosts").verify(p,core_commit="1"*40)
  assert ok["status"]=="healthy"
  assert(ok.get("mismatches")or[])==[]
  for path in got:
   assert(path/"SKILL.md").is_file(),path
  assert[p for p in p.rglob("*")if"chaos-engine-write-claim"in p.name]==[]
  for base in(h,d):
   if not base.exists():continue
   leaked=[p for p in base.rglob("SKILL.md")if p.parent.name=="chaos-engine"and p.parent.parent.name=="skills"]
   assert leaked==[]
  assert[p for p in p.rglob("*")if p.is_dir()and p.name=="chaos-engine-user"]==[]
