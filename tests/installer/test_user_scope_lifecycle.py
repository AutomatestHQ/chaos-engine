U="utf-8"
import contextlib,io,json,os,shutil,subprocess,sys,unittest.mock as mock
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]
from runtime.repo_layout import installer_entry,runtime_root
from runtime.user_layer import CURSOR_EVENTS,LIFECYCLE,_is_ce_user_command,install_user_layer
from tests.scripts.test_chaos_engine_bootstrap import copy_tracked_source, load as load_bootstrap
A,B,C,PROJECT="a"*40,"b"*40,"c"*40,"1"*40
FOREIGN,STALE="./my-custom-hook.sh","/opt/chaos-engine/launch.py claude PreToolUse"
_PROBE={"hook_event_name":"PreToolUse","tool_name":"Read","tool_input":{"file_path":"README.md"}}
READ,SESSION=json.dumps(_PROBE),json.dumps({"session_id":"sess-1",**_PROBE})
STAGES=("Resolve source","Download source","Install core","Activate clients","Verify installation")
_CLEAR=("CI","CE_HOOK_TRACE",*(f"CHAOS_ENGINE_{n}"for n in"MODE SCOPE VERSION BRANCH REPOSITORY DRY_RUN NO_INPUT SKIP_TOOLS CONSUMER HOST JSON QUIET USER_HOSTS HOOK_LAYER USER_PAYLOAD OFFLINE".split()))
def _rmtree_ro(path):
 if path.exists():
  def _on_err(fn,p,exc):
   os.chmod(p,0o700)
   fn(p)
  shutil.rmtree(path,onexc=_on_err)if sys.version_info>=(3,12)else shutil.rmtree(path,onerror=_on_err)
def _load(name,path):
 import importlib.util
 spec=importlib.util.spec_from_file_location(name,path)
 if spec is None or spec.loader is None:
  raise RuntimeError(f"cannot load {path}")
 module=importlib.util.module_from_spec(spec)
 sys.modules[name]=module
 spec.loader.exec_module(module)
 return module
@pytest.fixture(scope="module")
def bootstrap():
 return load_bootstrap()
@pytest.fixture(scope="module")
def installer():
 return _load("ce_user_scope_lifecycle_install",installer_entry(ROOT,"install.py"))
@pytest.fixture(scope="module")
def hosts():
 return _load("ce_user_scope_lifecycle_hosts",runtime_root(ROOT)/"hosts.py")
@pytest.fixture(scope="module")
def src(tmp_path_factory):
 dest=tmp_path_factory.mktemp("clean-source")
 copy_tracked_source(ROOT,dest)
 assert not(dest/"entities.json").exists()
 assert(dest/"harness/skills/chaos-engine/SKILL.md").is_file()
 return dest
class _Cell:
 def __init__(self,root):
  self.p,self.h,self.d=root/"project",root/"home",root/"data"
  self.config,self.s,self.cache=root/"config",root/"state",root/"cache"
  self.p.mkdir();self.h.mkdir();self.d.mkdir()
 def overlay(self):
  h=self.h
  m=(("USER_HOME",h),("USER_DIR",self.d),("CONFIG_HOME",self.config),("STATE_DIR",self.s),("CACHE_DIR",self.cache))
  env={f"CHAOS_ENGINE_{k}":str(v)for k,v in m}
  env.update(CHAOS_ENGINE_OFFLINE="1",CODEX_HOME=str(h/".codex"),COPILOT_HOME=str(h/".copilot"),GROK_HOME=str(h/".grok"))
  return env
def _json_result(o):
 text=o.strip()
 try:
  return json.loads(text)
 except json.JSONDecodeError:
  for line in reversed(text.splitlines()):
   if line.startswith("{"):
    return json.loads(line)
  raise
def _shim(data):
 return data/"bin"/("chaosengine-harness.cmd"if os.name=="nt"else"chaosengine-harness")
def _hook(path,body):
 path.parent.mkdir(parents=True,exist_ok=True)
 path.write_text(json.dumps(body)+"\n",encoding=U)
def _ce_count(node):
 if isinstance(node,dict):
  command=node.get("command")
  return(1 if isinstance(command,str)and _is_ce_user_command(command)else 0)+sum(map(_ce_count,node.values()))
 return sum(map(_ce_count,node))if isinstance(node,list)else 0
def _one_ce(doc,events):
 for event in events:
  assert _ce_count(doc["hooks"][event])==1,(event,doc["hooks"][event])
def _argv(project,*flags):
 return["--project",str(project),"--repository","Example/Project",*flags,"--skip-tools","--json"]
def _help_argv(shim):
 return["cmd","/d","/c","call",str(shim),"--help"]if os.name=="nt"else[str(shim),"--help"]
class Life:
 @contextlib.contextmanager
 def isolated(self,b,c):
  overlay=c.overlay()
  keys=set(overlay)|set(_CLEAR)|{n for n,_ in b.IMPLICIT_CLIENT_SIGNALS}
  saved={k:os.environ.get(k)for k in keys}
  try:
   os.environ.update(overlay)
   for k in keys-overlay.keys():
    os.environ.pop(k,None)
   yield overlay
  finally:
   for k,v in saved.items():
    os.environ.pop(k,None)if v is None else os.environ.__setitem__(k,v)
 def run(self,b,av,*,commit,source,verify_error=None):
  def download(*_a,**_k):
   download.last_root_layout=False
   download.last_actions=[]
   return source
  out,err=io.StringIO(),io.StringIO()
  P=mock.patch.object
  ps=[P(b,"resolve_latest",return_value=(commit,"main")),P(b,"download_source",download),P(b,"_prepare_shaft_addons",return_value=None),P(b.sys,"argv",["bootstrap.py",*av]),P(b.sys,"stdout",out),P(b.sys,"stderr",err)]
  if verify_error is not None:
   real=b.load_installer
   def load_installer(src):
    inst=real(src)
    P(inst,"_verify_user_scope_install",side_effect=verify_error).start()
    return inst
   ps.append(P(b,"load_installer",load_installer))
  with contextlib.ExitStack()as stack:
   for patch in ps:
    stack.enter_context(patch)
   return b.main(),out.getvalue(),err.getvalue()
 def proc(self,av,cwd,env,data=None):
  child={k:v for k,v in env.items()if k not in("CE_HOOK_TRACE","CHAOS_ENGINE_HOOK_LAYER","CHAOS_ENGINE_USER_PAYLOAD")}
  kw=dict(text=True,capture_output=True,cwd=cwd,env=child,check=False,timeout=60)
  if data is not None:
   kw["input"]=data
  return subprocess.run(av,**kw)
 def snap(self,root):
  found={}
  for path in root.rglob("*"):
   if path.is_symlink():
    continue
   rel=path.relative_to(root).as_posix()
   if path.is_file():
    st=path.stat();found[rel]=(st.st_mtime_ns,st.st_size)
   elif path.is_dir():
    found[rel]=(-1,-1)
  return found
 def same(self,bf,after):
  added,removed=sorted(set(after)-set(bf)),sorted(set(bf)-set(after))
  changed=sorted(k for k in bf.keys()&after.keys()if bf[k]!=after[k])
  assert not added and not removed and not changed,{"added":added[:30],"removed":removed[:30],"changed":changed[:30]}
