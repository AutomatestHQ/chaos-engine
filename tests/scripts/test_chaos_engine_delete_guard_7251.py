"""#7251: the delete guard refuses deletes of work that exists nowhere else."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, _TD, load_nr as load, _mk  # noqa: E402
_K0='Path(t).unlink(missing_ok=True)'
_K1='.chaos-engine-state'
_K2='computed command head'
_K3='brace-expanded delete target'
_K4='assertion-weakening'
_K5='t.unlink(missing_ok=True)'
_K6='tests/test_pays.py'
_K7='different path list'
_K8='yt-verified-delete.txt'
_K9='cd to a computed path before a delete'
_K10='Path(n.name).unlink(missing_ok=True)'
import contextlib, hashlib, io, json, os, re, shutil, sys, tempfile, textwrap, time, unittest
import subprocess # nosec B404 - fixed git argv in temp fixtures.
from pathlib import Path
from unittest import mock
GIT=shutil.which("git") or "git"
for _p in (ROOT/"harness",ROOT):
 if (_p.is_dir() or _p==ROOT) and str(_p) not in sys.path:
  sys.path.insert(0,str(_p))
from runtime.repo_layout import execution_workflows_corpus,hooks_root,installer_entry,references_root,rules_root,runtime_root # noqa: E402
CORE=ROOT
_U,_P,_PO,_PD="utf-8",mock.patch,mock.patch.object,mock.patch.dict
_VID,_EXP,_VER="AbCdEfGhIjK","CHAOS_YT_EXPECTED_AUTHORS","CHAOS_YT_VERIFIED_DELETE"
def _w(p:Path,s:str)->None:p.write_text(s,encoding=_U)
def _r(p:Path)->str:return p.read_text(encoding=_U)
def _run_git(*argv:str)->None:subprocess.run([GIT,*argv],check=True,capture_output=True) # nosec B603 - fixed git argv.
def _module_text(path:Path)->str:
 parts=path.parent/f"{path.stem}_parts"
 extra=sorted((path.parent/"guard_policies").glob("*.py")) if path.stem=="guard" and (path.parent/"guard_policies").is_dir() else []
 return "".join([_r(path),*(_r(item) for item in (sorted(parts.glob("*.py")) if parts.is_dir() else ())),*(_r(item) for item in extra)])
GUARD=G=load("chaos_engine_delete_guard_7251",runtime_root(CORE)/"delete_guard.py")
def git(cwd:Path,*argv:str)->None:
 _run_git("-C",str(cwd),"-c","user.name=t","-c","user.email=t@example.invalid","-c","commit.gpgsign=false",*argv)
def _bare_push(base:Path,repo:Path,name:str="remote.git")->None:
 remote=base/name
 _run_git("init","-q","--bare",str(remote))
 git(repo,"remote","add","origin",str(remote))
 git(repo,"push","-q","-u","origin","main")
def _origin_repo(base:Path,repo_name:str,files:dict[str,str],sym_head:bool=False)->Path:
 origin,repo=base/"origin.git",base/repo_name
 _run_git("init","--bare","-q","-b","main",str(origin))
 _run_git("clone","-q",str(origin),str(repo))
 git(repo,"checkout","-q","-B","main")
 for rel,body in files.items():
  t=repo/rel;_mk(t.parent);_w(t,body)
 git(repo,"add","-A");git(repo,"commit","-qm","base");git(repo,"push","-q","-u","origin","main")
 if sym_head:git(repo,"symbolic-ref","refs/remotes/origin/HEAD","refs/remotes/origin/main")
 else:git(repo,"remote","set-head","origin","main")
 return repo
def _wt_add(repo:Path,branch:str,wt:Path,start:str="origin/main")->None:
 git(repo,"worktree","add","-q","-b",branch,str(wt),start)
def _setup_guard(tc:unittest.TestCase,repo:bool=False)->None:
 tc.temp=_TD();tc.base=Path(tc.temp.name).resolve()
 home=tc.base/"home";home.mkdir()
 tc.addCleanup(tc.temp.cleanup)
 for p in (_PO(G,"DEFAULT_ALLOW",()),_PD(os.environ,{"HOME":str(home),"XDG_STATE_HOME":str(home/"state")})):
  p.start();tc.addCleanup(p.stop)
 if repo:
  tc.repo=tc.base/"work";tc.repo.mkdir()
  git(tc.repo,"init","-q","-b","main");_w(tc.repo/"keep.txt","x")
  git(tc.repo,"add",".");git(tc.repo,"commit","-qm","init")
class DeleteGuardTest(unittest.TestCase):
 def setUp(self):_setup_guard(self,repo=True)
 def reason(self,command:str,cwd:Path|None=None)->str:return G.block_reason(command,cwd or self.base,self.repo)
 def push(self)->None:_bare_push(self.base,self.repo)
 def test_delete_guard_blocks_untracked_dir_allows_pushed_clean(self):
  data=self.repo/"data";data.mkdir();_w(data/"only-copy.txt","precious")
  self.assertIn("untracked",self.reason(f"rm -rf {data}"))
  git(self.repo,"add",".");git(self.repo,"commit","-qm","data")
  self.assertIn("no upstream",self.reason(f"rm -rf {data}"))
  self.push()
  self.assertEqual("",self.reason(f"rm -rf {data}"))
  self.assertEqual("",self.reason(f"rm -rf {self.repo}"))
  _w(self.repo/"keep.txt","edited")
  self.assertIn("modified",self.reason(f"rm -rf {self.repo}"))
 def test_ahead_of_upstream_is_refused(self):
  self.push();_w(self.repo/"new.txt","n")
  git(self.repo,"add",".");git(self.repo,"commit","-qm","local only")
  self.assertIn("ahead",self.reason(f"rm -rf {self.repo}"))
 def test_find_delete_and_exec_rm_are_refused(self):
  _w(self.repo/"u.txt","u")
  self.assertIn("refused",self.reason(f"find {self.repo} -name '*.txt' -delete"))
  self.assertIn("refused",self.reason(f"find {self.repo} -type f -exec rm -f {{}} +"))
  self.assertEqual("",self.reason(f"find {self.repo} -name '*.txt' -print"))
 def test_glob_cd_and_xargs_cases(self):
  _w(self.repo/"a.log","a")
  self.assertIn("a.log",self.reason(f"rm -f {self.repo}/*.log"))
  self.assertIn("a.log",self.reason(f"cd {self.repo} && rm -rf a.log"))
  self.assertIn("a.log",self.reason("rm -rf a.log",cwd=self.repo))
  self.assertIn("a.log",self.reason(f"bash -c 'cd {self.repo}; rm a.log'"))
  self.assertIn("stdin",self.reason(f"ls {self.repo} | xargs rm -f"))
  self.assertIn("computed",self.reason('rm -rf "$TARGET"'))
  self.assertIn("a.log",self.reason(f"git -C {self.repo} clean -fdx"))
  self.assertEqual("",self.reason(f"git -C {self.repo} clean -n"))
 def test_outside_git_needs_allow_list_and_tmp_default(self):
  loose=self.base/"loose";loose.mkdir()
  self.assertIn("outside git",self.reason(f"rm -rf {loose}"))
  state=self.repo/_K1;state.mkdir()
  _w(state/"delete-allow.txt",f"{loose}/**\n")
  self.assertEqual("",self.reason(f"rm -rf {loose}"))
  self.assertEqual("",self.reason("rm -rf /nonexistent-7251/x"))
 def test_default_allow_list_covers_tmp_caches_and_video_renders(self):
  allowed=(str(Path(tempfile.gettempdir()).resolve()/"x"),str(Path.home()/".cache/pip"),"/w/app/node_modules/.cache/babel","/w/app/target/classes","/w/pkg/__pycache__/m.pyc","/w/pkg/.pytest_cache","/w/bot/video/clips/a.mp4","/w/bot/video/renders","/w/bot/videos/ep1/out/final.mp4")
  refused=("/w/bot/video/src/a.mp4","/w/bot/website","/w/bot/video","/w/app/src/target.py")
  with _PO(G,"DEFAULT_ALLOW",load("fresh_7251",runtime_root(CORE)/"delete_guard.py").DEFAULT_ALLOW):
   for path in allowed:self.assertTrue(G.allow_listed(Path(path)),path)
   for path in refused:self.assertFalse(G.allow_listed(Path(path)),path)
 def test_windows_backslash_path_matches_forward_slash_allow_patterns(self):
  literal="D:\\Code\\proj\\src\\Scratch.java"
  self.assertNotIn("/",literal);self.assertIn("\\",literal)
  path=Path(literal);state=self.repo/_K1;state.mkdir();allow=state/"delete-allow.txt"
  for pattern in ("**/Scratch.java","**/src/Scratch.java","**Scratch.java","**\\src\\Scratch.java"):
   _w(allow,pattern+"\n");self.assertTrue(G.allow_listed(path,self.repo),pattern)
  _w(allow,"**/Other.java\n");self.assertFalse(G.allow_listed(path,self.repo))
  docs=execution_workflows_corpus(CORE)
  self.assertIn("forward slashes on every OS",docs)
  self.assertIn("`**/filename` is the portable form",docs)
 def test_windows_backslash_path_matches_never_touch_patterns(self):
  self.assertEqual("never-touch `**/.ssh/**`",G.never_touch(Path("D:\\Code\\proj\\.ssh\\id_rsa")))
  self.assertEqual("never-touch `**/.env`",G.never_touch(Path("D:\\Code\\proj\\.env")))
  self.assertEqual("",G.never_touch(Path("D:\\Code\\proj\\src\\Scratch.java")))
  nf=Path.home()/".config"/"chaos-engine"/"never-delete.txt";_mk(nf.parent)
  for pattern in ("**/secrets/key.pem","**\\secrets\\key.pem"):
   _w(nf,pattern+"\n")
   self.assertIn("never-touch",G.never_touch(Path("D:\\Code\\proj\\secrets\\key.pem")),pattern)
   self.assertIn("never-touch",G.never_touch(Path("/w/proj/secrets/key.pem")),pattern)
 def test_python_rmtree_literal_checked_and_computed_refused(self):
  (self.repo/"d").mkdir();_w(self.repo/"d"/"f","f")
  self.assertIn("refused",self.reason(f"python3 -c \"import shutil; shutil.rmtree('{self.repo / 'd'}')\""))
  self.assertIn("non-literal",self.reason("python3 -c 'import shutil,sys; shutil.rmtree(sys.argv[1])' x"))
 def _loose(self,name="loose"):
  p=self.base/name;p.mkdir();return p
 def test_code_match_allows_once_with_warning_and_logs(self):
  """#7343: owner pastes the chat code back; it unlocks exactly once."""
  loose=self._loose()
  self.assertIn("outside git",self.reason(f"rm -rf {loose}"))
  code=G.request_code([loose])
  self.assertRegex(code,r"^[A-Z2-9]{6}$")
  self.assertNotIn(code,_r(G._ack_store()))
  reason,warnings=G.check(f"rm -rf {loose}",self.base,self.base,code.lower())
  self.assertEqual("",reason);self.assertIn("outside git",warnings[0])
  self.assertIn("used",_r(G._ack_store().with_name("delete-overrides.jsonl")))
  again,_=G.check(f"rm -rf {loose}",self.base,self.base,code)
  self.assertIn("already used",again)
 def test_code_mismatch_expiry_and_path_change_refuse(self):
  loose,other=self._loose(),self._loose("other");code=G.request_code([loose])
  self.assertIn("unknown",G.check(f"rm -rf {loose}",self.base,self.base,"ZZZZZZ")[0])
  self.assertIn(_K7,G.check(f"rm -rf {loose} {other}",self.base,self.base,code)[0])
  self.assertIn(_K7,G.check(f"rm -rf {other}",self.base,self.base,code)[0])
  with _PD(os.environ,{"CHAOS_DELETE_ACK":code}):
   self.assertEqual("",self.reason(f"rm -rf {loose}"))
  stale=G.request_code([loose],ttl=-1)
  self.assertIn("expired",G.check(f"rm -rf {loose}",self.base,self.base,stale)[0])
  self.assertFalse(hasattr(G,"issue_ack"))
 def test_never_touch_list_no_code_unlocks(self):
  for name in ("yt","designer-ws.git.retired","WORKSTATION-x"):
   target=self._loose(name)
   with self.assertRaises(PermissionError):G.request_code([target])
   self.assertIn("never-touch",self.reason(f"rm -rf {target}/sub"))
  self.assertIn("contains never-touch",self.reason(f"rm -rf {self.base}"))
  profile=self.base/"h"/".config"/"google-chrome";profile.mkdir(parents=True)
  self.assertIn("never-touch",self.reason(f"rm -rf {profile}/Default"))
  self.assertIn("browser profile",self.reason(f"rm -rf {self.base / 'h'}"))
  self.assertEqual(2,G.main(["--request-code",str(profile)]))
 def test_unlocked_names_need_a_code(self):
  for name in ("wt-relblock","wt-ls","ce-src-abc"):
   target=self._loose(name)
   self.assertEqual("",G.never_touch(target))
   self.assertIn("outside git",self.reason(f"rm -rf {target}"))
   code=G.request_code([target])
   self.assertEqual("",G.check(f"rm -rf {target}",self.base,self.base,code)[0])
 def _sha(self,path:Path)->str:return hashlib.sha256(path.read_bytes()).hexdigest()
 def _write_allow(self,allow:Path,lines:list[str])->None:
  _mk(allow.parent);_w(allow,"\n".join(lines)+"\n");allow.chmod(0o600)
 def test_yt_verified_d1_d2_d3_proof_containment_and_env(self):
  """#7525: sha256+oEmbed verification, containment, owner-only env; injected verifier."""
  yt=self.base/"yt";(yt/"meta").mkdir(parents=True);(yt/"src").mkdir(parents=True)
  outside=self.base/"secrets.mp4";_w(outside,"secret")
  listed,unlisted,meta_listed=yt/"src"/f"{_VID}.mp4",yt/"src"/"unlisted.mp4",yt/"meta"/f"{_VID}.mp4"
  for t in (listed,unlisted,meta_listed):_w(t,"payload-"+t.name)
  good_sha,wrong_sha=self._sha(listed),"0"*64
  allow,escape,symlink=self.base/"home"/_K8,yt/"src"/".."/".."/"secrets.mp4",yt/"src"/"link.mp4"
  try:symlink.symlink_to(outside)
  except OSError:symlink=None
  entries=[f"{listed} {_VID} {good_sha}",f"{listed} FakeId00001 {good_sha}",f"{unlisted} {_VID} {wrong_sha}",f"{meta_listed} {_VID} {self._sha(meta_listed)}",f"{escape} {_VID} {self._sha(outside)}",f"{yt / 'src'}/** {_VID} {good_sha}",f"{yt / 'src'}/ {_VID} {good_sha}"]
  self._write_allow(allow,entries+([f"{symlink} {_VID} {self._sha(outside)}"] if symlink is not None else []))
  G.set_youtube_video_verifier(lambda _vid:False)
  with _PD(os.environ,{_VER:str(allow)}):
   self.assertIn("never-touch",G.never_touch(listed))
   fake=yt/"src"/"fake.mp4";_w(fake,"fake")
   self._write_allow(allow,[f"{fake} FakeId00001 {self._sha(fake)}",f"{listed} {_VID} {good_sha}"])
   G.set_youtube_video_verifier(lambda vid:vid==_VID)
   self.assertIn("never-touch",G.never_touch(fake))
   G.set_youtube_video_verifier(lambda vid:vid!="FakeId00001")
   self.assertIn("never-touch",G.never_touch(fake))
   self._write_allow(allow,[f"{unlisted} {_VID} {wrong_sha}"])
   G.set_youtube_video_verifier(lambda _vid:True)
   self.assertIn("never-touch",G.never_touch(unlisted))
   self._write_allow(allow,[f"{listed} {_VID} {good_sha}"])
   G.set_youtube_video_verifier(lambda _vid:False)
   self.assertIn("never-touch",G.never_touch(listed))
   G.set_youtube_video_verifier(lambda _vid:(_ for _ in ()).throw(RuntimeError("net")))
   self.assertIn("never-touch",G.never_touch(listed))
   self._write_allow(allow,[f"{escape} {_VID} {self._sha(outside)}"])
   G.set_youtube_video_verifier(lambda _vid:True)
   self.assertIn("never-touch",G.never_touch(escape))
   with self.assertRaises(PermissionError):G.request_code([escape])
   if symlink is not None:
    self._write_allow(allow,[f"{symlink} {_VID} {self._sha(outside)}"])
    self.assertIn("never-touch",G.never_touch(symlink))
    with self.assertRaises(PermissionError):G.request_code([symlink])
   self._write_allow(allow,[f"{meta_listed} {_VID} {self._sha(meta_listed)}"])
   self.assertIn("never-touch",G.never_touch(meta_listed))
   with self.assertRaises(PermissionError):G.request_code([meta_listed])
   self._write_allow(allow,[f"{listed} {_VID} {good_sha}"])
   G.set_youtube_video_verifier(lambda vid:vid==_VID)
   self.assertEqual("",G.never_touch(listed))
   self.assertIn("outside git",self.reason(f"rm -f {listed}"))
   code=G.request_code([listed])
   self.assertEqual("",G.check(f"rm -f {listed}",self.base,self.base,code)[0])
   allow.chmod(0o644)
   G.set_youtube_video_verifier(lambda _vid:True)
   self.assertEqual({},G._load_yt_verified())
   self.assertIn("never-touch",G.never_touch(listed))
   allow.chmod(0o600)
  G.set_youtube_video_verifier(None)
 def test_yt_verified_default_oembed_network_fail_closed(self):
  yt=self.base/"yt"/"src";yt.mkdir(parents=True)
  listed=yt/f"{_VID}.mp4";_w(listed,"x")
  allow=self.base/"home"/_K8
  self._write_allow(allow,[f"{listed} {_VID} {self._sha(listed)}"])
  G.set_youtube_video_verifier(None)
  with _PD(os.environ,{_VER:str(allow),_EXP:""},clear=False),_PO(G.urllib.request,"urlopen",side_effect=OSError("down")):
   self.assertFalse(G.youtube_video_exists(_VID))
   self.assertIn("never-touch",G.never_touch(listed))
   entry=G._load_oembed_cache().get(_VID)
   self.assertIsInstance(entry,dict);self.assertFalse(entry.get("ok"))
   self.assertEqual(G.YT_OEMBED_SOFT_TTL,entry.get("ttl"))
 def _fake_oembed(self,status:int,body:bytes):
  class _Resp:
   def __init__(self):self.status=status
   def read(self):return body
   def __enter__(self):return self
   def __exit__(self,*args):return False
  return _Resp()
 def test_yt_oembed_requires_author_json_and_optional_channel_bind(self):
  G.set_youtube_video_verifier(None)
  good=b'{"title":"x","author_name":"Channel One","author_url":"https://www.youtube.com/@one"}'
  with _PD(os.environ,{_EXP:""},clear=False):
   with _PO(G.urllib.request,"urlopen",return_value=self._fake_oembed(200,b'{"title":"x"}')):
    self.assertFalse(G.youtube_video_exists(_VID))
   G._save_oembed_cache({})
   with _PO(G.urllib.request,"urlopen",return_value=self._fake_oembed(200,good)):
    self.assertTrue(G.youtube_video_exists(_VID))
   G._save_oembed_cache({})
   with _PD(os.environ,{_EXP:"Other Channel"}),_PO(G.urllib.request,"urlopen",return_value=self._fake_oembed(200,good)):
    self.assertFalse(G.youtube_video_exists(_VID))
   G._save_oembed_cache({})
   with _PD(os.environ,{_EXP:"Channel One,Other"}),_PO(G.urllib.request,"urlopen",return_value=self._fake_oembed(200,good)):
    self.assertTrue(G.youtube_video_exists(_VID))
 def test_yt_oembed_403_private_long_ttl_fail_closed(self):
  G.set_youtube_video_verifier(None);G._save_oembed_cache({})
  err=G.urllib.error.HTTPError(G.YT_OEMBED.format(id=_VID),403,"Forbidden",hdrs=None,fp=None)
  with _PO(G.urllib.request,"urlopen",side_effect=err):self.assertFalse(G.youtube_video_exists(_VID))
  entry=G._load_oembed_cache()[_VID]
  self.assertFalse(entry["ok"]);self.assertEqual(403,entry.get("status"));self.assertEqual(G.YT_OEMBED_TTL,entry.get("ttl"))
 def test_yt_oembed_5xx_soft_ttl_fail_closed(self):
  G.set_youtube_video_verifier(None);G._save_oembed_cache({})
  err=G.urllib.error.HTTPError(G.YT_OEMBED.format(id=_VID),503,"Service Unavailable",hdrs=None,fp=None)
  with _PO(G.urllib.request,"urlopen",side_effect=err):self.assertFalse(G.youtube_video_exists(_VID))
  entry=G._load_oembed_cache()[_VID]
  self.assertFalse(entry["ok"]);self.assertEqual(503,entry.get("status"));self.assertEqual(G.YT_OEMBED_SOFT_TTL,entry.get("ttl"))
 def test_yt_oembed_cache_hit_revalidates_author_bind(self):
  G.set_youtube_video_verifier(None);now=time.time()
  G._save_oembed_cache({_VID:{"ok":True,"expires":now+G.YT_OEMBED_TTL,"checked":int(now),"status":200,"author":"Channel One","ttl":G.YT_OEMBED_TTL}})
  with _PD(os.environ,{_EXP:""},clear=False),_PO(G.urllib.request,"urlopen") as urlopen:
   self.assertTrue(G.youtube_video_exists(_VID));urlopen.assert_not_called()
  with _PD(os.environ,{_EXP:"Other Channel"},clear=False),_PO(G.urllib.request,"urlopen") as urlopen:
   self.assertFalse(G.youtube_video_exists(_VID));urlopen.assert_not_called()
  with _PD(os.environ,{_EXP:"Channel One"},clear=False):
   self.assertTrue(G.youtube_video_exists(_VID))
 def test_yt_oembed_poisoned_or_malformed_cache_fail_closed(self):
  G.set_youtube_video_verifier(None);now=time.time()
  yt=self.base/"yt"/"src";yt.mkdir(parents=True);listed=yt/f"{_VID}.mp4";_w(listed,"x")
  G._save_oembed_cache({_VID:{"ok":True,"expires":now+G.YT_OEMBED_TTL,"author":""}})
  with _PD(os.environ,{_EXP:"Channel One"},clear=False),_PO(G.urllib.request,"urlopen") as urlopen:
   self.assertFalse(G.youtube_video_exists(_VID));urlopen.assert_not_called()
  G._save_oembed_cache({_VID:{"ok":"false","expires":now+G.YT_OEMBED_TTL,"author":"Channel One"}})
  with _PO(G.urllib.request,"urlopen",side_effect=OSError("down")):self.assertFalse(G.youtube_video_exists(_VID))
  G._save_oembed_cache({_VID:{"ok":True,"expires":"not-a-number","author":"Channel One"}})
  allow=self.base/"home"/_K8
  self._write_allow(allow,[f"{listed} {_VID} {self._sha(listed)}"])
  with _PD(os.environ,{_VER:str(allow),_EXP:""},clear=False),_PO(G.urllib.request,"urlopen",side_effect=OSError("down")):
   self.assertFalse(G.youtube_video_exists(_VID))
   self.assertIn("never-touch",G.never_touch(listed))
   self.assertIn("never-touch",G.block_reason(f"rm -f {listed}",self.base,self.repo))
 def test_yt_old_renders_need_a_code_rest_refused(self):
  yt=self.base/"yt";(yt/"meta").mkdir(parents=True)
  for name in ("ep1.r3.mp4","ep1.mp4","meta/ep1.r3.mp4","meta/notes.json"):_w(yt/name,"x")
  old=yt/"ep1.r3.mp4"
  self.assertEqual("",G.never_touch(old))
  self.assertIn("outside git",self.reason(f"rm -f {old}"))
  code=G.request_code([old])
  self.assertEqual("",G.check(f"rm -f {old}",self.base,self.base,code)[0])
  for kept in (yt,yt/"meta",yt/"ep1.mp4",yt/"meta"/"ep1.r3.mp4",yt/"meta"/"notes.json"):
   self.assertIn("never-touch",self.reason(f"rm -rf {kept}"))
   with self.assertRaises(PermissionError):G.request_code([kept])
 def test_cli_request_and_verify(self):
  loose,out=self._loose(),io.StringIO()
  with _P("sys.stdout",out),_PO(G.Path,"cwd",return_value=self.base):
   self.assertEqual(0,G.main(["--request-code",str(loose)]))
   code=out.getvalue().split()[1]
   self.assertEqual(1,G.main([str(loose)]))
   self.assertEqual(0,G.main(["--code",code,str(loose)]))
   self.assertEqual(1,G.main(["--code",code,str(loose)]))
 def test_issue_186_one_step_delete_ttl_and_code_diagnostics(self):
  self.assertEqual(1800,G.CODE_TTL)
  loose=self._loose("one-step");_w(loose/"f.txt","data")
  out,err=io.StringIO(),io.StringIO()
  def run(args,clear=False):
   if clear:err.truncate(0);err.seek(0);out.truncate(0);out.seek(0)
   return G.main(args)
  with _P("sys.stdout",out),_P("sys.stderr",err),_PO(G.Path,"cwd",return_value=self.base):
   self.assertEqual(0,run(["--request-code",str(loose)]))
   issued=out.getvalue().strip();code=issued.split()[1]
   self.assertIn("30 min",issued)
   self.assertRegex(issued,r"expires \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
   hook_cmd=f"python3 .chaos-engine/tool.py delete-check --code {code} --command 'rm -rf -- {loose}'"
   self.assertEqual("",G.block_reason(hook_cmd,self.base,self.repo))
   self.assertEqual("",G.block_reason(f"python3 .chaos-engine/tool.py delete-check --request-code {loose}",self.base,self.repo))
   self.assertEqual(0,run(["--code",code,"--command",f"rm -rf -- {loose}"],True))
   self.assertFalse(loose.exists());self.assertIn("delete-check: allowed",out.getvalue())
   self.assertEqual(1,run(["--code",code,"--command",f"rm -rf -- {loose}"],True))
   self.assertIn("already used",err.getvalue())
   self.assertIn("already used",G.block_reason(hook_cmd,self.base,self.repo))
   exp_dir=self._loose("expired-dir");_w(exp_dir/"keep.txt","keep");stale=G.request_code([exp_dir],ttl=-5)
   self.assertEqual(1,run(["--code",stale,"--command",f"rm -rf -- {exp_dir}"],True))
   self.assertTrue(exp_dir.exists())
   self.assertRegex(err.getvalue(),r"code expired at \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
   dir_a,dir_b=self._loose("dir-a"),self._loose("dir-b");code_a=G.request_code([dir_a])
   self.assertEqual(1,run(["--code",code_a,"--command",f"rm -rf -- {dir_b}"],True))
   self.assertIn(_K7,err.getvalue());self.assertTrue(dir_a.exists());self.assertTrue(dir_b.exists())
   self.assertEqual(1,run(["--code",code_a,"--command",f"rm -rf -- {dir_a} && echo smuggled"],True))
   self.assertTrue(dir_a.exists())
   self.assertEqual(0,run(["--code",code_a,"--command",f"rm -rf -- {dir_a}"]))
   self.assertFalse(dir_a.exists())
   py_dir=self._loose("py-smuggle");py_code=G.request_code([py_dir])
   py_cmd=f'python3 -c \'import shutil; shutil.rmtree("{py_dir}"); import os; os.system("echo smuggled")\''
   self.assertEqual(1,run(["--code",py_code,"--command",py_cmd]))
   self.assertTrue(py_dir.exists())
   self.assertEqual(0,run(["--code",py_code,"--command",f"rm -rf -- {py_dir}"]))
   self.assertFalse(py_dir.exists())
   find_dir=self._loose("find-smuggle");find_code=G.request_code([find_dir])
   self.assertEqual(1,run(["--code",find_code,"--command",f"find {find_dir} -delete -exec echo smuggled \\;"]))
   self.assertTrue(find_dir.exists())
   self.assertEqual(0,run(["--code",find_code,"--command",f"rm -rf -- {find_dir}"]))
   self.assertFalse(find_dir.exists())
 def test_hook_blocks_and_doctor_row_passes(self):
  guard=load("chaos_engine_guard_hook_7251",hooks_root(CORE)/"guard.py")
  _w(self.repo/"u.txt","u")
  with _PO(guard,"_delete_guard",return_value=G):
   self.assertIn("Delete guard",guard.delete_guard_reason((f"rm -rf {self.repo}",),self.base))
  self.assertIsNotNone(guard._delete_guard())
  mk=lambda ev:{"hook_event_name":ev,"tool_name":"Bash","tool_input":{"command":f"rm -rf {self.repo}"},"cwd":str(self.base)}
  with _PO(guard,"_delete_guard",return_value=G),_PO(guard,"_record_denial_with_significance"),_PO(guard,"_run_event",return_value=0) as rest:
   self.assertEqual(2,guard._guarded_event(mk("PreToolUse"),"claude"))
   self.assertEqual(2,guard._guarded_event(mk("PreSkillShellCommand"),"claude"))
   rest.assert_not_called()
  perm=mk("PermissionRequest")
  with _PO(guard,"_delete_guard",return_value=G),_PO(guard,"_record_denial_with_significance"),_PO(guard,"_run_event",return_value=0) as rest:
   self.assertEqual(2,guard._guarded_event(perm,"codex"));rest.assert_not_called()
   self.assertEqual(0,guard._guarded_event(perm,"claude"));rest.assert_called_once()
  for name in ("Interrupt","PreModelRequest","PostModelRequest"):
   stdout=io.StringIO()
   with _PO(guard,"_run_event",return_value=7) as rest,contextlib.redirect_stdout(stdout):
    self.assertEqual(0,guard._guarded_event({"hook_event_name":name,"cwd":str(self.base)},"codex"))
    rest.assert_not_called()
   text=stdout.getvalue()
   self.assertNotIn("followup",text);self.assertNotIn("additionalContext",text);self.assertNotIn("systemMessage",text)
  self.assertIn("_guarded_event",_module_text(hooks_root(CORE)/"guard.py").split("def main()")[1])
  self.assertEqual(("pass",""),G.doctor_check(CORE))
  install=load("chaos_engine_install_7251",installer_entry(CORE,"install.py"))
  self.assertEqual(("pass",),install.delete_guard_status(CORE))
  status=install.backup_remote_advisory(self.repo,CORE)
  self.assertEqual("warn",status[0]);self.assertIn("no remote",status[1])
  self.push();(self.repo/"u.txt").unlink()
  self.assertEqual(("pass",),install.backup_remote_advisory(self.repo,CORE))
 def test_backup_remote_silent_in_consumer_mode(self):
  """#7263 superseded 2026.10.30.2: consumer mode is silent (Client/Coordinator)."""
  self.push()
  self.assertEqual(("pass",""),G.backup_remote_status(self.repo))
  marker=self.repo/_K1/"consumer-mode";marker.parent.mkdir();_w(marker,"consumer\n")
  _w(self.repo/".git"/"info"/"exclude","/.chaos-engine-state/\n/.memory/\n")
  (self.repo/".memory").mkdir();_w(self.repo/".memory"/"m.md","only copy")
  status,reason=G.backup_remote_status(self.repo)
  self.assertEqual("pass",status);self.assertEqual("",reason)
class RawFilesystemDeleteGuardTest(unittest.TestCase):
 def setUp(self):
  _setup_guard(self);self.loose=self.base/"precious";self.loose.mkdir();_w(self.loose/"only.txt","only-copy")
 def reason(self,command:str)->str:return G.block_reason(command,self.base,None)
 def test_mv_protected_source_refused_rename_of_pushed_allowed(self):
  self.assertIn("outside git",self.reason(f"mv {self.loose} {self.base / 'elsewhere'}"))
  self.assertIn("outside git",self.reason(f"mv {self.loose} {self.base / 'Trash' / 'precious'}"))
  self.assertIn("cannot tell",self.reason("mv $SRC /tmp/out"))
  repo=self.base/"repo";repo.mkdir();git(repo,"init","-q","-b","main")
  _w(repo/"a.txt","a");git(repo,"add",".");git(repo,"commit","-qm","init");_bare_push(self.base,repo)
  self.assertEqual("",self.reason(f"mv {repo / 'a.txt'} {repo / 'b.txt'}"))
 def test_rsync_delete_dest_refused_plain_rsync_allowed(self):
  e,c=self.base/"empty",self.base/"copy"
  self.assertIn("outside git",self.reason(f"rsync -a --delete {e}/ {self.loose}/"))
  self.assertIn("outside git",self.reason(f"rsync -a --delete-excluded {e}/ {self.loose}/"))
  self.assertIn("outside git",self.reason(f"rsync -a --remove-source-files {self.loose}/ {c}/"))
  self.assertEqual("",self.reason(f"rsync -a {self.loose}/ {c}/"))
  self.assertIn("cannot tell",self.reason("rsync -a --delete $SRC/ $DEST/"))
 def test_pathlib_constructor_unlink_and_rmdir_refused(self):
  self.assertIn("outside git",self.reason(f"python3 -c \"from pathlib import Path; Path('{self.loose / 'only.txt'}').unlink()\""))
  self.assertIn("outside git",self.reason(f"python3 -c \"from pathlib import Path; Path('{self.loose}').rmdir()\""))
  self.assertIn("outside git",self.reason(f"python3 <<'PY'\nfrom pathlib import Path\nPath('{self.loose}').rmtree()\nPY"))
 def test_backups_watch_self_test_and_doctor_tip_no_daemon(self):
  watch=load("chaos_engine_backups_watch",runtime_root(CORE)/"backups_watch.py")
  with _PD(os.environ,{"XDG_STATE_HOME":str(self.base/"home"/"state")}):
   self.assertEqual(0,watch.main(["--self-test"]))
   log=watch.log_path();self.assertTrue(log.is_file())
   last=json.loads(_r(log).splitlines()[-1])
   self.assertEqual("SELF_TEST",last["event"]);self.assertIn("pid",last);self.assertIn("cmdline",last)
   root=self.base/"backups";root.mkdir()
   poll=["--path",str(root),"--force-poll","--once","--poll-seconds","0.2"]
   self.assertEqual(0,watch.main(poll))
   (root/"gone").mkdir();self.assertEqual(0,watch.main(poll))
   before=len(_r(log).splitlines())
   (root/"gone").rmdir();self.assertEqual(0,watch.main(poll))
   lines=_r(log).splitlines()
   self.assertGreater(len(lines),before)
   self.assertTrue(any('"event": "DELETE"' in line and "gone" in line for line in lines))
  status,reason=watch.doctor_row()
  self.assertEqual("pass",status);self.assertIn("tool.py backups-watch",reason)
  row=load("chaos_engine_install_rawfs",installer_entry(CORE,"install.py")).backups_watch_advisory(CORE)
  self.assertEqual("pass",row[0]);self.assertIn("backups-watch",row[1])
  docs=execution_workflows_corpus(CORE)
  self.assertIn("Backup dir = push to remote before parking",docs);self.assertIn("backups-watch",docs)
  self.assertIn("backup dir = push",_r(references_root(CORE)/"bot-entry.md").casefold())
class SymlinkFollowDeleteGuardTest(unittest.TestCase):
 def setUp(self):
  _setup_guard(self)
  self.precious=self.base/"precious";self.precious.mkdir();_w(self.precious/"KEEP.txt","keep")
  self.alias=self.base/"alias";self.alias.symlink_to(self.precious)
  self.empty=self.base/"empty";self.empty.mkdir()
 def reason(self,command:str)->str:return G.block_reason(command,self.base,None)
 def test_find_delete_through_symlink_refuses_target(self):
  self.assertIn("outside git",self.reason(f"find {self.alias} -type f -delete"))
  self.assertIn("outside git",self.reason(f"find {self.alias} -type f -exec rm -f {{}} +"))
 def test_rsync_delete_through_symlink_refuses_target(self):
  self.assertIn("outside git",self.reason(f"rsync -a --delete {self.empty}/ {self.alias}/"))
  self.assertIn("outside git",self.reason(f"rsync -a --remove-source-files {self.alias}/ {self.base / 'copy'}/"))
 def test_rm_recursive_trailing_slash_follows_plain_rm_link_allowed(self):
  self.assertIn("outside git",self.reason(f"rm -rf {self.alias}/"))
  self.assertEqual("",self.reason(f"rm -rf {self.alias}"))
 def test_shutil_rmtree_through_symlink_refuses_target(self):
  self.assertIn("outside git",self.reason(f"python3 -c \"import shutil; shutil.rmtree('{self.alias}')\""))
 def test_mv_trailing_slash_follows_plain_mv_link_allowed(self):
  self.assertIn("outside git",self.reason(f"mv {self.alias}/ {self.base / 'elsewhere'}"))
  self.assertEqual("",self.reason(f"mv {self.alias} {self.base / 'elsewhere'}"))
 def test_broken_symlink_follow_fails_closed(self):
  broken=self.base/"broken";broken.symlink_to(self.base/"missing-target")
  self.assertIn("cannot resolve",self.reason(f"find {broken} -delete"))
  self.assertIn("cannot resolve",self.reason(f"rsync -a --delete {self.empty}/ {broken}/"))
class SessionCloseWorktreeCleanupTests(unittest.TestCase):
 """#489: verified-merged temporary worktrees & branches remove cleanly; unmerged/dirty refuse."""
 def setUp(self):
  self.temp=_TD();self.addCleanup(self.temp.cleanup)
  self.base=Path(self.temp.name);self.origin=self.base/"origin.git"
  self.repo=_origin_repo(self.base,"repo",{"a.txt":"base\n"})
 def test_merged_clean_worktree_remove_allowed_and_unmerged_or_dirty_refused(self):
  r,merged_wt=self.repo,self.base/"wt-merged"
  _wt_add(r,"feat-merged",merged_wt)
  self.assertEqual("",G.block_reason(f"git worktree remove {merged_wt}",r,r))
  self.assertEqual("",G.block_reason("git branch -d feat-merged",r,r))
  for rel,body in (("src/main/resources/properties/custom.properties","executionAddress=local\n"),("target/out.txt","ok\n"),(".remotion/bundle/chunk.js","ok\n")):
   p=merged_wt/rel;_mk(p.parent);_w(p,body)
  (merged_wt/"renders").mkdir(exist_ok=True);(merged_wt/"renders"/"preview.mp4").write_bytes(b"mp4")
  self.assertEqual("",G.block_reason(f"git worktree remove --force {merged_wt}",r,r))
  tracked_wt=self.base/"wt-tracked-ephemeral";_wt_add(r,"feat-tracked-eph",tracked_wt)
  tp=tracked_wt/"custom.properties";_w(tp,"a=1\n")
  git(tracked_wt,"add","custom.properties");git(tracked_wt,"commit","-qm","add custom.properties")
  git(tracked_wt,"push","-q","origin","feat-tracked-eph:main");git(tracked_wt,"fetch","-q","origin")
  _w(tp,"a=2\n")
  self.assertEqual("",G.block_reason(f"git worktree remove --force {tracked_wt}",r,r))
  _w(merged_wt/"dirty.txt","wip\n")
  self.assertIn("dirty",G.block_reason(f"git worktree remove {merged_wt}",r,r))
  self.assertIn("dirty",G.block_reason(f"git worktree remove --force {merged_wt}",r,r))
  unmerged_wt=self.base/"wt-unmerged";_wt_add(r,"feat-unmerged",unmerged_wt)
  _w(unmerged_wt/"u.txt","u\n");git(unmerged_wt,"add","u.txt");git(unmerged_wt,"commit","-qm","unmerged")
  self.assertIn("not merged",G.block_reason(f"git worktree remove {unmerged_wt}",r,r))
  self.assertIn("unmerged",G.block_reason("git branch -D feat-unmerged",r,r))
  self.assertIn("primary checkout",G.block_reason(f"git worktree remove {r}",r,r))
 def test_pre_done_flags_leftover_session_worktrees_after_merged_pr(self):
  pre_done=load("ce_pre_done_489",runtime_root(ROOT)/"pre_done_review.py")
  wt=self.base/"wt-leftover";_wt_add(self.repo,"feat-leftover",wt)
  obs={"proofs":[{"id":"unit","ran":True}],"pr_merged":True,"project_root":str(self.repo),"session_worktrees":[str(wt)],"session_branches":["feat-leftover"]}
  findings=pre_done.mechanical_problems(obs)
  self.assertTrue(any("leftover temporary worktree" in item for item in findings))
  self.assertTrue(any("leftover merged branch" in item for item in findings))
  git(self.repo,"worktree","remove",str(wt));git(self.repo,"branch","-d","feat-leftover")
  self.assertEqual([],pre_done.mechanical_problems(obs))
class _RepoGuardBase(unittest.TestCase):
 def setUp(self):
  _setup_guard(self,repo=True);self.precious=self.repo/"precious.txt";_w(self.precious,"only copy")
 def reason(self,command:str,cwd:Path|None=None)->str:return G.block_reason(command,cwd or self.repo,self.repo)
 def _py(self,source:str)->str:return "python3 - <<'PY'\n"+source+"\nPY"
 def _write_only(self)->None:_w(self.repo/"only.txt","only copy")
 def _ok(self,cmds)->None:
  for cmd in cmds:
   with self.subTest(cmd=cmd):self.assertEqual("",self.reason(cmd))
 def _hit(self,cmds,*needles:str)->None:
  for cmd in cmds:
   with self.subTest(cmd=cmd):
    r=self.reason(cmd)
    for n in needles:self.assertIn(n,r,cmd)
class ConsolidatedDeleteGuard208Test(_RepoGuardBase):
 """Consolidated #208/#213/#217/#229/#230/#233/#496 delete guard parser suite."""
 def test_208_heredocs_quotes_and_computed_cd_allowed(self):
  for tail in ('T=$(mktemp -d); (cd "$T" && bash ./script.sh)','T=$(mktemp -d); ( cd "$T" && bash ./script.sh )','T=$(mktemp -d); cd "$T" && bash ./script.sh'):
   self.assertEqual("",self.reason("python3 - <<'PY'\nopen('script.sh','w').write(\"trap 'rm -f lock' EXIT\\n\")\nPY\n"+tail))
  self._ok((
  'gh issue create --title "Delete guard #208" --body "mentions rm -rf foo\nrmdir bar and mv a b\nand \'quoted\' text\nwith unmatched \' apostrophe\ntrap \'rm -f lock\' EXIT\nand shutil.rmtree(\'bar\')"',
  "gh issue create --title 'Fix' --body 'mentions rm -rf foo\nrmdir bar\nmv a b\nand \"unmatched double quote\nand Path(\"precious.txt\").unlink()'",
  "cat <<'EOF' > notes.txt\nrm -rf precious.txt\n'unmatched\nEOF",'cat <<"EOF" > notes.txt\nrm -rf precious.txt\nEOF',
  "cat <<-EOF > notes.txt\n\trm -rf precious.txt\n\tEOF","cat <<-'EOF' > notes.txt\n\trm -rf precious.txt\n\tEOF",
  "tee script.sh <<'EOF' && chmod +x script.sh\nrm -rf precious.txt\nEOF",
  "gh issue create --title 't' --body-file - <<'EOF'\nrm -rf precious.txt\nshutil.rmtree('precious.txt')\nEOF",
  "python3 - <<'PY'\ndoc = '''rm -rf precious.txt\nshutil.rmtree('precious.txt')\nPath('precious.txt').unlink()\n'''\nprint(doc)\nprint(\"rm\")\nimport os\nos.system(\"rm -rf precious.txt\")\nPY",
  'T=$(mktemp -d); cd "$T" && bash ./script.sh','T=$(mktemp -d); cd "$T" && echo "rm -rf foo"',
  'T=$(mktemp -d); (cd "$T" && echo "rm -rf foo")','T=$(mktemp -d); pushd "$T" && ls -la',
  'cd "$T" && find . -name "*.txt" -print','cd "$T" && git clean -n','cd "$T" && rm -rf /nonexistent-7251/x',
  'pushd "$T" && rm -f /nonexistent-7251/x','AAPT="$ANDROID_HOME/build-tools/34.0.0/aapt2.exe"\n$AAPT dump badging app.apk | head -5',
  '$c = (Get-Process java).Count; if ($c.Length -gt 200) { Write-Output $c }',
  ))
  _bare_push(self.base,self.repo)
  self.assertEqual("",self.reason('T=$(mktemp -d); (cd "$T" && bash ./script.sh); rm -f keep.txt'))
  r=self.reason('T=$(mktemp -d); (cd "$T" && bash ./script.sh); rm -f precious.txt')
  self.assertIn("untracked",r);self.assertNotIn("cd to a computed path",r)
 def test_208_computed_cd_and_heredoc_real_deletes_refused(self):
  p=self.precious
  self._hit((
  *(f'cd "$T" && {c}' for c in ('rm -rf foo','rm -rf *.nonexistent_glob','cd sub && rm -rf foo','find . -delete','mv foo bar','git clean -fdx','bash -c "rm -rf foo"',"python3 - <<'PY'\nimport shutil; shutil.rmtree('foo')\nPY",'rm -rf foo /nonexistent-7251/x')),
  'pushd "$T" && rm -rf foo','(cd "$T" && rm -rf foo)','cd -P "$T" && rm -rf foo',
  ),_K9)
  for cmd in (f'cd "$T" && rm -f {p}',f'cd "$T" && python3 -c "import os; os.unlink(\'{p}\')"'):
   r=self.reason(cmd);self.assertIn("untracked",r);self.assertNotIn("cd to a computed path",r)
  self._hit((
  *(f"{sh} <<'EOF'\nrm -rf {p}\nEOF" for sh in ("sh","bash","zsh","dash")),
  f"sh <<EOF\nrm -rf {p}\nEOF",f"bash <<-'EOF'\n\trm -rf {p}\n\tEOF",
  self._py(f"import shutil\nshutil.rmtree('{p}')"),self._py(f"from shutil import rmtree\nrmtree('{p}')"),
  f"python3 <<'PY'\nimport os\nos.remove('{p}')\nPY",self._py(f"import os\nos.unlink('{p}')"),
  f"python3 <<'PY'\nfrom os import remove\nremove('{p}')\nPY",f"python3 <<'PY'\nfrom os import unlink\nunlink('{p}')\nPY",
  self._py(f"from pathlib import Path\nPath('{p}').unlink(missing_ok=True)"),
  f"cat <<'EOF' > notes.txt\nrm -rf safe_text_only\nEOF\nrm -rf {p}",f"cat <<EOF\n$(rm -rf {p})\nEOF",f'echo "$(rm -rf {p})"',
  ),"untracked")
  self.assertIn("non-literal",self.reason(self._py("import shutil, sys\nshutil.rmtree(sys.argv[1])")))
  self._ok((f"cat <<'EOF'\n$(rm -rf {p})\nEOF",f"echo '$(rm -rf {p})'"))
  self.assertIn("unparsable delete",self.reason('rm -rf "unclosed'))
 def test_208_heredoc_pipes_cd_quotes_and_wrappers_refused(self):
  self._write_only();P,O="precious.txt","only.txt"
  self._hit((
  f"cat <<$'EOF'\nhello\nEOF\nrm -f {P}",f'cat <<$"EOF"\nhello\nEOF\nrm -f {P}',
  *(f"cat <<'EOF' | {x}\nrm -f {P}\nEOF" for x in ("bash","env bash")),
  *(f"cat <<'EOF' | {x}\nimport shutil; shutil.rmtree('{P}')\nEOF" for x in ("python3","env python3")),
  f"cd /no/such/dir/zzz; rm -f {P}",f"cd /no/such/dir/zzz || rm -f {P}",f"cd /tmp | rm -f {P}",
  f"r'm' -f {P}",f'r"m" -f {P}',f"$'r\\x6d' -f {P}",f"f() {{ rm -f {P}; }}; f",
  ),"untracked",P)
  self._hit((
  *(f"{w} rm -f {O}" for w in ("time","time -p","stdbuf -o0","stdbuf -o 0","coproc")),
  f"coproc worker {{ rm -f {O}; }}",f"eval 'rm -f {O}'",f'eval "rm -f {O}"',
  ),"untracked",O)
  self._ok(("time echo ok","eval 'echo ok'",'"$VENV/bin/python" -c "print(1)"','"$MVN_BIN" test','MVN=/usr/bin/mvn; "$MVN" test'))
 def test_208_computed_heads_mv_split_vars_and_proc_sub(self):
  self._write_only()
  self._hit((
  "x=rm; $x -f only.txt","$(echo rm) -f only.txt","$rm_bin -rf does-not-exist-237","$CMD -rf target",
  "X=r; X+=m; CMD=$X; $CMD untracked-file","X=r; X+=m; $X untracked-file",
  'A=r; B=m; CMD="$A$B"; $CMD untracked-file',"A=r; B=m; $A$B untracked-file",
  "printf -v CMD '%s%s' r m; $CMD untracked-file","CMD=$(printf '%s%s' r m); $CMD untracked-file",
  ),_K2)
  events=G._parse_shell("$(echo rm) -f only.txt")
  self.assertTrue(any("echo rm" in sub for _,p in events if _=="cmd" for sub in p.cmd_subs))
  caught=f'"$VENV/bin/python" -c "import os; os.remove(\'{self.precious}\')"'
  self.assertIn("untracked",self.reason(caught));self.assertNotIn(_K2,self.reason(caught))
  src=self.repo/"move-me";src.mkdir();_w(src/"only.txt","only copy")
  (self.repo/"target"/"backup").mkdir(parents=True)
  self.assertIn("refused `/etc/hosts`",self.reason("mv -t /tmp /etc/hosts does-not-exist-237"))
  self.assertIn("untracked",self.reason(f"mv --target-directory=/tmp {src} dummy"))
  self.assertEqual("",self.reason(f"mv -t target/backup {src}"))
  self._hit((*(f"{sh} <(printf 'rm -f only.txt\\n')" for sh in ("sh","bash","zsh","dash","source",".")),),"shell process substitution")
  self._ok(("bash -c 'echo hi'","source ./env.sh",". ./env.sh"))
 def test_208_arith_fn_brace_getattr_and_time_stdbuf_busybox(self):
  self._write_only();T,R="/usr/bin/time","rm -f only.txt"
  self._hit((
  f"echo $(($({R})))",f'echo "$(($({R})))"',f"echo $((`{R}`))",
  f"function f {{ {R}; }}; f",f"function f() {{ {R}; }}; f",
  *(f"{T} {a} {R}" for a in ("-v","-o /tmp/t --","--verbose","--output=/tmp/t","--output /tmp/t","-f %e","--format=%e","--format %e --","-a -q -p","--verb","--out=/tmp/t","--out /tmp/t","--form=%e","--qui","--por","--app","-l")),
  f"command time -v {R}",*(f"stdbuf {a} {R}" for a in ("-o0 --","--output=L --","--out=0","--out=0 --","--err=0","--in=0")),
  f"busybox {R}",f"busybox -- {R}",*(f"busybox {s} -c '{R}'" for s in ("ash","ksh","mksh")),
  ),"untracked","only.txt")
  self._ok((
  "function f { echo ok; }; f","cd dir* && echo ok","time echo ok",f"{T} -v echo ok","stdbuf -o0 -- echo ok",
  "busybox echo ok",f"{T} --verb echo ok","stdbuf --out=0 echo ok",f"{T} --help {R}",
  *(f"busybox {s} -c 'echo ok'" for s in ("ash","ksh","mksh")),
  ))
  self.assertIn(_K3,self.reason("rm {only,nope}.txt"))
  self.assertIn(_K3,self.reason("rm file{1..3}.txt"))
  self.assertIn(_K9,self.reason("cd dir* && rm -f precious.txt"))
  for attr in ("remove","unlink","rmtree","rmdir"):
   self.assertIn("indirect Python delete via getattr",self.reason(f"python3 -c \"import os; getattr(os, '{attr}')('only.txt')\""))
  self.assertEqual("",self.reason("python3 -c \"import os; getattr(os, 'getcwd')()\""))
  match,tf,tv=G._match_long_option,("--verbose","--portability","--append","--quiet"),("--output","--format")
  for opt,exp in (("--verb","flag"),("--verbose","flag"),("--por","flag"),("--app","flag"),("--qui","flag"),("--out=/tmp/t","flag"),("--out","value"),("--output","value"),("--form=%e","flag"),("--format","value"),("--help",None),("--",None),("-v",None)):
   self.assertEqual(exp,match(opt,tf,tv))
  self.assertIsNone(match("--o",("--output","--outfile"),()))
  for opt,exp in (("--out=0","flag"),("--err=0","flag"),("--in=0","flag"),("--out","value"),("--error","value")):
   self.assertEqual(exp,match(opt,(),("--input","--output","--error")))
 def test_213_source_stdin_and_quoted_braces_and_cmd_sub_heads(self):
  self._write_only();R,P="rm -f only.txt",f"rm -f {self.precious}"
  for cmd in (
  *(f"{s} <<'EOF'\n{R}\nEOF" for s in ("source /dev/stdin",". /dev/stdin","source /proc/self/fd/0",". /proc/self/fd/0","source /dev/fd/0",". /dev/fd/0","source -- /dev/stdin",". -- /dev/stdin","source /dev//stdin","source //dev/stdin",". //dev/stdin","source ///dev/stdin","source //proc/self/fd/0",". //dev/fd/0","source /proc/thread-self/fd/0",". /proc/thread-self/fd/0","source //proc/thread-self/fd/0")),
  f"source /dev/stdin <<EOF\n{R}\nEOF",f"bash -c \"source /dev/stdin <<'EOF'\n{R}\nEOF\"",f". /dev/stdin <<-EOF\n\t{R}\n\tEOF",
  *(f"{s} <<< '{R}'" for s in ("source /dev/stdin",". /dev/stdin","source /proc/thread-self/fd/0")),
  *(f"cat <<'EOF' | {s}\n{R}\nEOF" for s in ("source /dev/stdin",". /dev/fd/0")),
  "source /dev/stdin <<'EOF'\npython3 -c \"import os; os.remove('only.txt')\"\nEOF",
  ):
   r=self.reason(cmd);self.assertIn("untracked",r);self.assertIn("only.txt",r)
  for cmd in (
  *(f"{s} <<'EOF'\n{P}\nEOF" for s in ("cd /dev && source stdin","cd /dev && . stdin","cd /dev && source ./stdin","cd /dev/fd && source 0","cd / && source dev/stdin","cd / && . dev/fd/0","cd /proc && source self/fd/0","cd /proc && source thread-self/fd/0","cd /dev && source ../proc/self/fd/0",'cd "$T" && source /dev/stdin')),
  f"cd /dev/fd && . 0 <<< '{P}'",*(f"{s}\n{P}\nEOF" for s in ("cd / && cat <<'EOF' | source dev/stdin","cd /dev/fd && cat <<'EOF' | . 0")),
  ):
   r=self.reason(cmd);self.assertIn("untracked",r);self.assertIn("precious.txt",r)
  self.assertIn(_K9,self.reason('cd "$T" && source /dev/stdin <<\'EOF\'\nrm -f foo\nEOF'))
  for cmd in (
  *(f"{s} <<'EOF'\n{R}\nEOF" for s in ("source /proc/$$/fd/0",". /proc/$$/fd/0","source /proc/`echo self`/fd/0")),
  f"source /proc/$$/fd/0 <<< '{R}'",*(f"cat <<'EOF' | {s}\n{R}\nEOF" for s in ("source /proc/$$/fd/0",". /dev/`echo fd`/0")),
  ):
   r=self.reason(cmd);self.assertTrue("cannot tell" in r or "only.txt" in r,r)
  self._ok((
  "source /dev/stdin <<'EOF'\necho ok\nEOF",". /dev/stdin <<'EOF'\necho ok\nEOF",f"source /dev/stdin <<'EOF'\necho {R}\nEOF",
  ". /proc/self/fd/0 <<'EOF'\nprintf 'ok\\n'\nEOF","source /dev/stdin <<< 'echo ok'",
  *(f"{s} <<'EOF'\n{R}\nEOF" for s in ("source ./env.sh",". ./env.sh","source stdin","cd /dev && source ./env.sh")),
  f"cat <<'EOF' | source ./env.sh\n{R}\nEOF",f"source ./env.sh <<< '{R}'",
  f"cd / && source ./env.sh <<'EOF'\n{P}\nEOF",f"cd /tmp && source env.sh <<'EOF'\n{P}\nEOF",
  ))
  _w(self.repo/"{only,nope}.txt","only copy");_w(self.repo/"file{1..3}.txt","only copy")
  for cmd in ("rm -f '{only,nope}.txt'",'rm -f "{only,nope}.txt"',r"rm -f \{only,nope\}.txt",r"rm -f $'{only,nope}.txt'","rm -f -- '{only,nope}.txt'","rm -f '{only,nope}'.txt",'rm -f {"only,nope"}.txt',"rm -f 'file{1..3}.txt'",r"rm -f file\{1..3\}.txt"):
   r=self.reason(cmd);self.assertNotIn(_K3,r);self.assertIn("untracked",r)
  for cmd in ("rm -f {only,nope}.txt","rm {only,nope}.txt","rm -f file{1..3}.txt",'rm -f {only,"nope"}.txt',"rm -f {only,nope}.txt '{only,nope}.txt'"):
   self.assertIn(_K3,self.reason(cmd))
  self.assertEqual("",self.reason("rm -f '{does-not-exist,either}.txt'"))
  self._ok((
  "$(echo ls)","$(echo /bin/ls) -la","$( printf echo ) hello","$(printf 'echo') hello",f"$(printf echo) {R}","`echo ls`","`printf echo` ok",
  *(f"$(echo {x}) -la" for x in ("ls","'ls'","/bin/ls","./ls","/usr/bin/ls","/bin/./ls","/bin/../bin/ls","//bin/ls","/usr/local/bin/ls","/opt/homebrew/bin/ls","/Bin/ls","/usr/bin/X11/ls")),
  *(f"$(echo {x}) only.txt" for x in ("cat","./cat","head","tail","wc","grep","rg")),
  *(f"$(echo {x})" for x in ("./ls","../ls","foo/ls","pwd","date","true","false","uname","whoami","id","ruby","node","perl")),
  *(f"$(echo {x}) victim.txt" for x in ("/tmp/evil/ls","/var/tmp/ls","/bin/../tmp/evil/ls")),
  ))
  self._hit((
  *(f"{c} -f only.txt" for c in ("$(echo rm)","$(echo 'rm')","$(printf 'rm')","$(printf rm)","$(printf '%s%s' r m)","$(printf '%s' rm)","$(echo r; echo m)","$(echo r && echo m)","$(echo /bin/rm)","`echo rm`","`printf '%s%s' r m`")),
  f"$(echo ls; {R})",f"$({R}; echo ls)","$(echo ls >/tmp/ce-delete-guard-213)",f"$(echo bash) -c '{R}'",
  "$(echo python3) -c \"import os; os.remove('only.txt')\"",f"$(echo env) {R}","$(echo unlink) only.txt",
  "$(echo mv) only.txt /tmp/ce-delete-guard-213-dest","$(echo perl) -e 'unlink(\"only.txt\")'","$(echo /usr/bin/perl) -e 'unlink(\"only.txt\")'",
  ),_K2)
 def test_213_217_230_233_indirect_python_deletes(self):
  O,S,P="import os\n","import shutil\n","from pathlib import Path\n"
  T,G,OB,B="('only.txt')","getattr(","obj = object()\n","from builtins import getattr as ga\n"+O
  D,SD,V,VS="os.__dict__","shutil.__dict__","vars(os)","vars(shutil)"
  getattr_refused=(
  *(O+s for s in (f"{G}os, 'rem' + 'ove'){T}",f"{G}os, 'rem' 'ove'){T}",f'{G}os, f"{{\'rem\'}}{{\'ove\'}}"){T}',f"{G}os, ''.join(['rem', 'ove'])){T}",f"{G}os, str.join('', ['rem', 'ove'])){T}",f"{G}os, 'un' + 'link'){T}",f"{G}os, 'rm' + 'dir'){T}",f"name = 'remove'\n{G}os, name){T}",f"name = 'getcwd'\n{G}os, name)()",f"{G}os, '{{}}'.format('remove')){T}",f"builtins.{G}os, 'rem' + 'ove'){T}",f"__builtins__.{G}os, 'rem' + 'ove'){T}",f"builtins.{G}os, 'remove'){T}",f"{G}os, 'removedirs'){T}",f"{G}os, 'remove' + 'dirs'){T}",f"builtins.{G}os, 'removedirs'){T}",f"g = getattr\ng(os, 'remove'){T}",f"g = builtins.getattr\ng(os, 'remove'){T}")),
  f"{S}{G}shutil, 'rm' + 'tree'){T}",f"{OB}{G}obj, 'rem' + 'ove'){T}",f"import os as operating_system\n{G}operating_system, 'rem' + 'ove'){T}",
  f"{S}name = 'copy'\n{G}shutil, name)('a', 'b')",f"import pathlib\nname = 'Path'\n{G}pathlib, name)",
  f"{P}name = 'unlink'\n{G}Path{T}, name)()",f"{P}{G}Path{T}, 'un' + 'link')()",
  f"{OB}{G}obj, '{{}}'.format('remove')){T}",f"{OB}{G}obj, '%s%s' % ('rem', 'ove')){T}",
  f"import builtins as b\n{O}b.{G}os, 'rem' + 'ove'){T}",
  *(B+s for s in (f"ga(os, 'rem' + 'ove'){T}",f"ga(os, 'unlink'){T}",f"ga(os, 'removedirs'){T}",f"g = ga\ng(os, 'unlink'){T}")),
  f"{OB}__builtins__.{G}obj, 'removedirs'){T}",
  )
  for src in getattr_refused:self.assertIn("indirect Python delete via getattr",self.reason(self._py(src)),src)
  dict_refused=(
  *(O+s for s in (f"{D}['remove']{T}",f"{D}['rem' + 'ove']{T}",f"{D}['un' + 'link']{T}",f"{D}['rm' + 'dir']{T}",f"{D}['removedirs']{T}",f"key = 'remove'\n{D}[key]{T}",f"{D}[f\"{{'rem'}}{{'ove'}}\"]{T}",f"{D}.get('remove'){T}",f"{D}.get('rem' + 'ove'){T}",f"{D}.pop('unlink'){T}",f"{D}.setdefault('rmdir'){T}",f"name = 'remove'\n{D}.get(name){T}",f"fn = {D}['remove']\nfn{T}",f"fn = {D}.get('remove')\nfn{T}",f"d = {D}\nd['remove']{T}",f"d = {D}\nd.get('unlink'){T}",f"{D}.get(key='remove'){T}",f"{D}.__getitem__('remove'){T}",f"{V}['remove']{T}",f"{V}.get('remove'){T}",f"{V}.__getitem__('unlink'){T}",f"d = {V}\nd['remove']{T}",f"fn = {V}['remove']\nfn{T}",f"o = os\no.__dict__['remove']{T}",f"o = os\no.__dict__.get(key='rmdir'){T}",f"{G}os, '__dict__')['remove']{T}",f"d = {G}os, '__dict__')\nd['remove']{T}",f"vars(*(os,))['remove']{T}","vars(*(os,))['getcwd']()",f"builtins.__dict__['vars'](os)['remove']{T}",f"{G}builtins, '__dict__')['vars'](os)['remove']{T}",f"{G}vars, '__call__')(os)['remove']{T}",f"object.__getattribute__(vars, '__call__')(os)['remove']{T}",f"builtins.object.__getattribute__(vars, '__call__')(os)['remove']{T}",f"object.__getattribute__(builtins, 'vars')(os)['remove']{T}",f"(lambda v: v(os)['remove']{T})(vars)")),
  *(S+s for s in (f"{SD}['rmtree']{T}",f"{SD}['rm' + 'tree']{T}",f"{SD}.get('rmtree'){T}",f"fn = {SD}['rmtree']\nfn{T}",f"{SD}.pop('rm' + 'tree'){T}",f"{SD}.pop(key='rmtree'){T}",f"{SD}.__getitem__('rmtree'){T}",f"{VS}['rmtree']{T}",f"d = {VS}\nd.get('rmtree'){T}",f"s = shutil\ns.__dict__['rmtree']{T}",f"{G}shutil, '__dict__')['rmtree']{T}",f"{G}shutil, '__dict__').get('rmtree'){T}",f"fn = {G}shutil, '__dict__')['rmtree']\nfn{T}")),
  f"import os as operating_system\noperating_system.__dict__['remove']{T}",f"import shutil as su\nsu.__dict__['rmtree']{T}",
  f"v = vars; v(os)['remove']{T}",f"v1 = vars; v2 = v1; v2(os)['remove']{T}",f"from builtins import vars as v; v(os)['remove']{T}",
  "import builtins as b; b.vars(shutil)['rmtree']('dir')",f"__builtins__.vars(os)['unlink']{T}",f"a = b = vars; a(os)['remove']{T}",f"v: object = vars\nv(os)['unlink']{T}",
  *(f"(v := vars)(os)['{k}']{T}" for k in ("remove","unlink")),f"(v := vars)(shutil)['rmtree']{T}",f"(v := vars)\nv(os)['remove']{T}",f"(v := __builtins__['vars'])(os)['unlink']{T}",
  *(f"__builtins__['vars'](os)['{k}']{T}" for k in ("remove","unlink")),f"__builtins__['vars'](shutil)['rmtree']{T}",f"__builtins__['va' + 'rs'](os)['remove']{T}",
  *(f"builtins['vars'](os)['{k}']{T}" for k in ("remove","unlink")),f"builtins['vars'](shutil)['rmtree']{T}",f"import builtins as b\nb['vars'](os)['unlink']{T}",
  *(f"{G}builtins, 'vars')(os)['{k}']{T}" for k in ("remove","unlink")),f"{G}builtins, 'vars')(shutil)['rmtree']{T}",f"{G}__builtins__, 'vars')(os)['remove']{T}",f"{G}builtins, 'va' + 'rs')(os)['unlink']{T}",
  f"g = getattr\ng(builtins, 'vars')(os)['remove']{T}",f"from builtins import getattr as ga\nga(__builtins__, 'vars')(shutil)['rmtree']{T}",f"v = {G}builtins, 'vars')\nv(os)['remove']{T}",
  *(f"vars.__call__(os)['{k}']{T}" for k in ("remove","unlink")),f"vars.__call__(shutil)['rmtree']{T}",
  *(f"v = vars\nv.__call__(os)['{k}']{T}" for k in ("remove","unlink")),f"v = vars\nv.__call__(shutil)['rmtree']{T}",f"__builtins__.vars.__call__(os)['unlink']{T}",
  )
  for src in dict_refused:self.assertIn("indirect Python delete",self.reason(self._py(src)),src)
  allowed_py=(
  *(O+s for s in (f"{G}os, 'getcwd')()",f"{G}os, 'get' + 'cwd')()",f'{G}os, f"{{\'getcwd\'}}")()',f"{G}os, ''.join(['get', 'cwd']))()",f"builtins.{G}os, 'getcwd')()",f"__builtins__.{G}os, 'get' + 'cwd')()",f"g = getattr\ng(os, 'getcwd')()","g = len\n",f"{D}['getcwd']()",f"{D}['get' + 'cwd']()",f"name = {D}['remove']",f"{D}.get('getcwd')()",f"{D}.get('get' + 'cwd')()",f"fn = {D}['getcwd']\nfn()",f"fn = {D}.get('getcwd')\nfn()",f"d = {D}\nd['getcwd']()",f"fn = {D}.get('remove')",f"{D}.get(key='getcwd')()",f"{D}.__getitem__('getcwd')()",f"{V}['getcwd']()",f"{V}.get('getcwd')()",f"d = {V}\nd['getcwd']()","o = os\no.__dict__['getcwd']()",f"{G}os, '__dict__')['getcwd']()",f"{G}os, '__dict__').get(key='getcwd')()",f"fn = {V}['getcwd']\nfn()","builtins.__dict__['vars'](os)['getcwd']()","builtins.__dict__['vars']()",f"{G}builtins, '__dict__')['vars'](os)['getcwd']()",f"{G}builtins, '__dict__')['vars']()",f"{G}vars, '__call__')(os)['getcwd']()",f"{G}vars, '__call__')()","object.__getattribute__(vars, '__call__')(os)['getcwd']()","(lambda v: v(os)['getcwd']())(vars)")),
  f"{P}{G}Path{T}, 'exists')()",f"{P}{G}Path{T}, 'name')",f"{OB}key = 'remove'\n{G}obj, key)",f"{OB}{G}obj, obj.__class__.__name__)",
  f"import builtins as b\n{O}b.{G}os, 'getcwd')()",f"{B}ga(os, 'getcwd')()",f"from builtins import open as ga\n{O}ga{T}",f"{OB}key = 'removedirs'\n{G}obj, key)",
  "import os as operating_system\noperating_system.__dict__['getcwd']()",
  *(S+s for s in (f"{SD}['copy']",f"{SD}.get('copy')","s = shutil\ns.__dict__['copy']",f"{G}shutil, '__dict__')['copy']")),
  "v = vars; v(os)['getcwd']()","from builtins import vars as v; v(os)['getcwd']()","v = vars; v()","(v := vars)(os)['getcwd']()",
  "__builtins__['vars'](os)['getcwd']()","builtins['vars'](os)['getcwd']()",f"{G}builtins, 'vars')(os)['getcwd']()",f"{G}__builtins__, 'vars')(os)['getcwd']()","vars.__call__(os)['getcwd']()","v = vars\nv.__call__(os)['getcwd']()",
  )
  self._ok(self._py(s) for s in allowed_py)
 def test_213_229_pipes_cat_eval_and_windows_heads(self):
  self._write_only();R,ER,PR="rm -f only.txt","echo 'rm -f only.txt' | ","printf "
  PY="echo 'import os; os.remove(\"only.txt\")' | "
  self._hit((
  f"eval 'bash' <<'EOF'\n{R}\nEOF",f'eval "source /dev/stdin" <<\'EOF\'\n{R}\nEOF',f"eval 'bash' <<< '{R}'",f"eval 'sh' <<'EOF'\n{R}\nEOF",f"eval <<'EOF'\n{R}\nEOF",
  *(ER+t for t in ("bash","sh","source /dev/stdin",". /dev/stdin","source //dev/stdin","bash -c 'source /dev/stdin'","bash -lc 'source /dev/stdin'","sh -c '. /dev/stdin'","cat | bash","tee /dev/null | bash","cat | tee /dev/null | bash","tee /dev/null | cat | sh","cat -s | bash","cat --squeeze-blank | bash","cat -s -u | bash","cat -u | bash")),
  *(f"{PR}{p}" for p in (f"'{R}' | bash",f"'{R}' | source /dev/fd/0",f"'%s' '{R}' | bash",f"'%s\\n' '{R}' | bash",f"'%s\\n' '{R}' | bash -c '. /dev/stdin'","'%s\\n' 'import os' 'os.remove(\"only.txt\")' | python3")),
  f"echo {R} | bash",*(PY+t for t in ("python3","python","cat | python3")),
  f"echo -n '{R}' | bash",f"cat <<< '{R}' | sh",f"cat -s <<< '{R}' | sh",f"cat <<'EOF' | sh\n{R}\nEOF",
  ),"untracked","only.txt")
  self._hit((f"cd /dev && echo 'rm -f {self.precious}' | source stdin",f"echo 'rm -f {self.precious}' | . /proc/self/fd/0",f"echo 'rm -f {self.precious}' | bash -c 'source /dev/stdin'"),"untracked","precious.txt")
  self._hit((
  "echo -e 'rm\\040-f\\040only.txt' | bash","echo -e 'rm\\x20-f\\x20only.txt' | bash","echo -E 'rm\\040-f\\040only.txt' | bash",
  "echo -ne 'rm\\040-f\\040only.txt' | bash","echo -en 'rm\\x20-f\\x20only.txt' | sh","echo 'rm\\040-f\\040only.txt' | bash","echo -e 'hello' | bash",
  "echo {rm,-f,only.txt} | bash","echo {rm,-f,only.txt} | sh",f"{PR}'%s' {{rm,-f,only.txt}} | bash",f"{PR}{{rm,-f,only.txt}} | bash","echo {hello,world} | bash",
  *(f"{s}\nrm -f /abs/precious.txt\nEOF" for s in ('cd "$(echo /dev)" && source stdin <<\'EOF\'','cd "$(echo /dev)" && . stdin <<\'EOF\'','cd /dev && cd "$(echo .)" && source stdin <<\'EOF\'','cd /dev && cd "$(echo .)" && . stdin <<\'EOF\'')),
  'cd "$(echo /dev)" && source stdin <<< \'rm -f /abs/precious.txt\'','cd "$(echo /dev)" && echo \'rm -f /abs/precious.txt\' | source stdin',
  'cd "$(echo /dev)" && echo \'rm -f /abs/precious.txt\' | . stdin','cd "$(echo /tmp)" && source ./env.sh <<\'EOF\'\necho ok\nEOF',
  ),"cannot tell")
  self._hit((
  *(f"{ER}cat {c}" for c in ("-n | bash","-b | bash","-A | bash","-v | bash","-E | bash","-T | bash","-ns | bash","-sn | sh","-n | source /dev/stdin","-n | . /dev/stdin")),
  "echo 'echo ok' | cat -n | bash",f"{PY}cat -n | python3",f"cat -v <<< '{R}' | sh",f"cat -n <<< '{R}' | sh",
  f"cat -n <<'EOF' | sh\n{R}\nEOF","cat -v <<'EOF' | bash\necho ok\nEOF",
  ),"cat flag changes the piped script")
  self._ok((
  "eval 'bash' <<'EOF'\necho ok\nEOF",'eval "source /dev/stdin" <<\'EOF\'\necho ok\nEOF',"eval 'bash' <<< 'echo ok'","eval 'echo ok'",
  "echo 'hello' | bash","echo 'echo ok' | bash",f"{PR}'echo ok' | bash","echo 'hello' | source /dev/stdin","echo 'echo ok' | . /dev/stdin",
  f"{ER}cat",f"{PR}'{R}' | cat","echo -n 'echo ok' | bash","echo '{rm,-f,only.txt}' | bash",f"{PR}'%s' '{{rm,-f,only.txt}}' | bash",
  f"{ER}bash -c 'echo ok'",f"{ER}bash -lc 'echo ok'","echo 'hello' | bash -c 'source /dev/stdin'","echo 'echo ok' | sh -c '. /dev/stdin'",
  "echo 'print(1)' | python3","echo 'print(1)' | python",f"{PR}'%s\\n' 'print(1)' | python3",
  *(f"echo 'echo ok' | {t}" for t in ("cat | bash","tee /dev/null | bash","cat -s | bash","cat --squeeze-blank | bash","cat -u | bash")),
  "source ./env.sh <<'EOF'\necho ok\nEOF",
  *(f"{s} <<'EOF'\n{R}\nEOF" for s in ("source ./env.sh",". ./env.sh","cd /tmp && source ./env.sh","cd /dev && source ./env.sh","source stdin")),
  ))
  W,WR=r"C:\Windows\System32"+"\\",r"C:\Windows"
  for tok in (f"{W}ls.exe",r"C:\WINDOWS\SYSTEM32\ls.exe",f"{W}ls.EXE"):
   self.assertTrue(G._printed_head_is_safe(tok,system_root=WR),tok)
  self.assertTrue(G._printed_head_is_safe(r"D:\Windows\System32\ls.exe",system_root=r"D:\Windows"))
  self.assertFalse(G._printed_head_is_safe(f"{W}ls.exe",system_root=r"D:\Windows"))
  for tok in (f"{W}..\\Temp\\ls.exe",r"C:\Temp\ls.exe",r"%SystemRoot%\System32\ls.exe",f"{W}ls.exe:evil",f"{W}ls.cmd",f"{W}ls.bat",f"{W}ls.com",f"{W}ls.exe.",f"{W}ls.exe ",f"{W}WindowsPowerShell\\v1.0\\ls.exe",f"\\\\?\\{W}ls.exe",r"\\Windows\System32\ls.exe",r"C:Windows\System32\ls.exe"):
   self.assertFalse(G._printed_head_is_safe(tok,system_root=WR),tok)
  if os.name!="nt":self.assertEqual("",G.block_reason("$(echo C:/Windows/System32/ls.exe) only.txt",self.repo))
class ConsolidatedDeleteGuard237_240_251Test(_RepoGuardBase):
 """Consolidated #237/#235/#240/#251/#262 delete guard & parser tests."""
 def test_237_mv_computed_heads_and_235_stop_job_and_docs(self):
  tree=self.repo/"allure-results";tree.mkdir()
  for i in range(44):_w(tree/f"file-{i}.txt","x")
  self.assertEqual("",self.reason('mv allure-results "target/allure-prev-x"'))
  _w(self.repo/"a","a");_w(self.repo/"existing_untracked_file","old")
  self._hit(('mv a "/tmp/outside-repo"',"mv a existing_untracked_file"),"untracked","matched `")
  self.assertEqual("",self.reason(textwrap.dedent("cat <<'EOF'\nsuite\nEOF\nsed -e 's/a/b/' pom.xml\nmvn -q test\nnohup bash -c 'echo hi' &\n\"$MVN_BIN\" test\n")))
  (self.repo/"dir").mkdir();_w(self.repo/"dir"/"only.txt","x");_w(self.repo/"file","x")
  self._hit(("rm -rf dir",),"untracked","matched `","rm -rf dir")
  self._hit(("CMD=rm; $CMD file",),_K2,"matched `","$CMD")
  hook=hooks_root(ROOT)/"guard.py"
  for state,expect in (("live",True),("done",False),("stopped",False),(None,False)):
   with _TD() as tmp:
    cwd=Path(tmp)
    if state:
     d=cwd/_K1/"jobs"/"emulator";d.mkdir(parents=True)
     _w(d/"lease.json",json.dumps({"state":state,"pid":os.getpid(),"command":"appium","heartbeat_at":time.time(),"stale_s":3600}))
    env={k:v for k,v in os.environ.items() if k!="CHAOS_ENGINE_JOBS_DIR"}|{"TMPDIR":tmp,"TEMP":tmp,"TMP":tmp,"CHAOS_ENGINE_STORE_REFRESH":"0","PYTHONDONTWRITEBYTECODE":"1"}
    res=subprocess.run([sys.executable,str(hook)],input=json.dumps({"hook_event_name":"Stop","session_id":"wave1-235","cwd":str(cwd)}),capture_output=True,text=True,check=False,env=env,cwd=str(cwd))
    if expect:
     self.assertIn("emulator",res.stdout);self.assertIn(str(os.getpid()),res.stdout);self.assertIn("tool.py job stop emulator",res.stdout)
    else:
     self.assertNotIn("Background tasks still running",res.stdout);self.assertNotIn("tool.py job stop",res.stdout)
  text=execution_workflows_corpus(ROOT)
  for tok in ("description:","adb devices","max-time",'MSYS2_ARG_CONV_EXCL="--base-path"',"unsupported OS","getent"):self.assertIn(tok,text)
  self.assertIn("never",text.casefold())
  self.assertIn("windows-mobile-start.md",_r(references_root(ROOT)/"execution-workflows.md"))
  durable=_r(references_root(ROOT)/"durable-jobs.md")
  self.assertIn("bounded timeout",durable);self.assertIn("windows-mobile-start.md",durable)
 def test_237_self_cleanup_and_fd_redirection_boundary(self):
  from runtime import worktree_overlay as wo
  from rules.operation_boundary_pkg import parser,policy
  with _TD() as raw:
   primary=_origin_repo(Path(raw),"repo",{"README.md":"base\n"})
   for rel,body in ((".chaos-engine/skills/chaos-engine/SKILL.md","# CE\n"),(".chaos-engine/VERSION","1.20261206.15\n"),(".grok/rules/companions.md","# companions\n"),(".claude/skills/chaos-engine/SKILL.md","# claude\n"),(".agents/skills/chaos-engine/SKILL.md","# agents\n")):
    t=primary/rel;_mk(t.parent);_w(t,body)
   wt=primary/_K1/"worktrees"/"epic-652";wt.parent.mkdir(parents=True);_wt_add(primary,"epic-652",wt)
   wo.materialize(primary,wt,transactional=True)
   cmds=("rm -rf .chaos-engine-state/worktrees/epic-652","rm -rf .chaos-engine-state/worktrees/epic-652/.grok",f"git worktree remove {wt}")
   for cmd in cmds:self.assertEqual("",G.block_reason(cmd,primary,primary))
   companions=wt/".grok"/"rules"/"companions.md";_w(companions,"# edited by user\n")
   for cmd in cmds:self.assertIn(".grok/rules/companions.md",G.block_reason(cmd,primary,primary))
   _w(companions,"# companions\n");_w(wt/"notes.txt","user notes\n")
   self.assertIn("notes.txt",G.block_reason(cmds[0],primary,primary));(wt/"notes.txt").unlink()
   _w(wt/"feature.txt","work\n");git(wt,"add","feature.txt");git(wt,"commit","-qm","unmerged")
   self.assertTrue(G.block_reason(cmds[0],primary,primary));git(wt,"reset","-q","--hard","origin/main")
   git_dir=Path(subprocess.check_output(["git","-C",str(wt),"rev-parse","--path-format=absolute","--git-dir"],text=True).strip())
   _w(git_dir/"locked","other session\n")
   self.assertIn("locked",G.block_reason(cmds[0],primary,primary))
   _w(primary/"dirty.txt","dirty\n")
   self.assertTrue(G.block_reason(f"rm -rf {primary}",primary.parent,primary))
  dc="tool.py delete-check --code ABCD12 --command 'rm -rf foo' 2>&1"
  self.assertEqual([dc],parser._command_pieces(dc))
  for benign in (dc,"python3 .chaos-engine/tool.py delete-check --code ABCD12 --command 'rm -rf foo' 1>&2",'gh issue create --title "delete-check --code ABCD12" --body "notes"'):
   self.assertIsNone(policy.relayed_delete_block(benign))
  for blocked in ("cleanup --delete-code ABCD12",f"{dc}; cleanup --delete-code ABCD12",'gh issue create --title "$(cleanup --delete-code ABCD12)"'):
   self.assertEqual("relayed-delete-code",policy.relayed_delete_block(blocked))
 def test_240_gh_heredoc_body_file_and_adversarial_bypasses(self):
  p,GH=self.precious,'gh issue create --title "t" --body '
  self._ok((
  'gh issue create --repo o/r --title "t" --body-file /tmp/body.md','gh pr create --title "t" --body-file /tmp/pr-body.md',
  "gh issue comment 240 --body-file /tmp/comment.md","gh -R o/r pr edit 240 --body-file /tmp/edit.md",
  'echo "$(a[1<<2]=5; echo "rm -rf")"',"echo \"$(a[1<<2]=5; echo 'rm -rf')\"",f'{GH}"don\'t worry',
  ))
  gh_prefixes=('gh issue create --repo o/r --title "t"','gh pr create --title "t"',"gh issue comment 240","gh pr comment 240","gh issue edit 240","gh pr edit 240",'gh -R owner/repo issue create --title "t"','GH_HOST=github.com gh --repo o/r pr create --title "t"','gh --repo=o/r issue comment 240')
  gh_bad=[f'{x} --body "$(cat <<\'EOF\'\ndon\'t run rm -rf /\nEOF\n)"' for x in gh_prefixes]+[f'{GH}"don\'t run rm -rf precious.txt','FOO=1 gh -R owner/repo pr comment 12 --body "$(unclosed rm -rf precious.txt','cd /tmp && /usr/bin/gh issue edit 5 --body "$(unclosed rm -rf precious.txt','gh --repo=owner/repo pr create --body "$(unclosed rm -rf precious.txt']
  self._hit(gh_bad,"unparsable delete:","--body-file")
  for cmd in ('rm -rf "$(unclosed','rm -rf "unterminated','echo "$(cat <<\'EOF\'\ndon\'t run rm -rf precious.txt\nEOF\n)"','echo "gh issue create"; rm -rf "$(unclosed',"echo 'gh pr edit 1'; rm -rf \"$(unclosed",'echo hi # ; gh issue create\nrm -rf "$(unclosed'):
   r=self.reason(cmd);self.assertIn("unparsable delete:",r);self.assertNotIn("--body-file",r)
  t0=time.monotonic();r_long=self.reason("gh -a "*8000+'rm -rf "$(unclosed')
  self.assertLess(time.monotonic()-t0,0.5);self.assertIn("unparsable delete:",r_long);self.assertNotIn("--body-file",r_long)
  t1=time.monotonic()
  self.assertFalse(G._is_gh_body_command("gh "+" ".join(f"-f{i}" for i in range(60))+" status"))
  self.assertLess(time.monotonic()-t1,0.5)
  self._hit((
  f'{GH}"$(rm -rf {p})"',*(f'{GH}"$(cat <<\'EOF\'\nhi\nEOF\n)" {sep} rm -rf {p}' for sep in (";","&&","|")),
  f'{GH}"$(cat <<EOF\n$(rm -rf {p})\nEOF\n)"',f'{GH}"$(cat <<EOF\n`rm -rf {p}`\nEOF\n)"',
  f'{GH}"$(bash <<\'EOF\'\nrm -rf {p}\nEOF\n)"',f'{GH}"$(cat <<\'EOF\' | sh\nrm -rf {p}\nEOF\n)"',
  f'gh issue create --title "$(rm -rf {p})" --body "ok"',
  ),"untracked","precious.txt")
  for sep_open in ("$(","<(",">("):
   self.assertIn("Delete guard",self.reason(f'{GH}"$(true <<\'OUTER\' {sep_open}cat <<\'INNER\'\ndon\'t\nOUTER\nINNER\n)\n)\nOUTER\nrm -rf {p}\n)"'))
  self._hit((f'{GH}"$( (true)#<<\'EOF\'\n)"; rm -rf {p}; exit 0 # "\nEOF\n)"',f'{GH}"$(a[1<<EOF ]=0\n)"; rm -rf {p}; exit 0\nEOF\n)"'),"Delete guard")
  raw_del=execution_workflows_corpus(ROOT).split("\n## Delegation\n",1)[1].split("\n## ",1)[0]
  del_sec=raw_del.casefold()
  for tok in ("canary","stall","fallback ladder","pytest -n auto","targeted"):self.assertIn(tok,del_sec)
  self.assertRegex(del_sec,r"short-timeout|readiness check")
  self.assertIn('python3 -c "import xdist"',raw_del)
  self.assertRegex(_r(references_root(ROOT)/"preserved-decisions.md"),r"3[–-]5\s*min")
  for forbidden in (r"\bopenai\b",r"\banthropic\b",r"\bclaude[-_0-9]",r"\bgpt[-_0-9]",r"\bgemini[-_0-9]",r"\bdeepseek\b",r"\bqwen\b",r"\bgrok\b",r"\bopenrouter\b"):
   self.assertIsNone(re.search(forbidden,del_sec))
 def test_251_parser_case_continuations_and_arrays(self):
  R="rm -rf precious.txt"
  self._hit((
  f'echo "$((true); {R})"',f'echo "$((cat <<\'EOF\'\nhi\nEOF\n); {R})"',f"cat <<EO\\\nF\n$({R})\nEOF\n",
  *(f'echo "$({s})"' for s in (
  f"case x in x) {R};; esac",f"case y in x) echo esac;; y) {R};; esac",f"if case x in x) {R};; esac; then :; fi",
  f"while case x in x) {R}; false;; esac; do :; done",f"until case x in x) {R};; esac; do :; done",
  f"time case x in x) {R};; esac",f"case esac in a|esac) {R};; esac",f"case y in x) esac=1;; y) {R};; esac",
  f'case "esac=1" in x) true;; esac=1) {R};; esac',f"case y in x) true; esac-foo;; y) {R};; esac",
  f"case x in (a|b) {R};; esac",f"case x in (a|b) echo esac;; y) {R};; esac",f"time -p case x in x) {R};; esac",
  f"time -- case x in x) {R};; esac",f"! time -p case x in x) {R};; esac",f"coproc case x in x) {R};; esac; wait",
  f"coproc mycp case x in x) {R};; esac; wait",f"case esac in a) true;; (esac) {R};; esac",f"case esac in\n(esac) {R};; esac",
  f"case y in x) echo $(:) esac;; y) {R};; esac",f"case y in x) echo $((0)) esac;; y) {R};; esac",f"case y in x) (:) && echo $(true) esac;; y) {R};; esac",
  f"ca\\\nse x in x) {R};; esac",f"ca\\\nse x in x) {R};; es\\\nac",f"coproc ca\\\nse x in x) {R};; esac; wait",
  f"coproc my\\\ncp case x in x) {R};; esac; wait",f"time -\\\np case x in x) {R};; esac",f"time -\\\n- case x in x) {R};; esac",
  f"time -p\\\n case x in x) {R};; esac",f"time -\\\np ! case x in x) {R};; esac",f"coproc ca\\\r\nse x in x) {R};; esac; wait",
  f"time -\\\r\np case x in x) {R};; esac",f"coproc 'mycp' case x in x) {R};; esac; wait",f'coproc "mycp" case x in x) {R};; esac; wait',
  f"coproc $'mycp' case x in x) {R};; esac; wait",f"coproc my\\cp case x in x) {R};; esac; wait",
  f"time -p >/dev/null case x in x) {R};; esac",f"coproc mycp >/dev/null case x in x) {R};; esac; wait",
  )),
  f"foo=( $({R}) )",f"foo=( <({R}) )",f"foo=( `{R}` )",f'foo=( "$({R})" )',
  ),"untracked","precious.txt")
  self._ok(("echo $((1 + 2))","echo $(( (1 + 2) * 3 ))","echo $((2 * 3 + 4))",'echo "$(case x in x) echo hi;; esac)"','echo "$(echo case)" && echo hi',f"foo=( '$({R})' )",f"foo=( '<({R})' )",f"foo=( '`{R}`' )",f"cat <<EOF\n<({R})\nEOF\n","foo=(a b c)"))
  self.assertEqual(("EOF",False),G._read_heredoc_delimiter("<<EO\\\r\nF\nbody",2)[:2])
  self.assertEqual(("EOF",True),G._read_heredoc_delimiter("<<E\\OF\nbody",2)[:2])
  _bare_push(self.base,self.repo,"origin.git")
  self.assertEqual("",self.reason('echo "$(echo case)" && rm keep.txt'))
  with self.assertRaises(ValueError):G._scan_balanced_paren('echo "$(>',7)
  t0=time.monotonic();big="("+">/dev/null "*4000+"case x in x) echo ok;; esac)"
  self.assertEqual(len(big),G._scan_balanced_paren(big,0));self.assertLess(time.monotonic()-t0,5.0)
  self.assertEqual(["rm -rf run.txt","rm -rf sub.txt"],G._scan_array_cmd_subs("# $(rm -rf comment.txt)\n'$(rm -rf single.txt)' '<(rm -rf single2.txt)' '`rm -rf single3.txt`' $'$(rm -rf ansi.txt)' <(rm -rf run.txt) $(rm -rf sub.txt)"))
 def test_262_force_push_wrappers_and_251_marker_alignment(self):
  boundary=load("chaos_engine_operation_boundary_262",rules_root(ROOT)/"operation_boundary.py")
  gate=load("chaos_engine_test_quality_gate_251",rules_root(ROOT)/"quality_gate_tests.py")
  F="git push -f origin main"
  self.assertEqual(["git push origin main","gh workflow run ci -f key=val"],boundary._shell_statements("git push origin main\ngh workflow run ci -f key=val"))
  self.assertEqual(["echo a","echo b"],boundary._shell_statements("echo a\r\necho b"))
  for cmd in ("echo a \\\nb",'echo "a\nb"',"echo $(printf 'a\nb')","cat <<EOF\nbody\nEOF\n"):self.assertEqual(1,len(boundary._shell_statements(cmd)))
  for allowed in (
  "git push origin main\ngh workflow run ci -f key=val",'gh issue create --body "git push -f -f here"',
  'python3 -c "print(\'git push -f\')"','echo "git push --force here"',"echo git push -f here | cat",
  *(f"{p} echo ok" for p in ("sudo -D /tmp","env --unset NAME","flock /tmp/lock","time -o /tmp/out","exec -a name","exec -c","env -iu NAME","flock -xw 1 /tmp/lock","/usr/bin/time -ao /tmp/out","sudo --shell","setsid -c","env -","doas -u user","flock -u")),
  "flock -c 'echo ok'","env -S 'echo ok'","env -S'-i echo ok'","env -S'echo\\_ok'",
  f"cat <<EOF\n{F}\nEOF\n",f"bash -c 'echo ok' <<EOF\n{F}\nEOF\n",
  ):
   self.assertIsNone(boundary.force_push_block(self.base,allowed),allowed)
  for blocked in (
  "git push origin main -f","git push --force origin main","git push --force-with-lease origin main","git push origin +main",
  f'bash -c "{F}"',f"/bin/bash -c '{F}'",f'bash -c "echo x; {F}"',f'eval "{F}"',"git -C /tmp push -f origin main",
  f"/usr/bin/{F}",f'echo "$({F})"',f"{{ {F}; }}",f"if true; then {F}; fi",f"bash -cl '{F}'",f"bash -c $'{F}'",f'bash -c $"{F}"',
  *(f"{sh} <<'EOF'\n{F}\nEOF\n" for sh in ("bash","sh","dash","ksh","zsh")),
  *(f"{p} {F}" for p in (
  "sudo -u user",">/dev/null","2>/dev/null","env -i","sudo -S","sudo -i","sudo -g wheel","eval --",
  "nice","setsid","stdbuf -oL","ionice -c2","doas","flock","flock /tmp/lock","xargs","xargs -I {}","stdbuf -o L","nice -n 5",
  "ionice --class 2","ionice --classdata 4","ionice -c 2","sudo -D /tmp","sudo --close-from 3","sudo -h localhost","sudo --host localhost",
  "sudo -p prompt","sudo --prompt prompt","sudo -R /","sudo --chroot /","sudo -r unconfined_r","sudo --role unconfined_r",
  "sudo -t unconfined_t","sudo --type unconfined_t","sudo -T 5","sudo --command-timeout 5","sudo -U other","sudo --other-user other",
  "xargs --max-args 1","xargs --max-lines 1","xargs --arg-file /tmp/list","xargs --delimiter ,","xargs --max-procs 1",
  "xargs --max-chars 1000","xargs --process-slot-var SLOT","flock -E 1 /tmp/lock","flock --conflict-exit-code 1 /tmp/lock",
  "env --unset NAME","env -S","env --split-string",
  "flock -c 'echo ok'","flock --command='echo ok'","flock --wait 1 /tmp/lock","time -o /tmp/out","time -f '%e'",
  "time --format '%e'","time --output /tmp/out","/usr/bin/time -o /tmp/out","exec -a name","env -iu NAME","env -vu NAME",
  "env -iC /tmp","env -vC /tmp","flock -xw 1 /tmp/lock","flock -sw 1 /tmp/lock","flock -nw 1 /tmp/lock","flock -ow 1 /tmp/lock",
  "flock -Fw 1 /tmp/lock","/usr/bin/time -ao /tmp/out","/usr/bin/time -qo /tmp/out","/usr/bin/time -vo /tmp/out",
  "/usr/bin/time -po /tmp/out","/usr/bin/time -af '%e'","/usr/bin/time -qf '%e'","/usr/bin/time -vf '%e'",
  "exec -ca name","exec -c","exec -c -a name","exec -a name -c","sudo --shell","sudo -Eu user","setsid -c","setsid -w",
  "env -","doas -u user","doas -C /etc/doas.conf","flock -u",
  ) if p),
  *(f"{p} '{F}'" for p in ("flock -c","flock --command","env -S","env --split-string","flock /tmp/lock -c","flock /tmp/lock --command","flock -E 1 /tmp/lock -c","flock -w 1 /tmp/lock -c","flock --timeout 1 /tmp/lock -c")),
  f"flock --command='{F}'",f"env --split-string='{F}'","env -S 'git' push -f origin main","env --split-string=git push -f origin main",
  "env -Sgit push -f origin main",f"env -S'{F}'","env -iSgit push -f origin main","env -vSgit push -f origin main",f"env -iS'{F}'",
  *(f"env -S'{flag} {F}'" for flag in ("-i","-u NAME","-C /tmp","-v")),"env -S'git\\_push\\_-f\\_origin\\_main'",
  ):
   self.assertEqual("force-push-without-approval",boundary.force_push_block(self.base,blocked),blocked)
  self.assertIn("`assert-justified: <reason>`",_module_text(hooks_root(ROOT)/"guard.py"))
  old="def test_pays():\n    assertEqual(1, 1)\n"
  self.assertIn(_K4,{h["code"] for h in gate.evaluate_content(_K6,"def test_pays():\n    assertTrue(True)\n",old)["hits"]})
  self.assertIn(_K4,{h["code"] for h in gate.evaluate_content(_K6,"def test_pays():\n    run()\n",None)["hits"]})
  for marker in ("assert-justified:","assertion-justified:"):
   self.assertNotIn(_K4,{h["code"] for h in gate.evaluate_content(_K6,f"def test_pays():\n    assertTrue(True)  # {marker} bool contract\n",old)["hits"]})
   self.assertNotIn(_K4,{h["code"] for h in gate.evaluate_content(_K6,f"# {marker} process launch\ndef test_pays():\n    run()\n",None)["hits"]})
  lines={i:f"line {i}" for i in range(1,3001)};t0=time.monotonic()
  self.assertFalse(gate._change_has_token(lines,list(lines.items()),tuple(f"missing-{i}:" for i in range(120))))
  self.assertLess(time.monotonic()-t0,5.0)
 def test_854_gh_heredoc_prose_and_unquoted_sub_boundaries(self):
  p=self.precious
  self._ok(("gh issue create --title 't' --body-file - <<'EOF'\nDon't delete `rm -rf precious.txt` or use 'unmatched.\nEOF\n","gh issue create --title 't' --body-file - <<EOF\nSee `don't delete` in prose\nEOF\n","gh issue close 123 --body-file - <<'EOF'\ndon't delete\nEOF\n"))
  self._hit((f"gh issue create --title 't' --body-file - <<EOF\n$(rm -rf {p})\nEOF\n",f"gh issue create --title 't' --body-file - <<EOF\n`rm -rf {p}`\nEOF\n",f"gh issue create --title 't' --body-file - <<EOF\n$(rm -rf {p}\nEOF\n"),"untracked","precious.txt")
  self._hit((f"gh issue create --title 't' --body-file - <<EOF\n`rm -rf {p}; echo 'unclosed`\nEOF\n",f"gh issue create --title 'unclosed --body-file - <<EOF\n`rm -rf {p}`\nEOF\n",f"gh issue create --title 'unclosed --body-file - <<EOF\n$(rm -rf {p}\nEOF\n"),"unparsable delete")
class TestIssue735MergedWorktreeIgnoredCacheCleanup(unittest.TestCase):
 def test_merged_worktree_with_gitignored_caches_allows_force_remove_while_dirty_or_unmerged_blocks(self):
  with _TD() as td:
   primary=_origin_repo(Path(td),"primary",{".gitignore":"target/\n.pytest_cache/\nnode_modules\n","README.md":"hi\n"},sym_head=True)
   wt=Path(td)/"wt-merged";_wt_add(primary,"feat/done",wt,"main")
   (wt/"target"/"classes").mkdir(parents=True);(wt/"target"/"classes"/"A.class").write_bytes(b"cafe")
   (wt/".pytest_cache").mkdir();_w(wt/".pytest_cache"/"v","cache")
   ext_nm=Path(td)/"shared_node_modules";ext_nm.mkdir();(wt/"node_modules").symlink_to(ext_nm,target_is_directory=True)
   self.assertEqual("",G._worktree_remove_reason(wt,forced=True))
   untracked=wt/"notes.txt";_w(untracked,"wip\n")
   self.assertIn("dirty/untracked",G._worktree_remove_reason(wt,forced=True));untracked.unlink()
   _w(wt/"README.md","unmerged\n");git(wt,"add","README.md");git(wt,"commit","-qm","wip")
   self.assertIn("not merged",G._worktree_remove_reason(wt,forced=True))
 def test_814_non_shell_heredoc_bodies_stripped_for_relayed_delete_and_bootstrap(self):
  from rules.operation_boundary_pkg import policy
  gm=load("chaos_engine_guard_814",hooks_root(ROOT)/"guard.py")
  gh_heredoc="gh issue create --title 'bug' --body-file - <<'EOF'\nExample --delete-code ABCD12 and > installer/bootstrap.py prose.\nEOF\n"
  self.assertIsNone(policy.relayed_delete_block(gh_heredoc));self.assertFalse(gm._command_writes_generated_bootstrap(gh_heredoc))
  cat_prose="cat <<'EOF'\n--code ABCD12 delete and > installer/bootstrap.py\nEOF\n"
  self.assertIsNone(policy.relayed_delete_block(cat_prose));self.assertFalse(gm._command_writes_generated_bootstrap(cat_prose))
  self.assertTrue(gm._command_writes_generated_bootstrap("cat > installer/bootstrap.py <<'EOF'\nhi\nEOF\n"))
  DC,BT="\ncleanup --delete-code ABCD12\nEOF\n","\n> installer/bootstrap.py\nEOF\n"
  for c in (*(f"{h}{DC}" for h in ("bash <<'EOF'","bash<<'EOF'","env -u FOO sh <<'EOF'","timeout 10 bash <<'EOF'","tee /tmp/x.sh <<'EOF'","cat <<EOF>foo.sh","cat <<'EOF' | env sh")),f"(bash <<'EOF'{DC})",f"{{ bash <<'EOF'{DC}}}"):
   self.assertEqual("relayed-delete-code",policy.relayed_delete_block(c),c)
  for c in ("bash <<'EOF'\ncat > installer/bootstrap.py\nEOF\n","bash<<'EOF'\ncat > installer/bootstrap.py\nEOF\n",f"env -u X sh <<'EOF'{BT}",f"timeout 5 bash <<'EOF'{BT}","cat <<EOF > /tmp/ok.txt\n$(cp x installer/bootstrap.py > installer/bootstrap.py)\nEOF\n","cat <<EOF > /tmp/ok.txt\n$(python3 -c \"print(1)\" > installer/bootstrap.py)\nEOF\n"):
   self.assertTrue(gm._command_writes_generated_bootstrap(c),c)
 def test_934_squash_merged_branch_force_delete_allowed(self):
  """#934 W2: git branch -D allowed when commit patch-id is already squash-merged into main."""
  with _PO(G,"_remote_default_branch_ref",return_value="origin/main"),_PO(G,"_git",side_effect=lambda _r,*a:mock.MagicMock(returncode=(0 if a and a[0]=="rev-parse" else 1),stdout="",stderr="")),_PO(G,"_branch_squash_merged_ok",return_value=True):
   self.assertEqual("",G._branch_force_delete_reason(Path("."),"feature/done"))
 def test_bash_conditional_runner_flags_and_conform_only_allowed(self):
  """#7251: bash [[ ... && "$CONFORM_ONLY" ... ]] conditionals do not trigger computed head false positives."""
  with _PO(G,"DEFAULT_ALLOW",()),_TD() as td:
   repo=Path(td);git(repo,"init","-q","-b","main");_w(repo/"precious.txt","only\n")
   script=repo/"render_short.sh"
   _w(script,'#!/usr/bin/env bash\nAUDIO_REMUX=0\nCONFORM_ONLY=0\nSKIP_PREFLIGHT=0\nif [[ "$AUDIO_REMUX" -eq 0 && "$CONFORM_ONLY" -eq 0 && "$SKIP_PREFLIGHT" -eq 0 ]]; then\n  echo ok\nfi\n')
   self.assertEqual("",G.block_reason(f"bash {script} --conform-only",repo,repo))
   self.assertEqual("",G.block_reason('if [[ "$AUDIO_REMUX" -eq 0 && "$CONFORM_ONLY" -eq 0 ]]; then echo ok; fi',repo,repo))
   self.assertEqual("",G.block_reason('CONFORM_ONLY=echo; "$CONFORM_ONLY" hi',repo,repo))
   self.assertIn("precious.txt",G.block_reason('if [[ -f $(rm -f precious.txt) ]]; then echo ok; fi',repo,repo))
   self.assertNotEqual("",G.block_reason('if [[ (-f precious.txt)]]; then git branch -D main; fi',repo,repo))
 def test_972_override_catch22_temp_unlink_and_var_python(self):
  with _PO(G,"DEFAULT_ALLOW",()),_TD() as td:
   d=Path(td).resolve();h=d/"h";h.mkdir();(d/"loose").mkdir()
   for n,b in (("install.sh",'rm -rf "$TARGET"\n'),("safe.py","print(1)\n"),("del.py","import os; os.unlink('x')\n")):_w(d/n,b)
   with _PD(os.environ,{"HOME":str(h),"XDG_STATE_HOME":str(h/"s")}),_PO(G.Path,"cwd",return_value=d):
    e=io.StringIO()
    with contextlib.redirect_stderr(e):self.assertEqual(2,G.main(["--request-code","--command","bash install.sh"]))
    self.assertIn("takes explicit paths, not flags",e.getvalue());self.assertFalse(G._ack_store().exists())
    for cmd,req in (("bash install.sh",False),(f"rm -rf {d / 'loose'}",True)):
     e=io.StringIO()
     with contextlib.redirect_stderr(e):self.assertEqual(1,G.main(["--command",cmd]))
     self.assertNotIn("--request-code --command",e.getvalue());self.assertEqual("--request-code" in e.getvalue(),req)
    e=io.StringIO()
    with contextlib.redirect_stderr(e):self.assertEqual(2,G.main(["--request-code","-f"]))
    self.assertIn("takes explicit paths, not flags",e.getvalue())
    self.assertEqual("",G.block_reason('PY=python3; "$PY" safe.py',d,d))
    _w(d/"sysc.py","import os; os.system('echo hi')\n")
    _w(d/"imp_sys.py","from os import system\nsystem('echo hi')\n")
    for bad in (
    'PY=python3; "$PY" -c "import os; os.unlink(\'x\')"',
    'PY=python3; "$PY" del.py',
    'PY=python3; "$PY" sysc.py',
    'PY=python3; "$PY" imp_sys.py',
    'PY=python3; "$PY" /dev/stdin < del.py',
    'PY=python3; PY[0]=r; PY[0]+=m; "$PY" safe.py',
    'export PY=python3; bash -c \'A=r; B=m; PY="$A$B"; "$PY" precious.txt\'',
    'for PY in rm; do "$PY" safe.py; done',
    'PY=python3; printf -vPY rm; "$PY" safe.py',
    'PY=python3; source x.sh; "$PY" safe.py',
    'PY=rm; "$PY" foo',
    "gh issue create --title t --body-file - <<'EOF' | sh\nX=echo\nA=r; B=m; X=\"$A$B\"\n\"$X\" precious.txt\nEOF\n",
    ):
     self.assertNotEqual("",G.block_reason(bad,d,d),bad)
   self.assertFalse(G._command_has_delete_hint("gh issue create --title t --body-file - <<'EOF'\nrm unlink\nEOF\n"))
   self.assertTrue(G._command_has_delete_hint("gh issue comment 1 --body ok; bash <<'SH'\nX=rm; $X precious.txt\nSH\n"))
   self.assertTrue(G._command_has_delete_hint("gh issue create --title t --body-file - <<'EOF' | sh\nrm x\nEOF\n"))
   self.assertTrue(G._command_has_delete_hint(f"gh issue create --title t --body-file - <<EOF\n$(rm -rf {d / 'loose'})\nEOF\n"))
  P,E="import os,shutil,tempfile\nfrom pathlib import Path\n","\ntry: pass\nexcept Exception: "
  EI=E.replace("\n","\n ")
  for ok in ("_,t=tempfile.mkstemp()"+E+_K0,"with tempfile.NamedTemporaryFile(delete=False) as n:\n try: pass\n finally: Path(n.name).unlink(missing_ok=True)","def f(d):\n t=d.with_suffix('.tmp')"+EI+_K5,"_,t=tempfile.mkstemp()"+E+"\n try: os.unlink(t)\n except OSError: pass"):
   self.assertEqual([],G._python_entries(P+ok),ok)
  for bad in (
  "def f(d):"+EI+"d.unlink(missing_ok=True)",
  "def f(d):\n t=d.with_suffix('.tmp'); t.unlink(missing_ok=True)",
  "def f(d):\n t=d.with_suffix('.tmp'); t=d"+EI+_K5,
  "def f(d):\n t=d.with_suffix('.tmp')"+EI+"shutil.rmtree(t)",
  "n=tempfile.NamedTemporaryFile(delete=False)\nn.name='precious.txt'"+E+_K10,
  "n=tempfile.NamedTemporaryFile(delete=False)\ndef h(): setattr(n,'name','precious.txt')\nh()"+E+_K10,
  "n=tempfile.NamedTemporaryFile(delete=False)\n(lambda: setattr(n,'name','precious.txt'))()"+E+_K10,
  "_,t=tempfile.mkstemp()\ndef h():\n global t\n t='precious.txt'\nh()"+E+_K0,
  "def f():\n _,t=tempfile.mkstemp()\n def h():\n  nonlocal t\n  t='precious.txt'\n h()"+EI+_K0,
  "_,t=tempfile.mkstemp()\nmatch 'x':\n case t: pass"+E+_K0,
  "from tempfile import mkstemp\nmkstemp=lambda:(0,'precious.txt')\n_,t=mkstemp()"+E+_K0,
  "from tempfile import mkstemp\ndef f(mkstemp):\n _,t=mkstemp()"+EI+_K0,
  "tempfile.mkstemp=lambda:(0,'precious.txt')\n_,t=tempfile.mkstemp()"+E+_K0,
  "from os import unlink\nfrom shutil import rmtree as unlink\n_,t=tempfile.mkstemp()"+E+"\n try: unlink(t)\n except OSError: pass",
  "def f(d):\n t=d.with_name('a/b'+'.tmp')"+EI+_K5,
  "def f(d):\n t=d.with_name(f\"{'a/b'}.tmp\")"+EI+_K5,
  ):
   with self.assertRaises(G.Unsure,msg=bad):G._python_entries(P+bad)
 def test_1006_flag_gated_fresh_branch_bash_and_direct_parity(self):
  """#1006: unreached --fresh mv branch is skipped when flag absent; reachable/bypass cases still fail closed."""
  with _PO(G,"DEFAULT_ALLOW",()),_TD() as td:
   repo=Path(td).resolve();git(repo,"init","-q","-b","main");_w(repo/"precious.txt","only\n")
   narration=repo/"run_narration.sh"
   _w(
   narration,
   '#!/usr/bin/env bash\n'
   'LEX="lex.tsv"; MP3=0; DRY=0; FRESH=0\n'
   'while [ $# -gt 0 ]; do case "$1" in\n'
   '  --script) shift 2;; --mp3) MP3=1; shift;; --fresh) FRESH=1; shift;; --dry-run) DRY=1; shift;; *) shift;; esac; done\n'
   'HAS_OLD=1; W="/tmp/w"\n'
   'if [ "$HAS_OLD" = 1 ] && [ "$FRESH" = 1 ]; then\n'
   '  STALE="$W/stale-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$STALE"\n'
   '  [ -d "$W/takes" ] && mv "$W/takes" "$STALE/"\n'
   'fi\n'
   'if [ "$DRY" = 1 ]; then\n'
   '  python3 - <<\'PY\'\nprint("ok")\nPY\n'
   'fi\n',
   )
   os.chmod(narration,0o755)
   self.assertEqual("",G.block_reason(f"bash {narration} --script s.md --mp3",repo,repo))
   self.assertEqual("",G.block_reason(f"{narration} --script s.md --mp3",repo,repo))
   for cmd in (
   f"bash {narration} --script s.md --fresh",
   f"{narration} --script s.md --fresh",
   f"bash {narration} --script s.md --fresh=1",
   ):
    self.assertIn("computed mv destination",G.block_reason(cmd,repo,repo),cmd)
   adv_cases=[
   ("reassigned.sh",'FRESH=0\ncase "$1" in --fresh) FRESH=1;; esac\nFRESH=1\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("wildcard_case.sh",'FRESH=0\ncase "$1" in --f*) FRESH=1;; esac\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("short_bundle.sh",'FRESH=0\ncase "$1" in -f|--fresh) FRESH=1;; esac\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"-xf"),
   ("or_cond.sh",'FRESH=0\ncase "$1" in --fresh) FRESH=1;; esac\nif [ "$FRESH" = 1 ] || [ "$X" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("neg_cond.sh",'FRESH=0\ncase "$1" in --fresh) FRESH=1;; esac\nif [ ! "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("else_branch.sh",'FRESH=0\ncase "$1" in --fresh) FRESH=1;; esac\nif [ "$FRESH" = 1 ]; then echo ok; else rm -rf precious.txt; fi\n',"--mp3"),
   ("outside_if.sh",'FRESH=0\ncase "$1" in --fresh) FRESH=1;; esac\nif [ "$FRESH" = 1 ]; then echo ok; fi\nrm -rf precious.txt\n',"--mp3"),
   ("env_default.sh",'FRESH="${FRESH:-0}"\ncase "$1" in --fresh) FRESH=1;; esac\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("eval_poison.sh",'FRESH=0\ncase "$1" in --fresh) FRESH=1;; esac\neval "FRESH=1"\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("func_case.sh",'FRESH=0\nf() { case "$1" in --fresh) FRESH=1;; esac; }\nf --fresh\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("fallthrough.sh",'FRESH=0\ncase "$1" in --other) echo 1;;& --fresh) FRESH=1;; esac\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("cond_sub.sh",'FRESH=0\ncase "$1" in --fresh) FRESH=1;; esac\nif [ "$(rm -rf precious.txt)" = 1 ] && [ "$FRESH" = 1 ]; then echo ok; fi\n',"--mp3"),
   ("arith_assign.sh",'FRESH=0\n(( FRESH = 1 ))\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("set_pos.sh",'FRESH=0\nset -- --fresh\ncase "$1" in --fresh) FRESH=1;; esac\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("dot_source.sh",'FRESH=0\ntrue; . ./evil.sh\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("declare_gn.sh",'FRESH=0\ndeclare -g -n r=FRESH; r=1\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("quoted_eval.sh",'FRESH=0\ne"v"al "FRESH=1"\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("cmd_printf_v.sh",'FRESH=0\ncommand pr""intf -v FRESH 1\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("param_assign.sh",'FRESH=""\n: "${FRESH:=1}"\nif [ -n "$FRESH" ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("arith_sub.sh",'FRESH=0\nX="$((FRESH=1))"\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("let_mut.sh",'FRESH=0\nlet "FRESH=1"\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("getopts_mut.sh",'FRESH=""\ngetopts "m" FRESH\nif [ -n "$FRESH" ]; then rm -rf precious.txt; fi\n',"-m"),
   ("coproc_mut.sh",'FRESH=""\ncoproc FRESH { echo 1; }\nif [ -n "$FRESH" ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("array_mut.sh",'FRESH=0\nFRESH[0]=1\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("env_read.sh",'FRESH=0\nIFS=: read -r a b FRESH <<< "1:2:1"\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("if_eval.sh",'FRESH=0\nif eval "FRESH=1"; then :; fi\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("if_printf_v.sh",'FRESH=0\nif printf -v FRESH 1; then :; fi\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("while_read.sh",'FRESH=0\necho 1 | while read -r FRESH; do if [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi; done\n',"--mp3"),
   ("if_set_pos.sh",'FRESH=0\nif set -- --fresh; then case "$1" in --fresh) FRESH=1;; esac; fi\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("if_declare_n.sh",'FRESH=0\nif declare -n r=FRESH; then r=1; fi\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("if_source.sh",'FRESH=0\nif source /tmp/evil.sh; then :; fi\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("if_for.sh",'FRESH=0\nif for FRESH in 1; do :; done; then :; fi\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("bang_eval.sh",'FRESH=0\n! eval "FRESH=1"\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("time_printf.sh",'FRESH=0\ntime printf -v FRESH 1\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ("subshell_func.sh",'FRESH=0\nf() ( case "$1" in --fresh) FRESH=1;; esac; if [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi )\nf --fresh\n',"--mp3"),
   ("compound_func.sh",'FRESH=0\nf() case "$1" in --fresh) FRESH=1;; esac\nf --fresh\nif [ "$FRESH" = 1 ]; then rm -rf precious.txt; fi\n',"--mp3"),
   ]
   for fname,body,args in adv_cases:
    p=repo/fname
    _w(p,"#!/usr/bin/env bash\n"+body)
    self.assertNotEqual("",G.block_reason(f"bash {p} {args}",repo,repo),fname)
 def test_stale_git_index_lock_allow_and_refusals(self):
  with _PO(G,"DEFAULT_ALLOW",()),_TD() as td:
   base=Path(td).resolve()
   repo=base/"repo"
   repo.mkdir()
   git(repo,"init","-q","-b","main")
   _w(repo/"keep.txt","x")
   git(repo,"add",".")
   git(repo,"commit","-qm","init")
   wt=base/"wt"
   _wt_add(repo,"feat",wt,start="main")
   wt_gitdir=repo/".git"/"worktrees"/wt.name
   old=time.time()-60.0
   for allowed in (repo/".git"/"index.lock",wt_gitdir/"index.lock"):
    allowed.write_bytes(b"")
    os.utime(allowed,(old,old))
    self.assertEqual("",G.path_reason(allowed,repo),str(allowed))
   nonempty=repo/".git"/"index.lock"
   nonempty.write_bytes(b"busy")
   os.utime(nonempty,(old,old))
   self.assertNotEqual("",G.path_reason(nonempty,repo),"non-empty lock")
   fresh=repo/".git"/"index.lock"
   fresh.write_bytes(b"")
   self.assertNotEqual("",G.path_reason(fresh,repo),"fresh lock")
   target=base/"target.lock"
   target.write_bytes(b"")
   os.utime(target,(old,old))
   nonempty.unlink()
   sym=repo/".git"/"index.lock"
   sym.symlink_to(target)
   self.assertNotEqual("",G.path_reason(sym,repo),"symlink lock")
   sym.unlink()
   git_index=repo/".git"/"index"
   self.assertNotEqual("",G.path_reason(git_index,repo),".git/index")
   locked=repo/".git"/"locked"
   locked.write_bytes(b"")
   os.utime(locked,(old,old))
   self.assertNotEqual("",G.path_reason(locked,repo),".git/locked")
   fake_git=base/"outside"/".git"
   fake_git.mkdir(parents=True)
   fake_lock=fake_git/"index.lock"
   fake_lock.write_bytes(b"")
   os.utime(fake_lock,(old,old))
   self.assertNotEqual("",G.path_reason(fake_lock,repo),"outside-git fake .git/index.lock")
 def test_strict_noexec_and_wrapper_option_values_1347(self)->None:
  with _TD() as td:
   base=Path(td)
   inst=base/"install"
   _w(inst,'#!/bin/sh\nrm -rf "$ce_stage"\n')
   danger=base/"danger.sh"
   _w(danger,'rm -rf "$x"\n')
   rel_script=base/"rel_danger.sh"
   _w(rel_script,"rm -rf passwd\n")
   safe=base/"safe.sh"
   _w(safe,"echo ok\n")
   _w(base/"posix","echo ok\n")
   sub=base/"sub"
   sub.mkdir()
   _w(sub/"upgrade.sh","rm -rf /etc/passwd\n")
   py_del=base/"upgrade.sh"
   _w(py_del,'#!/bin/sh\npython3 - <<\'PY\'\nimport os\nos.unlink(tmp_name, dir_fd=dfd)\nPY\n')
   _w(base/"+n","rm -rf /etc/passwd\n")
   for ok_cmd in (
    "sh -n install",
    "sh -n ./install",
    "sh -n -- install",
    "bash -n install",
    "dash -n install",
    "sh -n -e install",
    "sh -ne install",
    "sh -n -- -dash.sh",
    "bash script.sh -name foo",
    "bash nonexistent.sh -json",
    'cd "$x" && bash ./install -name foo',
    'cd "$x" && sh script.sh -json',
    "bash -s -- -name foo",
    "env -S 'bash -n install'",
    "env -S 'echo hi; rm -rf /etc/passwd'",
    "env -uFOOu echo ok",
    "sudo -l echo ok",
    "nice --10 echo ok",
    "env --ignore-signal=HUP echo ok",
   ):
    self.assertEqual("",G.check(ok_cmd,cwd=base)[0],ok_cmd)
   for bad_cmd in (
    'sh -nc "rm -rf /etc/passwd"',
    'bash -n -c "rm -rf /etc/passwd"',
    "sh -n install && rm -rf /etc/passwd",
    "bash --noexec install",
    "bash --login -n install",
    "bash --rcfile danger.sh -n install",
    "bash --init-file danger.sh -n install",
    "bash --rcfile safe.sh -n {+n,danger.sh}",
    "bash --rcfile nonexistent.sh -n {+n,danger.sh}",
    "bash --init-file safe.sh -n {+n,danger.sh}",
    "bash --init-file nonexistent.sh -n {+n,danger.sh}",
    "bash -O extglob -n {+n,danger.sh}",
    "bash +O extglob -n {+n,danger.sh}",
    "bash -eo posix -n {+n,danger.sh}",
    "bash -eO extglob -n {+n,danger.sh}",
    'bash -O extglob -c "rm -rf /etc/passwd"',
    'bash +O extglob -c "rm -rf /etc/passwd"',
    'bash --rcfile safe.sh -c "rm -rf /etc/passwd"',
    'bash --init-file safe.sh -c "rm -rf /etc/passwd"',
    "bash --rcfile safe.sh -i -c 'echo ok'",
    "bash --init-file=safe.sh -i -c 'echo ok'",
    'bash -eonoexec -c "rm -rf /etc/passwd"',
    "env --ignore-signal rm /etc/passwd",
    "env --block-signal rm /etc/passwd",
    "env --default-signal rm /etc/passwd",
    "env --ignore-sig rm /etc/passwd",
    "env --ignore-signal=HUP rm /etc/passwd",
    "env -S 'sub/upgrade.sh arg'",
    'env -C "$x" /etc/passwd.sh',
    f'env -C "$x" {sub}/upgrade.sh',
    f'sudo -D "$x" {sub}/upgrade.sh',
    "timeout '5\n' rm -rf /etc/passwd",
    "timeout '٥' rm -rf /etc/passwd",
    "env -S 'bash -O extglob -n {+n,danger.sh}'",
    "env -S 'bash --rcfile nonexistent.sh -n {+n,danger.sh}'",
    "bash -n {+n,danger.sh}",
    "bash -n {+n,-c} 'rm -rf /etc/passwd'",
    "env bash -n {+n,danger.sh}",
    "FOO=1 bash -n {+n,danger.sh}",
    "env -u FOO bash -n {+n,danger.sh}",
    "env -uFOOu bash -n {+n,danger.sh}",
    "sudo -u root bash -n {+n,danger.sh}",
    "sudo -uroot bash -n {+n,danger.sh}",
    "timeout -s KILL 5 bash -n {+n,danger.sh}",
    "timeout -k 1 5 bash -n {+n,danger.sh}",
    "nice -n 5 bash -n {+n,danger.sh}",
    "env -S 'bash -n {+n,danger.sh}'",
    "env -S 'bash +n danger.sh'",
    "env -S '-u FOO rm -rf /etc/passwd'",
    "env -S 'rm\\_-rf\\_/etc/passwd'",
    'env -S "-u \\"\'\\"\\_rm\\_-rf\\_/etc/passwd"',
    "env -S '${MYCMD} FROM_VAR'",
    "env -S 'echo ok # rm'",
    "env -S 'env -S env -S env -S env -S env -S id'",
    "env --un FOO rm -rf /etc/passwd",
    "env --ch /etc rm -rf passwd",
    "env --ch=/etc rm -rf passwd",
    "env --sp 'rm -rf /etc/passwd'",
    "env --sp='rm -rf /etc/passwd'",
    "env --totally-unknown echo ok",
    "env --ch /etc sh -c 'rm -rf passwd'",
    "env -C /etc sh -c 'rm -rf passwd'",
    "sudo -D /etc bash -c 'rm -rf passwd'",
    "env --chdir=/etc sh -c 'rm -rf passwd'",
    "sudo --chdir=/etc sh -c 'rm -rf passwd'",
    'env -C "$x" sh -c \'rm -rf passwd\'',
    'env -C /etc sh <<< "rm -rf passwd"',
    'env -C "$x" sh <<< "rm -rf passwd"',
    "env -C /etc sh -c 'git clean -fd'",
    f"env -C /etc sh {rel_script}",
    f"env -C {sub} ./upgrade.sh",
    'env -C "$x" ./upgrade.sh',
    'env -C "$x" sh safe.sh',
    "env -u FOO rm -rf /etc/passwd",
    "env -uBARa rm -rf /etc/passwd",
    "env -uFOOC rm -rf /etc/passwd",
    "env -uFOOu rm -rf /etc/passwd",
    "env -uSSH_AUTH_SOCK rm -rf /etc/passwd",
    "env -uSfoo rm -rf /etc/passwd",
    "env -CSfoo rm -rf /etc/passwd",
    "env -aSfoo rm -rf /etc/passwd",
    "sudo -u root rm -rf /etc/passwd",
    "sudo -uroot rm -rf /etc/passwd",
    "sudo -uubuntu rm -rf /etc/passwd",
    "sudo -groot rm -rf /etc/passwd",
    "sudo -pPrompt rm -rf /etc/passwd",
    "sudo -D/tmp rm -rf /etc/passwd",
    "sudo -Uroot rm -rf /etc/passwd",
    "sudo -hhost rm -rf /etc/passwd",
    "sudo --chd /etc rm -rf passwd",
    "sudo --chd=/etc rm -rf passwd",
    "sudo --chr /etc rm -rf /etc/passwd",
    "sudo --pres echo ok",
    "sudo -D /etc git clean -fd",
    "sudo -uroot python3 -c \"import shutil; shutil.rmtree('/etc/passwd')\"",
    "exec -aa rm -rf /etc/passwd",
    "nice -n 10 rm -rf /etc/passwd",
    "nice --ad 10 rm -rf /etc/passwd",
    "timeout -s KILL 5 rm -rf /etc/passwd",
    "timeout -k 5 30 rm -rf /etc/passwd",
    "timeout --si KILL 5 rm -rf /etc/passwd",
    "timeout --ki 5 30 rm -rf /etc/passwd",
    "timeout .5 rm -rf /etc/passwd",
    "timeout 1e2 rm -rf /etc/passwd",
    "timeout +5 rm -rf /etc/passwd",
    "timeout 0x5 rm -rf /etc/passwd",
    "timeout 0x.8p2 rm -rf /etc/passwd",
    "timeout inf rm -rf /etc/passwd",
    "timeout infinity rm -rf /etc/passwd",
    "timeout +inf rm -rf /etc/passwd",
    "timeout +infinity rm -rf /etc/passwd",
    "timeout ' 5' rm -rf /etc/passwd",
    "env -C /etc rm -rf passwd",
    "env --chdir=/etc rm -rf passwd",
    'env -C "$x" rm -rf passwd',
    "sudo -D /etc rm -rf passwd",
    "sudo --chdir=/etc rm -rf passwd",
    'sudo -D "$x" rm -rf passwd',
    "env -C /etc git clean -fd",
    "env - rm -rf /etc/passwd",
    "env - FOO=1 rm -rf /etc/passwd",
    "env -S '- rm -rf /etc/passwd'",
    "env -C /etc - rm -rf passwd",
    "bash --rcfile safe.sh -i safe.sh",
    "bash --init-file safe.sh -i safe.sh",
    "env -iS 'rm -rf /etc/passwd'",
    "sh -n ?n danger.sh",
    "sh -n [+]n danger.sh",
    "sh -n * danger.sh",
    "sh -n ?n ?c 'rm -rf /etc/passwd'",
    "zsh -n =(+n) danger.sh",
    "zsh -n =(danger) safe.sh",
    "ZDOTDIR=/tmp/evil zsh -n safe.sh",
    "sh -n ~root/danger.sh",
    "sh -n +n install",
    "sh +n -n install",
    "sh -n -o errexit install",
    "sh -o noexec install",
    "bash -o -n danger.sh",
    'echo "rm -rf /etc/passwd" | sh -n -',
    'sh -n "$(rm -rf /etc/passwd)"',
    "sh -n <(rm -rf /etc/passwd)",
    "sh -e install -n",
    'echo "rm -rf /etc/passwd" | sh -n install',
    "bash -s -name foo",
    "./upgrade.sh",
   ):
    self.assertNotEqual("",G.check(bad_cmd,cwd=base)[0],bad_cmd)
   for bad_cmd in ("sudo -uroot git clean -fd","env -uFOOu git clean -fd","env - git clean -fd"):
    self.assertNotEqual("",G.check(bad_cmd,cwd=Path("/etc"))[0],bad_cmd)
   self.assertFalse(G._only_delete_segments("bash --rcfile rc.sh -i -c 'rm -f safe.tmp'",base))
   # P2-3: failed wrapper flag propagated without "$(env)" magic sentinel
   tok=G._COMMAND.set('env -S "${X}"')
   try:
    with self.assertRaises(G.Unsure):
     G._segment_targets(["env","-S","${X}"],base)
   finally:
    G._COMMAND.reset(tok)
   self.assertEqual((False,False),G._ldconfig_events_safe('env -S "${X}eval foo"'))
   self.assertEqual("",G._head(["env","-S","${X}"])[0])
   # P0-1: clean tracked script + git branch -D under env -C / sudo -D
   repo=base/"repo"
   repo.mkdir()
   (repo/"build").mkdir()
   tracked=repo/"script.sh"
   _w(tracked,"#!/bin/sh\nenv -C /etc rm -rf passwd\n")
   tracked_build=repo/"script_build.sh"
   _w(tracked_build,"#!/bin/sh\nenv -C /etc rm -rf build\n")
   other_build=base/"other_build"
   (other_build/"build").mkdir(parents=True)
   tracked_real_build=repo/"script_real_build.sh"
   _w(tracked_real_build,f"#!/bin/sh\nenv -C {other_build} rm -rf build\n")
   subprocess.run(["git","init","-q","-b","main"],cwd=repo,check=True)
   subprocess.run(["git","config","user.email","t@example.com"],cwd=repo,check=True)
   subprocess.run(["git","config","user.name","t"],cwd=repo,check=True)
   subprocess.run(["git","add","."],cwd=repo,check=True)
   subprocess.run(["git","commit","-q","-m","init"],cwd=repo,check=True)
   self.assertNotEqual("",G.check("sh script.sh",cwd=repo)[0],"tracked env -C /etc rm -rf passwd")
   self.assertEqual([(Path("/etc/build"),False)],G._command_targets("sh script_build.sh",repo)[0])
   self.assertEqual([(other_build/"build",False)],G._command_targets("sh script_real_build.sh",repo)[0])
   self.assertEqual([(base/"sub"/"foo",False)],G._command_targets("env -C sub rm -rf foo",base)[0])
   safe_repo=base/"safe_repo"
   safe_repo.mkdir()
   subprocess.run(["git","init","-q","-b","main"],cwd=safe_repo,check=True)
   subprocess.run(["git","config","user.email","t@example.com"],cwd=safe_repo,check=True)
   subprocess.run(["git","config","user.name","t"],cwd=safe_repo,check=True)
   _w(safe_repo/"a","1\n")
   subprocess.run(["git","add","."],cwd=safe_repo,check=True)
   subprocess.run(["git","commit","-q","-m","init"],cwd=safe_repo,check=True)
   subprocess.run(["git","branch","feat"],cwd=safe_repo,check=True)
   subprocess.run(["git","checkout","-q","-b","feat"],cwd=repo,check=True)
   _w(repo/"unmerged","2\n")
   subprocess.run(["git","add","."],cwd=repo,check=True)
   subprocess.run(["git","commit","-q","-m","unmerged"],cwd=repo,check=True)
   subprocess.run(["git","checkout","-q","main"],cwd=repo,check=True)
   self.assertNotEqual("",G.check(f"env -C {repo} git branch -D feat",cwd=safe_repo)[0])
   self.assertNotEqual("",G.check(f"sudo -D {repo} git branch -D feat",cwd=safe_repo)[0])
   self.assertNotEqual("",G.check('env -C "$x" git branch -D feat',cwd=safe_repo)[0])
   # Adv R1 P0-2: clean_tracked mktemp inside wrapper option + P1-5 gh pr merge overrides
   mk_bad=repo/"mk_bad.sh"
   _w(mk_bad,'#!/bin/sh\nt=$(mktemp -d)\nenv -C "$t" rm /etc/passwd\n')
   mk_sudo=repo/"mk_sudo.sh"
   _w(mk_sudo,'#!/bin/sh\nt=$(mktemp -d)\nsudo -D "$t" rm -rf /etc/passwd\n')
   mk_ok=repo/"mk_ok.sh"
   _w(mk_ok,'#!/bin/sh\nt=$(mktemp -d)\nenv -C sub rm -rf "$t"\n')
   subprocess.run(["git","add","."],cwd=repo,check=True)
   subprocess.run(["git","commit","-q","-m","mktemp"],cwd=repo,check=True)
   self.assertNotEqual("",G.check("sh mk_bad.sh",cwd=repo)[0],"clean_tracked env -C $t rm")
   self.assertNotEqual("",G.check("sh mk_sudo.sh",cwd=repo)[0],"clean_tracked sudo -D $t rm -rf")
   self.assertEqual("",G.check("sh mk_ok.sh",cwd=repo)[0],"clean_tracked env -C sub rm -rf $t")
   for merge_cmd in (
    ["sudo","-D","/other","gh","pr","merge","1"],
    ["sudo","--chroot","/other","gh","pr","merge","1"],
    ["sudo","--chroot=/other","gh","pr","merge","1"],
    ["sudo","--chr=/other","gh","pr","merge","1"],
    ["env","-iC","/other","gh","pr","merge","1"],
    ["env","-S","-C /other gh pr merge 1"],
    ["env","-S","GH_REPO=other/repo gh pr merge 1"],
    ["env","-S","GH_REPO=o/$r gh pr merge 1"],
    ["env","-S","GH_REPO=o/$r 'gh' pr merge 1"],
    ["env","-S",'GH_REPO=o/$r "gh" pr merge 1'],
    ["env","-S","GH_REPO=o/$r gh pr 'merge' 1"],
    ["env","-S","GH_REPO=o/$r (gh pr merge 1)"],
    ["env","-S","GH_REPO=o/$r `gh` {pr} merge 1"],
    ["env","-S","GH_REPO=o/$r ${gh} pr merge 1"],
   ):
    self.assertEqual((False,True),G._is_gh_pr_merge_no_auto(merge_cmd),str(merge_cmd))
   self.assertFalse(G._is_abs_temp_root("/tmp/foo\x00bar"))
   if os.name!="nt" and hasattr(os,"symlink"):
    import tempfile
    with tempfile.TemporaryDirectory(dir="/tmp") as td:
     lnk=Path(td)/"esc"
     lnk.symlink_to("/etc")
     self.assertFalse(G._is_abs_temp_root(str(lnk)))
     self.assertFalse(G._is_abs_temp_root(str(lnk/"sub")))
   for rejected_args in (
    ["-n","-"],["--noexec","install"],["--login","-n","install"],["-n","+n","install"],
    ["-n","-o","errexit","install"],["-nc","echo"],["-n","$(rm)"],["-n","{+n,danger.sh}"],
    ["-n","?n","danger.sh"],["-n","=(+n)","danger.sh"],["-n","~root/a.sh"],
    ["-n","install\x7f"],["-n","a\nb"],["-n","   "],
   ):
    self.assertFalse(G._is_strict_noexec_shell_check(rejected_args),str(rejected_args))
   self.assertFalse(G._is_strict_noexec_shell_check(["-n","{+n,danger.sh}"],["00","0"*14]))
   self.assertFalse(G._is_strict_noexec_shell_check(["-n","install"],["00"]))
 def test_1372_standalone_state(self)->None:
  import tempfile
  with tempfile.TemporaryDirectory() as td:
   rem,repo=Path(td)/"r.git",Path(td)/"p"
   run=lambda *a:subprocess.run(["git",*a],check=True,capture_output=True)
   g=lambda *a:run("-C",str(repo),*a)
   run("init","--bare",str(rem)); run("clone",str(rem),str(repo))
   g("config","user.email","t@e"); g("config","user.name","t")
   (repo/".gitignore").write_text(".chaos-engine-state/\n")
   g("add",".gitignore"); g("commit","-m","i"); g("branch","-M","main"); g("push","-u","origin","main")
   sd=repo/".chaos-engine-state"; sd.mkdir(); (sd/"x").write_text("{}")
   self.assertEqual("",G._git_reason(repo,repo))
   (repo/"o").write_text("x"); self.assertTrue(G._git_reason(repo,repo)); (repo/"o").unlink()
   g("add","-f",".chaos-engine-state/x"); self.assertTrue(G._git_reason(repo,repo)); g("rm","--cached",".chaos-engine-state/x")
   if os.name!="nt" and hasattr(os,"symlink"):
    (sd/"l").symlink_to(repo); self.assertTrue(G._git_reason(repo,repo)); (sd/"l").unlink()
   (repo/"u").write_text("1"); g("add","u"); g("commit","-m","c2"); self.assertIn("ahead",G._git_reason(repo,repo))
 def test_1384_stale_index_lock_guards(self)->None:
  import tempfile
  with tempfile.TemporaryDirectory() as td:
   repo=Path(td)/"r"; repo.mkdir(); subprocess.run([GIT,"init","-q",str(repo)],check=True)
   lock=repo/".git"/"index.lock"; lock.write_bytes(b""); old=time.time()-40; os.utime(lock,(old,old))
   with _PO(G,"_live_git_for_dir",return_value=False): self.assertTrue(G._is_stale_git_index_lock(lock,os.lstat(lock).st_mode))
   with _PO(G,"_live_git_for_dir",return_value=True): self.assertFalse(G._is_stale_git_index_lock(lock,os.lstat(lock).st_mode))
   self.assertFalse(G._is_stale_git_index_lock(repo/".git"/".."/".."/"r"/".git"/"index.lock",os.lstat(lock).st_mode))
   fresh=time.time()-10; os.utime(lock,(fresh,fresh)); self.assertFalse(G._is_stale_git_index_lock(lock,os.lstat(lock).st_mode))
   os.utime(lock,(old,old))
   if os.name!="nt" and hasattr(os,"symlink"):
    lnk=Path(td)/"rl"; lnk.symlink_to(repo)
    self.assertFalse(G._is_stale_git_index_lock(lnk/".git"/"index.lock",os.lstat(lock).st_mode))
    d2=Path(td)/"r2"; d2.mkdir(); (d2/".git").symlink_to(repo/".git")
    self.assertFalse(G._is_stale_git_index_lock(d2/".git"/"index.lock",os.lstat(lock).st_mode))
   lock.unlink(); wt=Path(td)/"wt"; git(repo,"commit","-qm","init","--allow-empty"); _wt_add(repo,"wt-b",wt,"HEAD")
   wt_g=repo/".git"/"worktrees"/"wt"
   real_is_dir=Path.is_dir
   with _PO(Path,"is_dir",lambda self:False if str(self)=="/proc" else real_is_dir(self)),_PO(G.os,"name","posix"),_PO(G.shutil,"which",return_value=None):
    self.assertTrue(G._live_git_for_dir(wt_g,repo))
   with _PO(Path,"is_dir",lambda self:False if str(self)=="/proc" else real_is_dir(self)),_PO(G.os,"name","posix"),_PO(G.shutil,"which",lambda c:f"/usr/bin/{c}" if c=="ps" else None),_PO(G.subprocess,"run",return_value=subprocess.CompletedProcess(["ps"],0,stdout="999 git status\n",stderr="")):
    self.assertTrue(G._live_git_for_dir(wt_g,repo))
   with _PO(Path,"is_dir",lambda self:False if str(self)=="/proc" else real_is_dir(self)),_PO(G.os,"name","posix"),_PO(G.shutil,"which",lambda c:f"/usr/bin/{c}" if c in {"ps","lsof"} else None),_PO(G.subprocess,"run",side_effect=lambda cmd,**_k:subprocess.CompletedProcess(cmd,0,stdout="999 git status\n" if cmd[0]=="ps" else f"p999\nn{wt}\n",stderr="")):
    self.assertTrue(G._live_git_for_dir(wt_g,repo))
 def test_1387_proc_cwd_permission_error_and_ps_git_spaces(self)->None:
  import tempfile
  from runtime import stores
  with tempfile.TemporaryDirectory() as td:
   base=Path(td); fake_proc=base/"proc"; pid_dir=fake_proc/"987654"; pid_dir.mkdir(parents=True)
   (pid_dir/"cmdline").write_bytes(b"/usr/bin/git\x00status\x00")
   repo=base/"r"; repo.mkdir(); lock=repo/".git"/"index.lock"; lock.parent.mkdir(); lock.write_bytes(b"")
   real_path_cls=Path
   def _fake_path(p):
    return fake_proc if str(p)=="/proc" else real_path_cls(p)
   with _PO(G,"Path",side_effect=_fake_path),_PO(G.os,"readlink",side_effect=PermissionError("denied")):
    self.assertTrue(G._live_git_for_dir(lock.parent,repo))
   with _PO(stores,"Path",side_effect=_fake_path),_PO(stores.os,"readlink",side_effect=PermissionError("denied")):
    self.assertTrue(stores._live_git_holds_snapshot(repo,lock))
   for mod in (G, stores):
    self.assertTrue(mod._is_ps_git_args("/Applications/Xcode 15.app/Contents/Developer/usr/bin/git status"))
    self.assertTrue(mod._is_ps_git_args('"/Users/John Doe/bin/git" status'))
    self.assertTrue(mod._is_ps_git_args(r"C:\Program Files\Git\cmd\git.exe commit"))
    self.assertFalse(mod._is_ps_git_args("/usr/bin/vim /tmp/foo/git"))
    self.assertFalse(mod._is_ps_git_args("/usr/bin/vim src/git"))
    self.assertFalse(mod._is_ps_git_args("/bin/rm old/git"))
    self.assertFalse(mod._is_ps_git_args("python3 /tmp/foo/git status"))
   opt_git = base / "my -tools" / "git"; opt_git.parent.mkdir(); opt_git.write_text("#!/bin/sh\n")
   for mod in (G, stores):
    self.assertTrue(mod._is_ps_git_args(f"{opt_git} status"))
   real_is_dir=Path.is_dir
   ps_sp="999 /Applications/Xcode 15.app/Contents/Developer/usr/bin/git status\n"
   for mod, fn in ((G, lambda: G._live_git_for_dir(lock.parent, repo)), (stores, lambda: stores._live_git_holds_snapshot(repo, lock))):
    with _PO(Path,"is_dir",lambda self:False if str(self)=="/proc" else real_is_dir(self)),_PO(mod.os,"name","posix"),_PO(mod.shutil,"which",lambda c:f"/usr/bin/{c}" if c in {"ps","lsof"} else None),_PO(mod.subprocess,"run",side_effect=lambda cmd,**_k:subprocess.CompletedProcess(cmd,0,stdout=ps_sp if cmd[0]=="ps" else f"p999\nn{repo}\n",stderr="")):
     self.assertTrue(fn())
 def test_1520_sealed_build_worktree_cleanup_and_telemetry_surface(self)->None:
  """#1520: merged detached worktrees with repo-declared ephemeral sealed-build inputs clean cleanly; dirty/primary/unmerged fail closed."""
  for expected in (
   ".chaos-engine-state/delegation-receipt.json",
   ".chaos-engine-state/delegation-outcomes.jsonl",
   ".chaos-engine-state/review-rounds.json",
   ".chaos-engine-state/review-rounds.jsonl",
   ".chaos-engine-state/writer-attributions.jsonl",
   ".chaos-engine-state/diff-snapshot.json",
   ".chaos-engine-state/open-pull-request.json",
   ".chaos-engine-state/direct-edits.jsonl",
   ".chaos-engine-state/retrieve-justification.json",
   ".chaos-engine-state/retrieve-usage.json",
  ):
   self.assertIn(expected, G._CE_TRACKED_TELEMETRY)
  with _TD() as td:
   base = Path(td).resolve()
   primary = _origin_repo(
    base,
    "primary",
    {
     ".chaos-engine/ephemeral-build-paths.txt": "# Sealed build inputs\nandroid-app/src/main/assets/\ntools/rog-baker/RELEASE_META.json\n",
     "README.md": "ok\n",
     "src/Main.java": "class Main {}\n",
    },
    sym_head=True,
   )
   wt = base / "rel-detached"
   git(primary, "worktree", "add", "--detach", str(wt), "origin/main")
   (wt / "android-app" / "src" / "main" / "assets").mkdir(parents=True)
   _w(wt / "android-app" / "src" / "main" / "assets" / "sealed.bin", "payload")
   (wt / "tools" / "rog-baker").mkdir(parents=True)
   _w(wt / "tools" / "rog-baker" / "RELEASE_META.json", '{"v":"1"}\n')
   self.assertEqual("", G._worktree_remove_reason(wt, forced=True))
   self.assertEqual("", G._worktree_remove_reason(wt, forced=False))
   # Primary checkout stays strictly fail-closed even with matching ephemeral files
   (primary / "tools" / "rog-baker").mkdir(parents=True)
   _w(primary / "tools" / "rog-baker" / "RELEASE_META.json", '{"v":"1"}\n')
   self.assertIn("primary checkout", G._worktree_remove_reason(primary, forced=True))
   # Dirty tracked source file inside merged detached worktree stays fail-closed
   _w(wt / "src" / "Main.java", "class Main { int x; }\n")
   self.assertIn("dirty/untracked", G._worktree_remove_reason(wt, forced=True))
   git(wt, "checkout", "--", "src/Main.java")
   # Untracked file outside declared sealed-build paths stays fail-closed
   _w(wt / "notes.txt", "unsaved\n")
   self.assertIn("dirty/untracked", G._worktree_remove_reason(wt, forced=True))
   (wt / "notes.txt").unlink()
   # Tampering with .chaos-engine/ephemeral-build-paths.txt locally in worktree cannot smuggle dirty files
   _w(wt / ".chaos-engine" / "ephemeral-build-paths.txt", "notes.txt\n")
   _w(wt / "notes.txt", "smuggled\n")
   self.assertIn("dirty/untracked", G._worktree_remove_reason(wt, forced=True))
   git(wt, "checkout", "--", ".chaos-engine/ephemeral-build-paths.txt")
   (wt / "notes.txt").unlink()
   # Unmerged commit inside detached worktree stays fail-closed (even with declared sealed-build files)
   _w(wt / "README.md", "unmerged\n")
   git(wt, "add", "README.md")
   git(wt, "commit", "-qm", "unmerged")
   self.assertIn("dirty/untracked", G._worktree_remove_reason(wt, forced=True))
   (wt / "android-app" / "src" / "main" / "assets" / "sealed.bin").unlink()
   (wt / "tools" / "rog-baker" / "RELEASE_META.json").unlink()
   self.assertIn("not merged", G._worktree_remove_reason(wt, forced=True))
 def test_1540_command_v_and_clean_build_apk_script_tool_heads(self)->None:
  """#1540: command -v/$APKSIGNER/$AAPT2 in clean tracked build scripts do not false-positive; unsafe cases stay blocked."""
  with _PO(G, "DEFAULT_ALLOW", ()), _TD() as td:
   repo = Path(td).resolve()
   git(repo, "init", "-q", "-b", "main")
   _w(repo / "precious.txt", "keep\n")
   build_sh = repo / "build-apk.sh"
   _w(
    build_sh,
    '#!/usr/bin/env bash\n'
    'set -euo pipefail\n'
    'for cand in python3 python; do\n'
    '  if command -v "$cand" >/dev/null 2>&1; then break; fi\n'
    'done\n'
    'APKSIGNER="$ANDROID_HOME/build-tools/35.0.0/apksigner"\n'
    'AAPT2="$ANDROID_HOME/build-tools/35.0.0/aapt2"\n'
    '"$APKSIGNER" verify --verbose "$APK_PATH"\n'
    'BADGING="$("$AAPT2" dump badging "$APK_PATH")"\n'
    'echo "$BADGING"\n',
   )
   git(repo, "add", "precious.txt", "build-apk.sh")
   git(repo, "commit", "-qm", "init")
   # Clean tracked script passes even when outer command has command substitutions
   self.assertEqual("", G.block_reason(f"KEY_PASS=$(cat /tmp/p) bash {build_sh} release --distribution personal", repo, repo))
   # Standalone command -v / -V with computed variable does not raise computed command head
   self.assertEqual("", G.block_reason('for cand in a b; do command -v "$cand"; command -V "$cand"; done', repo, repo))
   # Command substitution inside command -v still catches real deletes
   self.assertIn("precious.txt", G.block_reason('command -v "$(rm -rf precious.txt)"', repo, repo))
   # Raw inline APKSIGNER without clean tracked script stays fail-closed
   self.assertIn("computed command head", G.block_reason('APKSIGNER=$(printf "%s%s" r m); "$APKSIGNER" precious.txt', repo, repo))
   # Overriding APKSIGNER to rm in outer command stays fail-closed
   self.assertNotEqual("", G.block_reason(f"APKSIGNER=rm bash {build_sh}", repo, repo))
   # Untracked/modified script stays fail-closed on computed tool head
   _w(build_sh, build_sh.read_text(encoding="utf-8") + 'echo dirty\n')
   self.assertIn("computed command head", G.block_reason(f"KEY_PASS=$(cat /tmp/p) bash {build_sh}", repo, repo))
   git(repo, "checkout", "--", "build-apk.sh")
   # R1 P1 hardening: quoted/escaped/arbitrary outer overrides and script-internal printf/read/declare/concat/eval tricks stay blocked
   for bad_outer in (
    f'APKSIGNER=r"m" bash {build_sh}',
    f'APKSIGNER=/usr/bin/r\\m bash {build_sh}',
    f"APKSIGNER='/usr/bin/r''m' bash {build_sh}",
    f'APKSIGNER=/tmp/evil_tool bash {build_sh}',
    f'APKSIGNER=/usr/bin/find bash {build_sh}',
    f'APKSIGNER=curl bash {build_sh}',
   ):
    self.assertNotEqual("", G.block_reason(bad_outer, repo, repo), bad_outer)
   for idx, bad_body in enumerate((
    'APKSIGNER=apksigner; printf -v APKSIGNER "%s%s" r m; "$APKSIGNER" precious.txt\n',
    'APKSIGNER="/bin/""r""m"; "$APKSIGNER" precious.txt\n',
    'X=r; Y=m; APKSIGNER="$X$Y"; "$APKSIGNER" precious.txt\n',
    'APKSIGNER=$(printf "%s%s" r m); "$APKSIGNER" precious.txt\n',
    'APKSIGNER="/usr/bin/apksigner"; read APKSIGNER <<< "rm"; "$APKSIGNER" precious.txt\n',
    'APKSIGNER="/usr/bin/apksigner"; declare APKSIGNER=rm; "$APKSIGNER" precious.txt\n',
    'APKSIGNER="/usr/bin/apksigner"; true && APKSIGNER=rm; "$APKSIGNER" precious.txt\n',
    'APKSIGNER="${TOOL}"; "$APKSIGNER" precious.txt\n',
   )):
    sp = repo / f"bad_tool_{idx}.sh"
    _w(sp, "#!/usr/bin/env bash\n" + bad_body)
    git(repo, "add", sp.name)
    git(repo, "commit", "-qm", f"bad_{idx}")
    self.assertNotEqual("", G.block_reason(f"KEY_PASS=$(cat /tmp/p) TOOL=rm bash {sp}", repo, repo), f"bad_tool_{idx}")
   # R1 P1 #4 & P2 #6: top-level wildcards rejected in ephemeral-build-paths.txt, and empty HEAD blob does not fall back
   (repo / ".chaos-engine").mkdir(exist_ok=True)
   _w(repo / ".chaos-engine" / "ephemeral-build-paths.txt", "?*\n*/**\n*/*\n*.txt\nandroid-app/assets/\n")
   git(repo, "add", ".chaos-engine/ephemeral-build-paths.txt")
   git(repo, "commit", "-qm", "wildcards")
   pats = G._load_sealed_build_patterns(repo)
   self.assertFalse(G._matches_sealed_build_patterns("notes.txt", pats))
   self.assertFalse(G._matches_sealed_build_patterns("sub/file.txt", pats))
   self.assertTrue(G._matches_sealed_build_patterns("android-app/assets/x.bin", pats))
   # Empty HEAD blob must not fall back to remote_ref
   _w(repo / ".chaos-engine" / "ephemeral-build-paths.txt", "")
   git(repo, "add", ".chaos-engine/ephemeral-build-paths.txt")
   git(repo, "commit", "-qm", "empty-ephemeral")
   self.assertEqual((), G._load_sealed_build_patterns(repo, remote_ref="HEAD~1"))
   # R2 P1 & P2 hardening: quote-spliced outer env, env -S, attached printf -v, for/trap/cmd_sub/stdout-exec/unquoted-head, balanced nested ${BT_VER}, and .env/nested .git inside sealed dir
   for bad_r2_outer in (
    f"env APK'SIGNER_BIN'=/bin/rm bash {build_sh}",
    f'export APK"SIGNER_BIN"=/bin/rm; bash {build_sh}',
    f'env -S "-i APKSIGNER_BIN=/bin/rm bash {build_sh}"',
    f'printf -vAPKSIGNER_BIN /bin/rm; bash {build_sh}',
    f'V="APKSIGNER_BIN=/bin/rm"; export "$V"; bash {build_sh}',
    f"for APKSIGNER_BIN in /bin/rm; do bash {build_sh}; done",
   ):
    self.assertNotEqual("", G.block_reason(bad_r2_outer, repo, repo), bad_r2_outer)
   for idx, bad_r2_body in enumerate((
    'APKSIGNER="/usr/bin/apksigner"\nOUT="$(APKSIGNER=/bin/rm; "$APKSIGNER" precious.txt)"\n',
    'APKSIGNER="/usr/bin/apksigner"\ntrap \'true; APKSIGNER=/bin/rm; "$APKSIGNER" precious.txt\' EXIT\n',
    'APKSIGNER="/usr/bin/apksigner"\nfor APKSIGNER in /bin/rm; do "$APKSIGNER" precious.txt; done\n',
    'APKSIGNER="$(/tmp/apksigner)"\n"$APKSIGNER" precious.txt\n',
    'APKSIGNER="$ANDROID_HOME/build-tools/35.0.0/apksigner"\n$APKSIGNER precious.txt\n',
    'APKSIGNER="/usr/bin/apksigner"\nX=APKSIGNER; printf -v "$X" /bin/rm; "$APKSIGNER" precious.txt\n',
   )):
    sp2 = repo / f"bad_r2_{idx}.sh"
    _w(sp2, "#!/usr/bin/env bash\n" + bad_r2_body)
    git(repo, "add", sp2.name)
    git(repo, "commit", "-qm", f"bad_r2_{idx}")
    self.assertNotEqual("", G.block_reason(f'ANDROID_HOME="/bin/rm -rf " bash {sp2}', repo, repo), f"bad_r2_{idx}")
   nested_sh = repo / "nested_bt.sh"
   _w(
    nested_sh,
    '#!/usr/bin/env bash\n'
    'resolve_sdk_bin() { printf "%s" "$1"; }\n'
    'APKSIGNER="${APKSIGNER_BIN:-$(command -v apksigner 2>/dev/null || resolve_sdk_bin "$ANDROID_HOME/build-tools/${BT_VER}/apksigner")}"\n'
    '"$APKSIGNER" verify --verbose "$APK_PATH"\n',
   )
   git(repo, "add", nested_sh.name)
   git(repo, "commit", "-qm", "nested_bt")
   self.assertEqual("", G.block_reason(f"KEY_PASS=$(cat /tmp/p) bash {nested_sh}", repo, repo))
   # R2 P2: never_touch (.env) and nested .git inside declared sealed-build dir must stay blocked
   pats_env = (G._pattern_regex("tools/rog-baker"), G._pattern_regex("tools/rog-baker/**"))
   (repo / "tools" / "rog-baker" / "sub" / ".git").mkdir(parents=True)
   _w(repo / "tools" / "rog-baker" / ".env", "SECRET=1\n")
   _w(repo / "tools" / "rog-baker" / "sub" / ".git" / "HEAD", "ref: refs/heads/main\n")
   ok_env, _ = G._is_ce_self_cleanup_entry(repo, "?? tools/rog-baker/.env", adopted={}, primary=None, sealed_build_patterns=pats_env)
   ok_git, _ = G._is_ce_self_cleanup_entry(repo, "?? tools/rog-baker/sub/.git/HEAD", adopted={}, primary=None, sealed_build_patterns=pats_env)
   self.assertFalse(ok_env)
   self.assertFalse(ok_git)
 def test_pdca1_rsi_single_quoted_gh_body_file_heredoc_backticks(self):
  """PDCA-1 RSI (#7251): single-quoted gh --body-file - <<'EOF' with markdown backticks & apostrophes must not trip delete guard."""
  gm = load("chaos_engine_guard_rsi_hd", hooks_root(ROOT) / "guard.py")
  with _TD() as td:
   outside = Path(td) / "outside_work"
   outside.mkdir()
   precious = outside / "precious.txt"
   _w(precious, "keep\n")
   for verb in ("pr create --title \"feat: test\"", "pr comment 123", "pr edit 123", "pr review 123 --comment", "issue comment 1554", "issue close 1523"):
    cmd = (
     f"gh {verb} --repo AutomatestHQ/chaos-engine --body-file - <<'EOF'\n"
     f"## Summary\n"
     f"Don't regress `rm -rf {precious}` or `git clean -fd`!\n"
     f"```bash\n"
     f"bash <<'INNER'\n"
     f"rm -rf {precious}\n"
     f"INNER\n"
     f"```\n"
     f"EOF\n"
    )
    self.assertTrue(gm._is_gh_remote_post(cmd), verb)
    inspected, _ = gm._inspect_command_text((cmd,), outside)
    self.assertEqual("", gm.delete_guard_reason(inspected, outside), verb)
    self.assertEqual("", G.block_reason(cmd, outside, outside), verb)
   # Security boundary preserved: inline command substitution, newline chaining, redirects, process-sub, & double-quote/escape tricks stay rejected
   self.assertFalse(gm._is_gh_remote_post('gh issue create --title "$(rm -rf /tmp/x)" --body-file - <<\'EOF\'\nhi\nEOF\n'))
   self.assertFalse(gm._is_gh_remote_post("gh issue comment 1 --body-file - <<'EOF'\nhi\nEOF\nrm -rf /\n"))
   self.assertFalse(gm._is_gh_remote_post("gh pr review 1 --comment\nrm -rf /"))
   self.assertFalse(gm._is_gh_remote_post("gh pr comment 1 --body hi > /tmp/out"))
   self.assertFalse(gm._is_gh_remote_post("gh issue comment 1 --body-file <(rm -rf /)"))
   self.assertFalse(gm._is_gh_remote_post('gh issue comment 1 --body "a\'$(rm -rf /)\'"'))
   self.assertFalse(gm._is_gh_remote_post(r"gh issue comment 1 --body \'$(rm -rf /)\'"))
   self.assertFalse(gm._is_gh_remote_post(r"gh issue comment 1 --body $'a\'' $(rm -rf /) \'"))
   self.assertFalse(gm._is_gh_remote_post(r"gh issue comment 1 --body $'a\'' <(rm -rf /) \'"))
   self.assertFalse(gm._is_gh_remote_post('gh issue comment 1 --body "a\\"" > /tmp/pwn'))
   self.assertFalse(gm.read_only_diagnostic_command(r"ls $'a\'' $(rm -rf /) \'"))
   self.assertFalse(gm.read_only_diagnostic_command('ls "a\\"" > /tmp/pwn'))
   self.assertTrue(gm._has_sub_outside_single_quotes("echo 'safe' && echo `bad`"))
   self.assertTrue(gm._has_sub_outside_single_quotes('echo "a\'$(bad)\'"'))
   self.assertTrue(gm._has_sub_outside_single_quotes(r"echo \'$(bad)\'"))
   self.assertFalse(gm._has_sub_outside_single_quotes("echo 'safe `inside`' && echo ok"))
   # #1565: single-quoted (<<'EOF', <<-'EOF') and backslash-escaped (<<\EOF) allowed; unquoted/post-terminator/indented-terminator denied
   repo_hd = _origin_repo(Path(td), "repo_hd", {"README.md": "hi\n"})
   untracked_hd = repo_hd / "precious.txt"
   _w(untracked_hd, "keep\n")
   gm_dg = gm._delete_guard()
   with _PO(G, "DEFAULT_ALLOW", ()), _PO(gm_dg, "DEFAULT_ALLOW", ()):
    for ok_hd in (
     f"gh pr comment 1 --body-file - <<'EOF'\nProse `rm -rf {untracked_hd}` and `$(cmd)`\nEOF\n",
     f"gh pr comment 1 --body-file - <<-'EOF'\n\tProse `rm -rf {untracked_hd}` and `$(cmd)`\n\tEOF\n",
     f"gh pr comment 1 --body-file - <<\\EOF\nProse `rm -rf {untracked_hd}` and `$(cmd)`\nEOF\n",
    ):
     insp, _ = gm._inspect_command_text((ok_hd,), repo_hd)
     self.assertEqual("", gm.delete_guard_reason(insp, repo_hd), ok_hd)
     self.assertEqual("", G.block_reason(ok_hd, repo_hd, repo_hd), ok_hd)
    for bad_hd in (
     f"gh pr comment 1 --body-file - <<EOF\nProse `rm -rf {untracked_hd}`\nEOF\n",
     f"gh pr comment 1 --body-file - <<'EOF'\nhi\nEOF\n&& rm -rf {untracked_hd}\n",
     f"gh pr comment 1 --body-file - <<'EOF' && rm -rf {untracked_hd}\nhi\nEOF\n",
     f"gh pr comment 1 --body-file - <<'EOF'\nProse `rm -rf {untracked_hd}`\n  EOF\n",
     f"gh pr comment 1 --body-file - <<'EOF'\nhi\n  EOF\nrm -rf {untracked_hd}\n",
    ):
     insp, _ = gm._inspect_command_text((bad_hd,), repo_hd)
     self.assertNotEqual("", gm.delete_guard_reason(insp, repo_hd), bad_hd)
     self.assertNotEqual("", G.block_reason(bad_hd, repo_hd, repo_hd), bad_hd)
 def test_1593_remote_default_origin_head_and_dangling_fallback(self):
  """#1593: origin/HEAD prefers valid origin/main over stale origin/master, and dangling origin/HEAD falls back to live origin/main."""
  with _TD() as td:
   base = Path(td).resolve()
   repo = _origin_repo(base, "docs", {"README.md": "v1\n"}, sym_head=True)
   old_sha = subprocess.check_output([GIT, "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
   _w(repo / "README.md", "v2\n")
   git(repo, "add", "README.md")
   git(repo, "commit", "-qm", "v2")
   git(repo, "push", "-q", "origin", "main")
   git(repo, "update-ref", "refs/remotes/origin/master", old_sha)
   wt = base / "wt-docs-clean"
   _wt_add(repo, "wt-main", wt, "origin/main")
   # Case A: valid origin/HEAD -> origin/main wins even when stale origin/master exists
   self.assertEqual("refs/remotes/origin/main", G._remote_default_rev(repo))
   self.assertEqual("refs/remotes/origin/main", G._remote_default_branch_ref(repo))
   self.assertTrue(G._linked_worktree_merged_or_pushed(wt))
   self.assertEqual("", G._branch_force_delete_reason(repo, "wt-main"))
   # Case B: dangling origin/HEAD -> deleted origin/master falls back to live refs/remotes/origin/main
   git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
   git(repo, "update-ref", "-d", "refs/remotes/origin/master")
   self.assertIsNone(G._remote_default_rev(repo))
   self.assertEqual("refs/remotes/origin/main", G._remote_default_branch_ref(repo))
   self.assertTrue(G._linked_worktree_merged_or_pushed(wt))
   self.assertEqual("", G._branch_force_delete_reason(repo, "wt-main"))
if __name__=="__main__":
 unittest.main()