def test_fresh_user_scope(bootstrap,tmp_path):
 life,c=Life(),_Cell(tmp_path)
 with life.isolated(bootstrap,c)as env:
  code,o,e=life.run(bootstrap,_argv(c.p,"--scope","user"),commit=A,source=ROOT)
  assert code==0,e
  r=_json_result(o)
  assert r["status"]=="installed"
  assert r["scope"]=="user"
  assert list(c.p.iterdir())==[]
  plain_argv=[a for a in _argv(c.p,"--scope","user")if a!="--json"]
  code_p,o_p,e_p=life.run(bootstrap,plain_argv,commit=A,source=ROOT)
 assert code_p==0,e_p
 assert"Global (user"in e_p and"Open your AI coding host in this folder"in e_p
 assert"bin/chaosengine-harness"not in e_p
 assert list(c.p.iterdir())==[]
 rc,ln,shim=c.d/"user-receipt.json",c.d/"current/launch.py",_shim(c.d)
 assert rc.is_file()
 assert ln.is_file()
 assert shim.is_file()
 assert(c.d/"payload"/A/"install.py").is_file()
 assert json.loads(rc.read_text(encoding=U))["scope"]=="user"
 rd=json.dumps(json.loads((c.s/"install-trace.json").read_text(encoding=U)).get("trace"))
 for stage in STAGES:
  assert stage in rd,stage
 pb=life.proc([sys.executable,str(ln),"claude","PreToolUse","--layer","user"],c.p,env,READ)
 assert pb.returncode==0,pb.stderr+pb.stdout
 assert"Traceback"not in pb.stderr
 hp=life.proc(_help_argv(shim),c.p,env)
 assert hp.returncode==0,hp.stderr+hp.stdout
 assert"Traceback"not in(hp.stderr+hp.stdout)
 assert list(c.p.iterdir())==[]
 assert(c.h/".claude/settings.json").is_file()
 rules=c.h/".grok/rules/chaos-engine-user.md"
 assert rules.is_file()
 assert rules.stat().st_size>0
def test_user_scope_upgrade(bootstrap,tmp_path):
 life,c=Life(),_Cell(tmp_path)
 gp,fr={"hooks":[{"type":"command","command":STALE}],"matcher":"*"},{"command":FOREIGN}
 _hook(c.h/".claude/settings.json",{"hooks":{"PreToolUse":[gp,fr]}})
 _hook(c.h/".codex/hooks.json",{"hooks":{"PreToolUse":[gp,fr]}})
 _hook(c.h/".cursor/hooks.json",{"version":1,"hooks":{"preToolUse":[{"command":STALE},fr]}})
 _hook(c.h/".grok/hooks/chaos-engine-user.json",{"hooks":{"PreToolUse":[gp]}})
 leg=c.h/".config/opencode/plugins/chaos-engine-user.js"
 leg.parent.mkdir(parents=True,exist_ok=True)
 leg.write_text("legacy\n",encoding=U)
 with life.isolated(bootstrap,c)as env:
  for commit in(A,B,C):
   r=install_user_layer(home=c.h,project=c.p,source=ROOT,commit=commit,hosts=("claude","codex","cursor","grok","opencode"),hooks=True)
   assert r["status"]=="installed"
  hp=life.proc(_help_argv(_shim(c.d)),c.p,env)
 assert hp.returncode==0,hp.stderr+hp.stdout
 assert(c.d/"payload"/C/"packs/java/installer.py").is_file()
 ld=lambda rel:json.loads((c.h/rel).read_text(encoding=U))
 claude,codex,cursor,grok=ld(".claude/settings.json"),ld(".codex/hooks.json"),ld(".cursor/hooks.json"),ld(".grok/hooks/chaos-engine-user.json")
 _one_ce(claude,LIFECYCLE)
 _one_ce(codex,LIFECYCLE)
 _one_ce(cursor,list(dict.fromkeys(CURSOR_EVENTS.values())))
 _one_ce(grok,LIFECYCLE)
 for doc in(claude,codex,cursor):
  assert FOREIGN in json.dumps(doc)
  assert STALE not in json.dumps(doc)
 assert STALE not in json.dumps(grok)
 assert not leg.exists()
 assert(c.h/".config/opencode/plugins/chaos-engine-user/index.js").is_file()
 assert{p.name for p in(c.d/"payload").iterdir()if p.is_dir()}=={B,C}
 assert json.loads((c.d/"user-receipt.json").read_text(encoding=U))["commit"]==C
 assert list(c.p.iterdir())==[]
def test_user_scope_coexistence(bootstrap,installer,src,tmp_path):
 life,c=Life(),_Cell(tmp_path)
 installer.install(c.p,src,PROJECT)
 assert(c.p/".chaos-engine/install.py").is_file()
 assert(c.p/".chaos-engine/hooks/launch.py").is_file()
 st=c.p/".claude/settings.json"
 if not st.exists():
  _hook(st,{"hooks":{}})
 layer=c.p/".chaos-engine-state/sessions/sess-1.layer"
 layer.parent.mkdir(parents=True,exist_ok=True)
 layer.write_text("project\n",encoding=U)
 bf=life.snap(c.p)
 with life.isolated(bootstrap,c)as env:
  code,o,e=life.run(bootstrap,_argv(c.p,"--scope","user"),commit=B,source=src)
 assert code==0,e
 r=_json_result(o)
 assert r["status"]=="installed"
 assert r["scope"]=="user"
 assert r["coexistence"]=="project-wins"
 life.same(bf,life.snap(c.p))
 pb=life.proc([sys.executable,str(c.d/"current/launch.py"),"claude","PreToolUse","--layer","user"],c.p,env,SESSION)
 assert pb.returncode==0,pb.stderr+pb.stdout
 ls=[line for line in pb.stdout.splitlines()if line.strip()]
 assert len(ls)<=1
 if ls:
  assert json.loads(ls[0])=={}
 assert"Traceback"not in pb.stderr
def test_migrate_to_user(bootstrap,installer,hosts,src,tmp_path):
 life,c=Life(),_Cell(tmp_path)
 installer.install(c.p,src,PROJECT)
 hosts.install(c.p,core_commit=PROJECT)
 assert(c.p/".chaos-engine").is_dir()
 assert(c.p/".chaos-engine-hosts.json").is_file()
 cu=c.p/".chaos-engine-user/custom.md"
 cu.parent.mkdir(parents=True,exist_ok=True)
 cu.write_text("keep-me\n",encoding=U)
 av=_argv(c.p,"--migrate-to-user","--yes")
 with life.isolated(bootstrap,c):
  failed,_stdout,e=life.run(bootstrap,av,commit=A,source=src,verify_error=RuntimeError("verify failed"))
 assert failed!=0,e
 assert"verify failed"in e
 assert(c.p/".chaos-engine").is_dir()
 assert(c.p/".chaos-engine-hosts.json").is_file()
 assert cu.read_text(encoding=U)=="keep-me\n"
 with life.isolated(bootstrap,c):
  code,o,e=life.run(bootstrap,av,commit=B,source=src)
 assert code==0,e
 r=_json_result(o)
 assert r["status"]=="installed"
 assert r["scope"]=="user"
 assert r.get("migratedFromProject")is True
 assert(c.d/"user-receipt.json").is_file()
 assert(c.d/"current/launch.py").is_file()
 assert not(c.p/".chaos-engine").exists()
 assert not(c.p/".chaos-engine-hosts.json").exists()
 assert cu.read_text(encoding=U)=="keep-me\n"
def test_macos_path_absent(monkeypatch):
 m=_load("ce_launch_path",ROOT/"harness/hooks/launch.py")
 monkeypatch.setattr(sys,"platform","darwin")
 monkeypatch.delenv("PATH",raising=False)
 monkeypatch.setattr(m.pathlib.Path,"is_dir",lambda _p:True)
 m._prepend_macos_path_if_needed()
 assert"/opt/homebrew/bin"in os.environ["PATH"]
def test_issue_655_user_only_skills_doctor_gates_and_stores_cwd(bootstrap,installer,tmp_path,monkeypatch):
 life,c=Life(),_Cell(tmp_path)
 repo=c.p/"consumer";repo.mkdir(parents=True)
 subprocess.run(["git","init","-q",str(repo)],check=True,capture_output=True)
 with life.isolated(bootstrap,c)as env:
  code,o,e=life.run(bootstrap,_argv(repo,"--scope","user"),commit=A,source=ROOT)
  assert code==0,e
  pay=c.d/"payload"/A
  assert(pay/"skills/explore/SKILL.md").is_file()
  from runtime import mcp_policy,user_layer
  assert mcp_policy.user_skill_collision_error(c.h)is None
  expected_skills={p.parent.name for p in(ROOT/"harness/skills").glob("*/SKILL.md")}
  skills=user_layer.list_user_skills(repo,data=c.d)
  assert set(skills)==expected_skills and"explore"in skills
  doc=subprocess.run([sys.executable,str(pay/"install.py"),"doctor","--project",str(repo),"--scope","user","--json"],cwd=repo,env=env,capture_output=True,text=True,check=False)
  assert doc.returncode==0,doc.stderr+doc.stdout
  dj=_json_result(doc.stdout)
  assert dj["status"]=="healthy"and dj["scope"]=="user"and dj["skillsCount"]==len(expected_skills)
  auto_doc=subprocess.run([sys.executable,str(pay/"install.py"),"doctor","--project",str(repo),"--json"],cwd=repo,env=env,capture_output=True,text=True,check=False)
  assert auto_doc.returncode==0 and _json_result(auto_doc.stdout)["scope"]=="user"
  link=repo/".chaos-engine-state/user-link.json";link.parent.mkdir(parents=True,exist_ok=True)
  link.write_text(json.dumps({"scope":"user"})+"\n",encoding=U)
  deny_res=life.proc([sys.executable,str(c.d/"current/launch.py"),"claude","PreToolUse"],repo,env,json.dumps({"hook_event_name":"PreToolUse","tool_name":"Edit","tool_input":{"file_path":"app.py"},"session_id":"u655","cwd":str(repo)}))
  assert deny_res.returncode==2 and any(k in deny_res.stderr for k in("rung=direct","ChaosEngine","Impact receipt missing","entry gate"))
  st=life.proc([sys.executable,str(pay/"tool.py"),"stores","status"],repo,env)
  assert"payload"not in st.stdout.lower()or str(repo)in st.stdout
  st_flag=life.proc([sys.executable,str(pay/"tool.py"),"stores","status","--project",str(repo)],c.d,env)
  assert st_flag.returncode in(0,1)
  (repo/".chaos-engine/skills/explore").mkdir(parents=True)
  (repo/".chaos-engine/skills/explore/SKILL.md").write_text("# local\n",encoding=U)
  assert user_layer.resolve_user_skill("explore",project=repo,data=c.d)==repo/".chaos-engine/skills/explore/SKILL.md"
 monkeypatch.delenv("CHAOS_ENGINE_USER_DIR",raising=False)
 launch_mod=_load("ce_launch_655",ROOT/"harness/hooks/launch.py")
 monkeypatch.setattr(sys,"platform","win32");monkeypatch.setenv("LOCALAPPDATA",str(tmp_path/"local"))
 assert launch_mod._user_data_dir()==tmp_path/"local/chaos-engine"
 monkeypatch.setattr(sys,"platform","darwin");monkeypatch.setenv("CHAOS_ENGINE_USER_HOME",str(tmp_path/"mac"))
 assert launch_mod._user_data_dir()==tmp_path/"mac/Library/Application Support/chaos-engine"
def test_issue_769_doctor_user_scope_reports_origin_drift_only_in_harness_checkout(tmp_path,monkeypatch):
 from runtime import user_layer
 root=tmp_path/"ce"
 user_dir=root/"user-data";user_dir.mkdir(parents=True)
 monkeypatch.setenv("CHAOS_ENGINE_USER_DIR",str(user_dir))
 harness_repo=root/"harness-repo"
 subprocess.run(["git","init","-q","-b","main",str(harness_repo)],check=True,capture_output=True)
 subprocess.run(["git","-C",str(harness_repo),"config","user.email","ce@example.com"],check=True)
 subprocess.run(["git","-C",str(harness_repo),"config","user.name","CE"],check=True)
 (harness_repo/"harness").mkdir()
 (harness_repo/"harness/tool.py").write_text("# tool\n",encoding=U)
 (harness_repo/"harness/hooks").mkdir(parents=True)
 (harness_repo/"harness/hooks/guard.py").write_text("# guard\n",encoding=U)
 subprocess.run(["git","-C",str(harness_repo),"add","."],check=True)
 subprocess.run(["git","-C",str(harness_repo),"commit","-q","-m","base"],check=True)
 stale_sha=subprocess.check_output(["git","-C",str(harness_repo),"rev-parse","HEAD"],text=True).strip()
 (harness_repo/"README.md").write_text("ahead\n",encoding=U)
 subprocess.run(["git","-C",str(harness_repo),"add","README.md"],check=True)
 subprocess.run(["git","-C",str(harness_repo),"commit","-q","-m","ahead"],check=True)
 origin_sha=subprocess.check_output(["git","-C",str(harness_repo),"rev-parse","HEAD"],text=True).strip()
 subprocess.run(["git","-C",str(harness_repo),"update-ref","refs/remotes/origin/main",origin_sha],check=True)
 payload_dir=user_dir/"payload"/stale_sha
 (payload_dir/"hooks").mkdir(parents=True);(payload_dir/"skills/chaos-engine").mkdir(parents=True);(payload_dir/"scripts/ci").mkdir(parents=True)
 (payload_dir/"hooks/guard.py").write_text("# guard\n",encoding=U);(payload_dir/"tool.py").write_text("# tool\n",encoding=U)
 for _ci in("chaos_engine_harness_eval_suite.py","ce_version.py","env_doctor.py"):
  (payload_dir/"scripts/ci"/_ci).write_text("# ci\n",encoding=U)
 (payload_dir/"skills/chaos-engine/SKILL.md").write_text("# s\n",encoding=U)
 (user_dir/"current").mkdir();(user_dir/"current/launch.py").write_text("# l\n",encoding=U)
 (user_dir/"bin").mkdir();(user_dir/"bin"/("chaosengine-harness.cmd" if os.name=="nt" else "chaosengine-harness")).write_text("#!/bin/sh\n",encoding=U)
 (user_dir/"user-receipt.json").write_text(json.dumps({"commit":stale_sha,"files":[]}),encoding=U)
 doc=user_layer.doctor_user_scope(project=harness_repo,probe_hooks=False)
 assert doc["components"]["core"]["status"]=="healthy"
 (payload_dir/"scripts/ci/ce_version.py").unlink()
 assert user_layer.doctor_user_scope(project=harness_repo,probe_hooks=False)["components"]["core"]["status"]=="recovery-required"
 (payload_dir/"scripts/ci/ce_version.py").write_text("# ci\n",encoding=U)
 assert"origin-drift"in doc["components"]
 drift=doc["components"]["origin-drift"]
 assert drift["status"]=="advisory"and drift["behind"]==1 and stale_sha in drift["detail"]and origin_sha in drift["detail"]
 consumer_repo=root/"consumer"
 subprocess.run(["git","init","-q","-b","main",str(consumer_repo)],check=True,capture_output=True)
 subprocess.run(["git","-C",str(consumer_repo),"config","user.email","ce@example.com"],check=True)
 subprocess.run(["git","-C",str(consumer_repo),"config","user.name","CE"],check=True)
 (consumer_repo/"app.txt").write_text("hi\n",encoding=U)
 subprocess.run(["git","-C",str(consumer_repo),"add","app.txt"],check=True)
 subprocess.run(["git","-C",str(consumer_repo),"commit","-q","-m","c"],check=True)
 c_sha=subprocess.check_output(["git","-C",str(consumer_repo),"rev-parse","HEAD"],text=True).strip()
 subprocess.run(["git","-C",str(consumer_repo),"update-ref","refs/remotes/origin/main",c_sha],check=True)
 c_doc=user_layer.doctor_user_scope(project=consumer_repo,probe_hooks=False)
 assert"origin-drift"not in c_doc["components"]
def _seed_all_eight_host_hooks(project,hosts,surfaces):
 agy=project/".agents/hooks.json"
 agy.parent.mkdir(parents=True,exist_ok=True)
 agy.write_text(json.dumps({"my-linter":{"PostToolUse":[{"matcher":"edit_file","hooks":[{"type":"command","command":"./lint.sh"}]}]}},indent=2)+"\n",encoding=U)
 cur=project/".cursor/hooks.json"
 cur.parent.mkdir(parents=True,exist_ok=True)
 cur.write_text(json.dumps({"version":1,"hooks":{"preToolUse":[{"command":"./foreign-cursor.sh"}]}},indent=2)+"\n",encoding=U)
 foreign_oc=project/".opencode/plugins/foreign.js"
 foreign_oc.parent.mkdir(parents=True,exist_ok=True)
 foreign_oc.write_text("// foreign plugin\n",encoding=U)
 for rel,ev in((".claude/settings.json","PreToolUse"),(".codex/hooks.json","Stop"),(".grok/hooks/lifecycle.json","PreToolUse"),(".gemini/settings.json","BeforeTool")):
  fp=project/rel
  fp.parent.mkdir(parents=True,exist_ok=True)
  doc={"hooks":{ev:[{"hooks":[{"type":"command","command":f"./foreign-{ev}.sh"}]}]}}
  if rel==".claude/settings.json":
   doc["permissions"]={"allow":["Read"]}
  fp.write_text(json.dumps(doc,indent=2)+"\n",encoding=U)
 gh_foreign=project/".github/hooks/foreign.json"
 gh_foreign.parent.mkdir(parents=True,exist_ok=True)
 gh_foreign.write_text('{"keep":true}\n',encoding=U)
 hosts.install(project,core_commit=PROJECT)
 surfaces.install_cursor(project)
 surfaces.install_opencode(project,mirror_skills=False)
 surfaces.install_antigravity(project)
 (project/".opencode/plugins/chaos-engine-receipt.js").write_text("// ChaosEngine research-receipt shim\n",encoding=U)
def _assert_foreign_hooks_kept_and_ce_gone(project):
 from runtime import hook_surfaces as hs,hosts as ho
 assert not(project/".chaos-engine-hosts.json").exists()
 assert not(project/".github/hooks/chaos-engine.json").exists()
 assert(project/".github/hooks/foreign.json").is_file()
 assert not(project/".opencode/plugins/chaos-engine/index.js").exists()
 assert not(project/".opencode/plugins/chaos-engine-receipt.js").exists()
 assert(project/".opencode/plugins/foreign.js").is_file()
 agy_doc=json.loads((project/".agents/hooks.json").read_text(encoding=U))
 assert set(agy_doc)=={"my-linter"}
 cur_doc=json.loads((project/".cursor/hooks.json").read_text(encoding=U))
 assert[e["command"]for e in cur_doc["hooks"]["preToolUse"]]==["./foreign-cursor.sh"]
 for rel,ev in((".claude/settings.json","PreToolUse"),(".codex/hooks.json","Stop"),(".grok/hooks/lifecycle.json","PreToolUse"),(".gemini/settings.json","BeforeTool")):
  raw=(project/rel).read_bytes()
  doc=json.loads(raw.decode(U))
  assert not any(ho.chaos_hook_command(h.get("command"))for gs in doc.get("hooks",{}).values()for g in gs for h in g.get("hooks",[]))
  assert any(h.get("command")==f"./foreign-{ev}.sh"for g in doc["hooks"][ev]for h in g["hooks"])
  if rel==".claude/settings.json":
   assert doc["permissions"]=={"allow":["Read"]}
 assert not any(hs._owned_command(e)for e in cur_doc["hooks"].get("preToolUse",[]))
def test_issue_915_install_py_migrate_to_user_tears_down_project_and_clears_coexistence(bootstrap,installer,hosts,src,tmp_path):
 from runtime import hook_surfaces as surfaces
 life,c=Life(),_Cell(tmp_path)
 subprocess.run(["git","init","-q",str(c.p)],check=True,capture_output=True)
 installer.install(c.p,src,PROJECT)
 hosts.install(c.p,core_commit=PROJECT)
 surfaces.install_antigravity(c.p)
 cu=c.p/".chaos-engine-user/custom.md"
 cu.parent.mkdir(parents=True,exist_ok=True)
 cu.write_text("keep-me\n",encoding=U)
 args=installer.parser().parse_args(["install","--project",str(c.p),"--source",str(src),"--commit",A,"--migrate-to-user","--skip-tools","--yes","--json"])
 with life.isolated(bootstrap,c):
  r=installer._run_install_command(args,None,None)
 assert isinstance(r,dict)
 assert r["status"]=="installed"and r["scope"]=="user"
 assert args._resolved_scope=="user"and args._user_scope is True and args._explicit_scope is True
 assert r.get("migratedFromProject")is True and"coexistence"not in r
 assert not(c.p/".chaos-engine").exists()
 assert not(c.p/".chaos-engine-hosts.json").exists()
 assert not(c.p/".agents/hooks.json").exists()
 assert not(c.p/".claude/settings.json").exists()
 assert cu.read_text(encoding=U)=="keep-me\n"
def test_issue_915_absent_core_self_heal_all_eight_hosts_and_doctor(bootstrap,installer,hosts,src,tmp_path):
 from runtime import git_hooks,hook_surfaces as surfaces,user_layer
 for mode in("self-heal","scope-user"):
  sub=tmp_path/mode;sub.mkdir()
  life,c=Life(),_Cell(sub)
  subprocess.run(["git","init","-q",str(c.p)],check=True,capture_output=True)
  with life.isolated(bootstrap,c):
   if mode=="self-heal":
    rc,out,err=life.run(bootstrap,_argv(c.p,"--scope","user"),commit=A,source=src)
    assert rc==0,(out,err)
    installer.install(c.p,src,PROJECT)
    _seed_all_eight_host_hooks(c.p,hosts,surfaces)
    _rmtree_ro(c.p/".chaos-engine")
    before_doc=user_layer.doctor_user_scope(project=c.p,probe_hooks=False)
    assert before_doc["status"]=="recovery-required"
    assert"orphan-project-hooks"in before_doc["components"]
    assert before_doc["components"]["orphan-project-hooks"]["status"]=="recovery-required"
    assert git_hooks.self_heal_cli(c.p,["--json"],ROOT/"harness/runtime/secret_guard.py")==0
    after_doc=user_layer.doctor_user_scope(project=c.p,probe_hooks=False)
    assert"orphan-project-hooks"not in after_doc["components"]
    assert after_doc["status"]=="healthy"
   else:
    installer.install(c.p,src,PROJECT)
    _seed_all_eight_host_hooks(c.p,hosts,surfaces)
    _rmtree_ro(c.p/".chaos-engine")
    args=installer.parser().parse_args(["install","--project",str(c.p),"--source",str(src),"--commit",A,"--scope","user","--skip-tools","--yes","--json"])
    res=installer._run_install_command(args,None,None)
    assert isinstance(res,dict)and res["status"]=="installed"and"coexistence"not in res
    assert res.get("healedOrphanHooks")
   _assert_foreign_hooks_kept_and_ce_gone(c.p)
def test_issue_915_install_uninstall_absent_core_prepares_and_heals_hosts(installer,hosts,src,tmp_path):
 from runtime import hook_surfaces as surfaces
 proj=tmp_path/"proj";proj.mkdir()
 subprocess.run(["git","init","-q",str(proj)],check=True,capture_output=True)
 installer.install(proj,src,PROJECT)
 _seed_all_eight_host_hooks(proj,hosts,surfaces)
 _rmtree_ro(proj/".chaos-engine")
 assert json.loads((proj/".chaos-engine-hosts.json").read_text(encoding=U))["phase"]=="installed"
 installer.uninstall_with_dependencies(proj)
 _assert_foreign_hooks_kept_and_ce_gone(proj)
def test_issue_1346_upgrade_source_missing_root_fails_closed(bootstrap,installer,hosts,src,tmp_path):
 from runtime import user_layer
 sub=tmp_path/"rsi1346";sub.mkdir()
 life,c=Life(),_Cell(sub)
 subprocess.run(["git","init","-q",str(c.p)],check=True,capture_output=True)
 with life.isolated(bootstrap,c):
  rc,out,err=life.run(bootstrap,_argv(c.p,"--scope","user"),commit=A,source=src)
  assert rc==0,(out,err)
  receipt_path=user_layer.data_dir()/"user-receipt.json"
  before_receipt=receipt_path.read_text(encoding=U) if receipt_path.is_file() else ""
  def _ginit(repo_dir):
   subprocess.run(["git","init","-q",str(repo_dir)],check=True,capture_output=True)
   subprocess.run(["git","-C",str(repo_dir),"config","user.email","t@example.invalid"],check=True,capture_output=True)
   subprocess.run(["git","-C",str(repo_dir),"config","user.name","T"],check=True,capture_output=True)
   subprocess.run(["git","-C",str(repo_dir),"commit","--allow-empty","-qm","init"],check=True,capture_output=True)
   return subprocess.check_output(["git","-C",str(repo_dir),"rev-parse","HEAD"],text=True).strip()
  non_git_pin=sub/"non_git_no_commit";non_git_pin.mkdir()
  with pytest.raises(ValueError,match="pin-required"):
   installer._install_user_scope(installer.parser().parse_args(["upgrade","--project",str(c.p),"--source",str(non_git_pin),"--scope","user"]))
  bad_src=sub/"fake-repo"/"harness";bad_src.mkdir(parents=True)
  (bad_src/"tool.py").write_text("# stub\n",encoding=U)
  (sub/"fake-repo"/"install.py").write_text("# root\n",encoding=U)
  (sub/"fake-repo"/"installer").mkdir()
  _ginit(sub/"fake-repo")
  args=installer.parser().parse_args(["upgrade","--project",str(c.p),"--source",str(bad_src),"--scope","user"])
  with pytest.raises(ValueError) as exc:
   installer._install_user_scope(args)
  msg=str(exc.value)
  assert "invalid-upgrade-source" in msg and "install.py" in msg and "installer/" in msg
  assert str(sub/"fake-repo") in msg
  for label,setup in (
   ("symlink_file",lambda r:(os.symlink(sub/"fake-repo"/"install.py",r/"install.py"),(r/"installer").mkdir())),
   ("symlink_dir",lambda r:((r/"install.py").write_text("# x\n",encoding=U),os.symlink(sub/"fake-repo"/"installer",r/"installer"))),
   ("wrong_kind",lambda r:((r/"install.py").mkdir(),(r/"installer").write_text("# x\n",encoding=U))),
  ):
   br=sub/label;br.mkdir();setup(br);bsha=_ginit(br)
   bargs=installer.parser().parse_args(["upgrade","--project",str(c.p),"--source",str(br),"--scope","user"])
   with pytest.raises(ValueError,match="invalid-upgrade-source"):
    installer._install_user_scope(bargs)
   cargs=installer.parser().parse_args(["upgrade","--project",str(c.p),"--source",str(br),"--commit",bsha,"--allow-dirty","--scope","user"])
   with pytest.raises(ValueError,match="invalid-upgrade-source"):
    installer._guided_pin(cargs)
  broken_ln=sub/"broken_src";os.symlink(sub/"does-not-exist",broken_ln)
  file_src=sub/"file_src";file_src.write_text("# not a dir\n",encoding=U)
  for bad_entry in (broken_ln,file_src):
   with pytest.raises(ValueError,match="invalid-upgrade-source"):
    installer.validate_upgrade_source_root(bad_entry)
  unr_src=sub/"unreadable_src";unr_src.mkdir()
  (unr_src/"install.py").write_text("# x\n",encoding=U);(unr_src/"installer").mkdir()
  usha=_ginit(unr_src)
  os.chmod(unr_src/"install.py",0)
  unr_dir=sub/"unreadable_dir";unr_dir.mkdir()
  (unr_dir/"install.py").write_text("# x\n",encoding=U);(unr_dir/"installer").mkdir()
  _ginit(unr_dir)
  os.chmod(unr_dir/"installer",0)
  unr_parent=sub/"unreadable_parent";unr_child=unr_parent/"child"
  unr_child.mkdir(parents=True);(unr_parent/"install.py").write_text("# x\n",encoding=U);(unr_parent/"installer").mkdir()
  os.chmod(unr_parent,0)
  try:
   if hasattr(os,"geteuid") and os.geteuid()!=0:
    uargs=installer.parser().parse_args(["upgrade","--project",str(c.p),"--source",str(unr_src),"--scope","user"])
    with pytest.raises(ValueError,match="invalid-upgrade-source"):
     installer._install_user_scope(uargs)
    ucargs=installer.parser().parse_args(["upgrade","--project",str(c.p),"--source",str(unr_src),"--commit",usha,"--allow-dirty","--scope","user"])
    with pytest.raises(ValueError,match="invalid-upgrade-source"):
     installer._guided_pin(ucargs)
    dargs=installer.parser().parse_args(["upgrade","--project",str(c.p),"--source",str(unr_dir),"--scope","user"])
    with pytest.raises(ValueError,match="invalid-upgrade-source"):
     installer._install_user_scope(dargs)
    pargs=installer.parser().parse_args(["upgrade","--project",str(c.p),"--source",str(unr_child),"--commit",A,"--scope","user"])
    with pytest.raises(ValueError) as pe:
     installer._install_user_scope(pargs)
    assert "invalid-upgrade-source" in str(pe.value)
    assert "--source <repo-root>" in str(pe.value) and f"--source {unr_parent}" not in str(pe.value)
    with pytest.raises(ValueError) as ve:
     installer.validate_upgrade_source_root(unr_child)
    assert "--source <repo-root>" in str(ve.value) and f"--source {unr_parent}" not in str(ve.value)
  finally:
   os.chmod(unr_src/"install.py",0o644)
   os.chmod(unr_dir/"installer",0o755)
   os.chmod(unr_parent,0o755)
  if receipt_path.is_file():
   assert receipt_path.read_text(encoding=U)==before_receipt

def test_issue_1351_user_path_wiring_doctor_and_uninstall(installer,tmp_path,monkeypatch,capsys):
 from runtime import upgrade_manifest as um, user_layer
 home=tmp_path/"home";data=tmp_path/"data";bindir=data/"bin"
 home.mkdir();bindir.mkdir(parents=True)
 shim=bindir/"chaosengine-harness";alias=bindir/"chaos-engine"
 shim.write_text("#!/bin/sh\necho ok-shim\n",encoding=U);shim.chmod(0o755)
 alias.write_text("#!/bin/sh\n# chaos-engine-alias-v1\nexec \"$(dirname \"$0\")/chaosengine-harness\" \"$@\"\n",encoding=U);alias.chmod(0o755)
 # Pre-existing user content in .bashrc must be preserved across install/reinstall/uninstall.
 bashrc=home/".bashrc";bashrc.write_text("export USER_CUSTOM=1\n",encoding=U);bashrc.chmod(0o644)
 (home/".config"/"fish").mkdir(parents=True)
 monkeypatch.setenv("HOME",str(home))
 monkeypatch.setenv("SHELL","/bin/zsh")
 monkeypatch.setenv("CHAOS_ENGINE_USER_DIR",str(data))
 # 1. Fresh install without --no-modify-path wires POSIX rc files (Windows returns manual instruction without touching rc files).
 args=installer.parser().parse_args(["install","--project",str(tmp_path),"--scope","user"])
 res=installer._publish_user_shim(str(shim),args,home=home,data_root=data)
 out=capsys.readouterr().out
 if os.name=="nt":
  assert res is not None and not res["modified"] and str(res["manual"]).startswith("Add ")
  assert um.remove_user_bin_path(home,data_root=data)==[]
  nm_args=installer.parser().parse_args(["install","--project",str(tmp_path),"--scope","user","--no-modify-path"])
  res_nm=installer._publish_user_shim(str(shim),nm_args,home=home,data_root=data)
  nm_out=capsys.readouterr().out
  assert res_nm is not None and not res_nm["modified"]
  assert "PATH unchanged (--no-modify-path)" in nm_out and "Add manually: Add " not in nm_out
  monkeypatch.setenv("PATH","C:\\Windows\\System32")
  cp=user_layer.doctor_user_scope(probe_hooks=False)["components"]["cli-path"]
  assert cp["status"]=="advisory" and cp["taskImpact"]=="optional" and cp["code"]=="CE_CLI_NOT_ON_PATH" and "fixNext" in cp
  monkeypatch.setenv("PATH",f"{bindir}{os.pathsep}C:\\Windows\\System32")
  assert "cli-path" not in user_layer.doctor_user_scope(probe_hooks=False)["components"]
  unclosed=f"{um.PATH_BLOCK_START}\nexport USER_IMPORTANT=1\n"
  assert "export USER_IMPORTANT=1" in um._replace_path_block(unclosed,f"{um.PATH_BLOCK_START}\nnew\n{um.PATH_BLOCK_END}\n")
  assert um._strip_path_block(unclosed)==(unclosed,False)
  with pytest.raises(ValueError,match="control character or colon"):
   um.format_path_export_line(tmp_path/"bad\npath",home)
  return
 assert res is not None and res["modified"]
 assert "Open a new shell" in out
 prof_txt=(home/".profile").read_text(encoding=U)
 bashrc_txt=bashrc.read_text(encoding=U)
 zshrc_txt=(home/".zshrc").read_text(encoding=U)
 zprof_txt=(home/".zprofile").read_text(encoding=U)
 fish_p=home/".config"/"fish"/"conf.d"/"chaos-engine.fish"
 assert um.PATH_BLOCK_START in prof_txt and str(bindir) in prof_txt
 assert "export USER_CUSTOM=1" in bashrc_txt and bashrc_txt.count(um.PATH_BLOCK_START)==1
 assert zshrc_txt.count(um.PATH_BLOCK_START)==1 and zprof_txt.count(um.PATH_BLOCK_START)==1
 assert fish_p.is_file() and "fish_add_path" in fish_p.read_text(encoding=U)
 # Verify real bash/zsh login shells and rc sourcing resolve chaos-engine (avoid tty-blocking -i).
 env_clean={"HOME":str(home),"PATH":"/usr/bin:/bin"}
 if shutil.which("bash"):
  bl=subprocess.run(["bash","-l","-c","command -v chaos-engine"],env=env_clean,stdin=subprocess.DEVNULL,capture_output=True,text=True,check=False,timeout=15)
  assert bl.returncode==0 and Path(bl.stdout.strip())==alias,(bl.stdout,bl.stderr)
  bi=subprocess.run(["bash","-c",'. "$HOME/.bashrc" && command -v chaos-engine'],env=env_clean,stdin=subprocess.DEVNULL,capture_output=True,text=True,check=False,timeout=15)
  assert bi.returncode==0 and Path(bi.stdout.strip())==alias,(bi.stdout,bi.stderr)
 if shutil.which("zsh"):
  zl=subprocess.run(["zsh","-l","-c","command -v chaos-engine"],env=env_clean,stdin=subprocess.DEVNULL,capture_output=True,text=True,check=False,timeout=15)
  assert zl.returncode==0 and Path(zl.stdout.strip())==alias,(zl.stdout,zl.stderr)
  zi=subprocess.run(["zsh","-f","-c",'source "$HOME/.zshrc" && command -v chaos-engine'],env=env_clean,stdin=subprocess.DEVNULL,capture_output=True,text=True,check=False,timeout=15)
  assert zi.returncode==0 and Path(zi.stdout.strip())==alias,(zi.stdout,zi.stderr)
 # 2. Re-running install is idempotent (no duplicate block).
 res2=installer._publish_user_shim(str(shim),args,home=home,data_root=data)
 assert res2 is not None and not res2["modified"]
 assert (home/".profile").read_text(encoding=U).count(um.PATH_BLOCK_START)==1
 assert bashrc.read_text(encoding=U).count(um.PATH_BLOCK_START)==1
 # 3. --no-modify-path leaves rc files untouched and prints manual instructions.
 h2=tmp_path/"home2";d2=tmp_path/"data2";h2.mkdir();(d2/"bin").mkdir(parents=True)
 s2=d2/"bin"/"chaosengine-harness";s2.write_text("#!/bin/sh\n",encoding=U);s2.chmod(0o755)
 nm_args=installer.parser().parse_args(["install","--project",str(tmp_path),"--scope","user","--no-modify-path"])
 res_nm=installer._publish_user_shim(str(s2),nm_args,home=h2,data_root=d2)
 nm_out=capsys.readouterr().out
 assert res_nm is not None and not res_nm["modified"]
 assert not (h2/".profile").exists() and not (h2/".bashrc").exists() and not (h2/".zshrc").exists()
 assert "PATH unchanged (--no-modify-path)" in nm_out and "export PATH=" in nm_out
 # 4. doctor flags missing PATH entry with advisory + fix hint, and clears when present.
 monkeypatch.setenv("PATH","/usr/bin:/bin")
 doc_miss=user_layer.doctor_user_scope(probe_hooks=False)
 cp=doc_miss["components"]["cli-path"]
 assert cp["status"]=="advisory" and cp["taskImpact"]=="optional" and cp["code"]=="CE_CLI_NOT_ON_PATH" and "fixNext" in cp
 monkeypatch.setenv("PATH",f"{bindir}{os.pathsep}/usr/bin:/bin")
 assert "cli-path" not in user_layer.doctor_user_scope(probe_hooks=False)["components"]
 # 5. Symlink profile, unnormalized home, arbitrary receipt deletion, mode preservation, marker safety, and bad PATH chars.
 h3=tmp_path/"home3";h3.mkdir();target=tmp_path/"real_profile";target.write_text("# keep\n",encoding=U)
 (h3/".profile").symlink_to(target)
 res_sym=um.wire_user_bin_path(h3,bindir,shell="/bin/bash",os_name="posix")
 assert str(h3/".profile") in res_sym["skipped"] and target.read_text(encoding=U)=="# keep\n"
 assert um._has_symlink_ancestor(h3/".profile",tmp_path/"x"/".."/"home3") is True
 assert um._has_symlink_ancestor(tmp_path/"outside.sh",h3) is True
 outside=tmp_path/"outside_file.sh";outside.write_text(f"{um.PATH_BLOCK_START}\nx\n{um.PATH_BLOCK_END}\n",encoding=U)
 bad_data=tmp_path/"baddata";bad_data.mkdir()
 fish_keep=h3/".config"/"fish"/"conf.d"/"chaos-engine.fish";fish_keep.parent.mkdir(parents=True)
 fish_keep.write_text(f"{um.PATH_BLOCK_START}\nfish_add_path /x\n{um.PATH_BLOCK_END}\n",encoding=U)
 (bad_data/um.USER_PATH_RECEIPT_NAME).write_text(json.dumps({"schema":1,"files":[{"path":str(outside),"created":True},{"path":str(fish_keep),"created":"false"}]}),encoding=U)
 um.remove_user_bin_path(h3,data_root=bad_data,os_name="posix")
 assert outside.exists() and fish_keep.exists()
 # ZDOTDIR inside home with symlinked parent must be blocked; relative ZDOTDIR falls back to home; non-regular rc skipped.
 h4=tmp_path/"home4";h4.mkdir();ext_zsh=tmp_path/"ext_zsh";(ext_zsh/"zsh").mkdir(parents=True)
 (h4/".config").symlink_to(ext_zsh)
 monkeypatch.setenv("ZDOTDIR",str(h4/".config"/"zsh"))
 res_zsym=um.wire_user_bin_path(h4,bindir,shell="/bin/zsh",os_name="posix")
 assert str(h4/".config"/"zsh"/".zshrc") in res_zsym["skipped"] and not (ext_zsh/"zsh"/".zshrc").exists()
 monkeypatch.setenv("ZDOTDIR","rel/zsh")
 res_zrel=um.wire_user_bin_path(h4,bindir,shell="/bin/zsh",os_name="posix")
 assert str(h4/".zshrc") in res_zrel["modified"] and not (Path.cwd()/"rel"/"zsh").exists()
 monkeypatch.delenv("ZDOTDIR",raising=False)
 (h4/".bash_profile").mkdir()
 res_dir=um.wire_user_bin_path(h4,bindir,shell="/bin/bash",os_name="posix")
 assert (h4/".bash_profile").is_dir()
 if hasattr(os,"mkfifo"):
  h5=tmp_path/"home5";h5.mkdir();os.mkfifo(h5/".bashrc")
  res_fifo=um.wire_user_bin_path(h5,bindir,shell="/bin/bash",os_name="posix")
  assert str(h5/".bashrc") in res_fifo["skipped"] and not (h5/".bashrc").is_file()
 unclosed=f"{um.PATH_BLOCK_START}\nexport USER_IMPORTANT=1\n"
 assert "export USER_IMPORTANT=1" in um._replace_path_block(unclosed,f"{um.PATH_BLOCK_START}\nnew\n{um.PATH_BLOCK_END}\n")
 assert um._strip_path_block(unclosed)==(unclosed,False)
 inline=f'echo "{um.PATH_BLOCK_START}"\nexport KEEP=1\necho "{um.PATH_BLOCK_END}"\n'
 assert um._strip_path_block(inline)==(inline,False)
 trailing=f"{um.PATH_BLOCK_START}\nx\n{um.PATH_BLOCK_END}; export Y=1\n"
 assert um._strip_path_block(trailing)==(trailing,False)
 assert (bashrc.stat().st_mode & 0o777)==0o644
 with pytest.raises(ValueError,match="control character or colon"):
  um.format_path_export_line(tmp_path/"bad\npath",h3)
 with pytest.raises(ValueError,match="control character or colon"):
  um.format_path_export_line(tmp_path/"a:b"/"bin",h3)
 assert "$HOME/." not in um.format_path_export_line(h3,h3)
 # 6. uninstall removes marked blocks, keeps user edits, and deletes created-empty files.
 receipt=data/"user-receipt.json";receipt.write_text(json.dumps({"scope":"user","commit":"","files":[]}),encoding=U)
 user_layer.uninstall_user_layer(home)
 assert "export USER_CUSTOM=1" in bashrc.read_text(encoding=U)
 assert um.PATH_BLOCK_START not in bashrc.read_text(encoding=U)
 assert (bashrc.stat().st_mode & 0o777)==0o644
 assert not (home/".profile").exists()
 assert not (home/".zshrc").exists()
 assert not fish_p.exists()
 assert not (data/um.USER_PATH_RECEIPT_NAME).exists()
