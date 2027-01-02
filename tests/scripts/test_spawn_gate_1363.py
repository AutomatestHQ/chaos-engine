"""Fail-closed tests for tool.py spawn-gate (#1363)."""
import json,sys
from unittest import mock
import pytest
from tests.support import HARNESS,_TDP,load_path_mod
SG=load_path_mod(HARNESS/"runtime"/"spawn_gate.py","spawn_gate_1363");EV,MN=SG.evaluate_spawn_gate,SG.main
_PP,_CF,_FA,_FR,_CB,_LD,_CM,_MC,_ST,_RS="platform_profile","custom_fan_curve","firmware_auto_fans","fan_rpm","cpu_boost","loadavg_1m","cloud_max_concurrent","max_concurrent","status","reasons"
OK={"cpu_c":58.0,"gpu_c":52.0,"gpu_probe_error":False,"loadavg_1m":1.2,"mem_avail_gib":20.0,"disk_free_gib":80.0,"platform_profile":"quiet","custom_fan_curve":True}
@pytest.mark.parametrize("o,k",[
 ({"cpu_c":84},"cpu_c"),({"gpu_c":80},"gpu_c"),({"loadavg_1m":7},"loadavg_1m"),
 ({"mem_avail_gib":5.9},"mem_avail_gib"),({"disk_free_gib":14.9},"disk_free_gib"),
 ({"cpu_c":None},"sensor_unreadable:cpu_c"),({"loadavg_1m":None},"sensor_unreadable:loadavg_1m"),
 ({"mem_avail_gib":None},"sensor_unreadable:mem_avail_gib"),({"disk_free_gib":None},"sensor_unreadable:disk_free_gib"),
 ({"gpu_c":None,"gpu_probe_error":True},"sensor_unreadable:gpu_c"),({"cpu_c":float("nan")},"sensor_unreadable:cpu_c"),({"cpu_c":-5},"sensor_unreadable:cpu_c"),
])
def test_pause(o,k):
 r=EV({**OK,**o})
 assert r[_ST]=="PAUSE" and r[_MC]==0 and r["stagger_s"]==60
 assert any(k in x for x in r[_RS])
def test_require_gpu():
 r=EV({**OK,"gpu_c":None},require_gpu=True)
 assert r[_ST]=="PAUSE"
 assert "sensor_unreadable:gpu_c" in r[_RS]
 assert MN(["--ok-max","0"])==2
@pytest.mark.parametrize("o,k",[
 ({"cpu_c":76},"cpu_c"),({"gpu_c":72},"gpu_c"),({_LD:4},_LD),
 ({"mem_avail_gib":9.9},"mem_avail_gib"),({"disk_free_gib":29.9},"disk_free_gib"),
 ({_PP:"performance"},"platform_profile=performance"),({_CF:False},"custom_fan_curve=inactive"),
])
def test_throttle(o,k):
 r=EV({**OK,**o})
 assert r[_ST]=="THROTTLE" and r[_MC]==1 and r["stagger_s"]==60
 assert any(k in x for x in r[_RS])
def test_ok_and_advisory():
 q=EV(OK,ok_max=3)
 assert q[_ST]=="OK" and q[_MC]==3 and q["stagger_s"]==30
 assert q[_RS]==[]
 b=EV({**OK,_PP:"balanced"})
 assert b[_ST]=="OK"
 assert b[_RS]==["advisory:platform_profile=balanced"]
def test_non_linux(monkeypatch):
 monkeypatch.setattr(SG.sys,"platform","win32")
 monkeypatch.setattr(SG.os,"getloadavg",None,raising=False)
 monkeypatch.setattr(SG.shutil,"which",lambda _:None)
 s=SG.probe_sensors()
 assert s["cpu_c"] is s["gpu_c"] is s[_LD] is s[_PP] is None
 assert EV(s)[_ST]=="PAUSE"
def test_cli_and_mutex(capsys):
 for o,ec in[({},0),({"cpu_c":77},1),({"cpu_c":None},2)]:
  with mock.patch.object(SG,"probe_sensors",return_value={**OK,**o}):
   assert MN(["--ok-max","2"])==ec
  d=json.loads(capsys.readouterr().out)
  assert set(d)=={_ST,_MC,_CM,"stagger_s","heavy_build_mutex",_RS,"sensors"}
  assert d["heavy_build_mutex"]["max_slots"]==1 and d["heavy_build_mutex"]["nice"]==12
  assert d["heavy_build_mutex"]["ionice_class"]==3
 with _TDP() as td:
  lp=td/"b.lock"
  with SG.heavy_build_mutex(lp) as g:
   assert g==lp
   assert lp.exists()
  assert MN(["--lock-path",str(lp),"--exec","--",sys.executable,"-c","raise SystemExit(7)"])==7
def test_dl_xdg_and_exec_ionice(monkeypatch):
 import os,stat,tempfile
 with _TDP() as td:
  xdg=td/"run";xdg.mkdir(mode=0o700);os.chmod(xdg,0o700)
  monkeypatch.setattr(SG.os,"name","posix")
  monkeypatch.setenv("XDG_RUNTIME_DIR",str(xdg))
  expected=str(xdg/"ce-heavy-build.lock")
  assert SG._dl()==expected
  ev=EV(OK)
  assert ev["heavy_build_mutex"]["lock_path"]==expected
  assert ev["heavy_build_mutex"]["posix_prefix"][2]==expected
  fb=str(SG.P(tempfile.gettempdir())/f"ce-heavy-build-{os.getuid()}"/"ce-heavy-build.lock")
  bad_mode=td/"badmode";bad_mode.mkdir();os.chmod(bad_mode,0o770)
  sym=td/"sym";sym.symlink_to(xdg)
  for bad in (str(td/"missing"),str(bad_mode),str(sym)):
   monkeypatch.setenv("XDG_RUNTIME_DIR",bad)
   assert SG._dl()==fb
  monkeypatch.delenv("XDG_RUNTIME_DIR",raising=False)
  assert SG._dl()==fb
  ftmp=td/"tmpbase";ftmp.mkdir()
  monkeypatch.setattr(SG.T,"gettempdir",lambda:str(ftmp))
  with SG.heavy_build_mutex() as g:
   assert g==ftmp/f"ce-heavy-build-{os.getuid()}"/"ce-heavy-build.lock"
   assert stat.S_IMODE(g.parent.lstat().st_mode)==0o700
  seen=[]
  monkeypatch.setattr(SG.sys,"platform","linux")
  monkeypatch.setattr(SG.shutil,"which",lambda b:"/usr/bin/ionice" if b=="ionice" else None)
  def _fake_run(c,**k):
   seen.append(c)
   if k.get("preexec_fn"):k["preexec_fn"]()
   return mock.Mock(returncode=0)
  monkeypatch.setattr(SG.S,"run",_fake_run)
  monkeypatch.setattr(SG.os,"nice",mock.Mock(side_effect=PermissionError("EPERM")),raising=False)
  lp=td/"i.lock"
  assert MN(["--lock-path",str(lp),"--exec","--","echo","ok"])==0
  assert MN(["--lock-path",str(lp),"--exec","--","/usr/bin/ionice","-c","2","echo","ok"])==0
  assert seen==[["/usr/bin/ionice","-c","3","echo","ok"],["/usr/bin/ionice","-c","2","echo","ok"]]
  monkeypatch.setattr(SG.S,"run",mock.Mock(side_effect=SG.S.SubprocessError("boom")))
  assert MN(["--lock-path",str(lp),"--exec","--","echo","fail"])==126
def test_1388_lock_path_helper_legacy_warn_and_perf_boost0(capsys):
 for fl in("--lock-path","--print-lock-path"):
  assert MN([fl])==0 and capsys.readouterr().out.strip()==SG._dl()
 assert MN(["--lock-path","--exec","--","echo","hi"])==2
 assert MN(["--exec","--lock-path","--","echo","hi"])==2
 pb={**OK,_PP:"performance",_CB:False,_CF:True}
 ok_p=EV({**pb,"legacy_tmp_lock":True})
 assert ok_p[_ST]=="OK"
 assert any("boost=0" in r for r in ok_p[_RS]) and any("legacy_lock_present=/tmp/ce-heavy-build.lock" in r for r in ok_p[_RS])
 for bad in({_CB:True},{_CF:False},{"cpu_c":77},{"gpu_c":73},{_LD:4.5},{"mem_avail_gib":9.5}):
  assert EV({**pb,**bad})[_ST]=="THROTTLE"
 assert EV({**pb,"cpu_c":84})[_ST]=="PAUSE"
def test_1455_auto_fans(monkeypatch):
 with _TDP() as td:
  a,c=td/"hwmon5",td/"hwmon6";a.mkdir();c.mkdir()
  for f,v in((a/"fan1_input","7000"),(a/"fan2_input","4900"),(a/"pwm1_enable","2"),(a/"pwm2_enable","2"),(c/"pwm1_enable","2"),(c/"pwm2_enable","2")):f.write_text(v+"\n")
  monkeypatch.setattr(SG,"_H",str(td/"hwmon*")+"/")
  assert SG._fn()is False and SG._fr()==7000 and SG._fa(7000,66)is True
  (a/"fan1_input").write_text("0\n");(a/"fan2_input").write_text("0\n")
  assert SG._fr()==0 and SG._fa(0,52,50)is True and SG._fa(0,60)is False and SG._fa(0,52,60)is False
  assert SG._fa(None,52)is False and SG._fa(float("nan"),52)is False and SG._fa(-1,52)is False
  (c/"pwm1_enable").write_text("3\n")
  assert SG._fa(4900,55)is False
 pa={**OK,_PP:"performance",_CB:False,_CF:False,_FA:True,_FR:4900,"cpu_c":66.0}
 r=EV(pa)
 assert r[_ST]=="OK"and r[_MC]==4==r[_CM]
 assert any("firmware_auto_fans=active"in x for x in r[_RS])
 assert not any("custom_fan_curve=inactive"in x for x in r[_RS])
 assert EV({**pa,_FR:0,"cpu_c":52})[_ST]=="OK"
 rq=EV({**OK,_CF:False,_FA:True,_FR:3200})
 assert rq[_ST]=="OK"and"advisory:firmware_auto_fans=active"in rq[_RS]
 for hot in({_FR:0,"cpu_c":60},{_FR:0,"cpu_c":68},{_FR:0,"cpu_c":52,"gpu_c":65},{_CF:True,_FR:0,"cpu_c":65}):
  rh=EV({**pa,**hot})
  assert rh[_ST]=="PAUSE"and rh[_MC]==0==rh[_CM]
  assert any("fans_stopped_hot"in x for x in rh[_RS])
 assert EV({**pa,_FR:None})[_ST]=="THROTTLE"
 assert EV({**OK,_CF:False,_FA:True,"cpu_c":52})[_ST]=="THROTTLE"
 assert EV({**pa,_CB:True})[_ST]=="THROTTLE"
def test_1455_cloud_e2e(capsys):
 import subprocess as sp,threading as th
 ext={**OK,_LD:12.5};re_=EV(ext,ok_max=4)
 assert re_[_ST]=="PAUSE"and re_[_MC]==0 and re_[_CM]==4
 assert any("loadavg_only"in x for x in re_[_RS])
 rw=EV({**ext,"cpu_c":79.9,"gpu_c":75.9,"mem_avail_gib":8,"disk_free_gib":30},ok_max=4)
 assert rw[_ST]=="PAUSE"and rw[_MC]==0 and rw[_CM]==2
 assert EV({**OK,_LD:5},ok_max=4)[_CM]==4 and EV(ext,ok_max=0)[_CM]==0 and EV(ext,ok_max=1)[_CM]==1
 rt=EV({**OK,"cpu_c":77},ok_max=4)
 assert rt[_ST]=="THROTTLE"and rt[_MC]==1==rt[_CM]
 assert not any("cloud_agents_allowed"in x for x in rt[_RS])
 for h in({"cpu_c":84},{"gpu_c":80},{"mem_avail_gib":5.9},{"disk_free_gib":14.9},{_LD:None},{"cpu_c":None},{_FR:0,"cpu_c":65},{**ext,"cpu_c":80},{**ext,"gpu_c":76},{**ext,"mem_avail_gib":7.9},{**ext,"disk_free_gib":29.9},{**ext,_CF:False},{**ext,_PP:"performance",_CB:True}):
  assert EV({**OK,**h},ok_max=4)[_CM]==0,h
 assert EV({**OK,**ext,"gpu_c":None,"gpu_probe_error":True},ok_max=4,require_gpu=True)[_CM]==0
 ca=["--ok-max","4","--cloud-agents"]
 for s,ag,ec,cm in((ext,["--ok-max","4"],2,4),(ext,ca,0,4),({**OK,_LD:5},ca,0,4),({**ext,"cpu_c":77},ca,1,2),({**OK,"cpu_c":84},ca,2,0),({**OK,"mem_avail_gib":5.5},ca,2,0),({**OK,_FR:0,"cpu_c":65},ca,2,0)):
  with mock.patch.object(SG,"probe_sensors",return_value=s):assert MN(ag)==ec
  assert json.loads(capsys.readouterr().out)[_CM]==cm
 tl=str(HARNESS/"tool.py")
 hp=sp.run([sys.executable,tl,"spawn-gate","--help"],capture_output=True,text=True,timeout=15,check=False)
 assert hp.returncode==0 and"--cloud-agents"in hp.stdout
 with _TDP() as td:
  lp,lg=td/"e.lock",td/"e.log";p1=p2=t=None
  w1="import pathlib,sys\np=pathlib.Path(sys.argv[1])\nwith p.open('a') as f:f.write('a:s\\n')\nprint('go',flush=True);sys.stdin.read()\nwith p.open('a') as f:f.write('a:e\\n')"
  w2="import pathlib,sys\nwith pathlib.Path(sys.argv[1]).open('a') as f:f.write('b:s\\nb:e\\n')"
  try:
   p1=sp.Popen([sys.executable,tl,"spawn-gate","--lock-path",str(lp),"--exec","--",sys.executable,"-c",w1,str(lg)],stdin=sp.PIPE,stdout=sp.PIPE,text=True)
   got=[];t=th.Thread(target=lambda:got.append(p1.stdout.readline().strip()),daemon=True);t.start();t.join(10)
   assert got==["go"]
   p2=sp.Popen([sys.executable,tl,"spawn-gate","--lock-path",str(lp),"--exec","--",sys.executable,"-c",w2,str(lg)])
   with pytest.raises(sp.TimeoutExpired):p2.wait(timeout=0.35)
   assert lg.read_text().splitlines()==["a:s"]
   p1.stdin.close();assert p1.wait(timeout=15)==0 and p2.wait(timeout=15)==0
   assert lg.read_text().splitlines()==["a:s","a:e","b:s","b:e"]
  finally:
   for p in(p1,p2):
    if p is None:continue
    if p.stdin and not p.stdin.closed:p.stdin.close()
    if p.poll()is None:p.kill()
    p.wait(timeout=5)
   if t:t.join(1)
   if p1 and p1.stdout and not p1.stdout.closed:p1.stdout.close()
def test_1548_ust_and_discover_envs_systemd(monkeypatch):
 """#1548: _ust() handles systemctl exit codes without UnboundLocalError and discover_local_coding_envs works."""
 monkeypatch.setattr(SG.shutil,"which",lambda b:"/usr/bin/systemctl"if b=="systemctl"else("/usr/bin/ollama"if b=="ollama"else None))
 for rc_a,out_a,rc_e,out_e,exp in(
  (0,"active\n",0,"enabled\n",(True,True)),
  (3,"inactive\n",1,"disabled\n",(False,False)),
  (4,"unknown\n",4,"static\n",(False,True)),
  (0,"active\n",0,"enabled-runtime\n",(True,True)),
  (2,"err\n",127,"missing\n",(None,None)),
 ):
  def _fake_sp(cmd,ra=rc_a,oa=out_a,re_=rc_e,oe=out_e):
   if cmd[1]=="is-active":return mock.Mock(returncode=ra,stdout=oa)
   return mock.Mock(returncode=re_,stdout=oe)
  monkeypatch.setattr(SG,"_sp",_fake_sp)
  assert SG._ust("ollama.service")==exp
 monkeypatch.setattr(SG,"_sp",mock.Mock(side_effect=SG.S.TimeoutExpired(["systemctl"],5)))
 assert SG._ust("ollama.service")==(None,None)
 monkeypatch.setattr(SG,"_sp",lambda cmd:mock.Mock(returncode=0,stdout="active\n"if cmd[1]=="is-active"else"enabled\n"))
 monkeypatch.setattr(SG,"_ptab",lambda:[("ollama",128.5)])
 res=SG.discover_local_coding_envs(sensors=OK)
 assert res["environments"]and res["environments"][0]["name"]=="ollama"
 assert res["environments"][0]["running"]is True and res["environments"][0]["boot_enabled"]is True
 assert "local_coding_env_policy"in res and "safety_gates"in res
def test_1549_cloud_allowed_on_nvml_gpu_probe_error(capsys):
 """#1549: NVML gpu_probe_error unblocks --cloud-agents/--for cloud when host is healthy; local & --require-gpu stay PAUSE."""
 nvml_err={**OK,"gpu_c":None,"gpu_probe_error":True}
 r_local=EV(nvml_err,ok_max=4)
 assert r_local[_ST]=="PAUSE"and r_local[_MC]==0 and r_local[_CM]==4
 assert "sensor_unreadable:gpu_c"in r_local[_RS]
 assert "advisory:gpu_probe_error_cloud_allowed"in r_local[_RS]
 r_warm=EV({**nvml_err,"cpu_c":77},ok_max=4)
 assert r_warm[_ST]=="PAUSE"and r_warm[_MC]==0 and r_warm[_CM]==2
 assert "advisory:gpu_probe_error_cloud_allowed"in r_warm[_RS]
 r_req=EV(nvml_err,ok_max=4,require_gpu=True)
 assert r_req[_ST]=="PAUSE"and r_req[_MC]==0 and r_req[_CM]==0
 assert "advisory:gpu_probe_error_cloud_allowed"not in r_req[_RS]
 for unsafe in({"cpu_c":86},{_FR:0,"cpu_c":65},{_FR:0,"cpu_c":50},{"mem_avail_gib":5.0},{"disk_free_gib":14.0},{"cpu_c":80},{"mem_avail_gib":7.9},{"disk_free_gib":29.9},{_CF:False},{"gpu_probe_error":"true"}):
  ru=EV({**nvml_err,**unsafe},ok_max=4)
  assert ru[_ST]=="PAUSE"and ru[_MC]==0 and ru[_CM]==0,unsafe
  assert "advisory:gpu_probe_error_cloud_allowed"not in ru[_RS],unsafe
 for args,sensor,exp_ec,exp_cm in(
  (["--ok-max","4"],nvml_err,2,4),
  (["--ok-max","4","--for","local"],nvml_err,2,4),
  (["--ok-max","4","--cloud-agents"],nvml_err,0,4),
  (["--ok-max","4","--for","cloud"],nvml_err,0,4),
  (["--ok-max","4","--cloud-agents"],{**nvml_err,"cpu_c":77},1,2),
  (["--ok-max","4","--cloud-agents","--require-gpu"],nvml_err,2,0),
  (["--ok-max","4","--for","cloud","--require-gpu"],nvml_err,2,0),
  (["--ok-max","4","--cloud-agents"],{**nvml_err,"cpu_c":86},2,0),
  (["--ok-max","4","--cloud-agents"],{**nvml_err,_FR:0,"cpu_c":65},2,0),
  (["--ok-max","4","--cloud-agents"],{**nvml_err,"mem_avail_gib":5.0},2,0),
 ):
  with mock.patch.object(SG,"probe_sensors",return_value=sensor):
   assert MN(args)==exp_ec,args
  out=json.loads(capsys.readouterr().out)
  assert out[_CM]==exp_cm,args
def test_1562_discover_llama_user_units_non_path_and_vram(monkeypatch):
 """#1562: detect non-$PATH llama-server via /proc/<pid>/exe + systemctl --user + VRAM with NVML fallback & D6-B policy."""
 with _TDP() as td:
  proc_dir=td/"1067558";proc_dir.mkdir()
  (proc_dir/"cmdline").write_bytes(b"/custom/wrapper\0--port\018080\0")
  (proc_dir/"comm").write_text("llama-server\n",encoding="utf-8")
  (proc_dir/"status").write_text("Name:\tllama-server\nVmRSS:\t13200000 kB\n",encoding="utf-8")
  real_bin=td/"llama-server";real_bin.write_text("",encoding="utf-8")
  if SG.os.name!="nt":(proc_dir/"exe").symlink_to(real_bin)
  monkeypatch.setattr(SG.sys,"platform","linux")
  monkeypatch.setattr(SG.glob,"glob",lambda p:[str(proc_dir)]if p=="/proc/[0-9]*"else[])
  pt=SG._ptab()
  assert len(pt)==1 and pt[0][0]=="llama-server" and pt[0][1]>12000.0 and pt[0][2]==1067558
  def _fake_which(b):
   return {"systemctl":"/usr/bin/systemctl","nvidia-smi":"/usr/bin/nvidia-smi"}.get(b)
  monkeypatch.setattr(SG.shutil,"which",_fake_which)
  user_units={"llama-local.service","llama-router.service"}
  monkeypatch.setattr(SG,"_cgroup_unit",lambda pid:("llama-local.service",True)if pid==1067558 else None)
  def _fake_sp(cmd):
   if cmd[0]=="/usr/bin/nvidia-smi":return mock.Mock(returncode=0,stdout="1067558, 5302\n")
   if"list-unit-files"in cmd:
    if"--user"in cmd and"llama*.service"in cmd:return mock.Mock(returncode=0,stdout="llama-local.service enabled enabled\nllama-router.service enabled enabled\n")
    return mock.Mock(returncode=0,stdout="")
   if cmd[1]=="--user"and cmd[3]in user_units:
    return mock.Mock(returncode=0,stdout="active\n"if cmd[2]=="is-active"else"enabled\n")
   return mock.Mock(returncode=4,stdout="inactive\n"if"is-active"in cmd else"not-found\n")
  monkeypatch.setattr(SG,"_sp",_fake_sp)
  pol={"decision":"leave","scope":"standing","allowed_mutations":"none","rollback_path":"none"}
  res=SG.discover_local_coding_envs(policy=pol,sensors=OK)
  llama=next(e for e in res["environments"]if e["name"]=="llama-server")
  assert llama["installed"]is True and llama["running"]is True and llama["boot_enabled"]is True
  assert llama["ram_mb"]>12000.0 and llama["vram_mb"]==5302.0
  assert llama["rollback_hint"]=="systemctl --user start llama-local.service"
  assert set(llama["units"])==user_units
  assert res["alignment_required"]is False
  assert res["local_coding_env_policy"]["decision"]=="leave"and res["local_coding_env_policy"]["scope"]=="standing"
  # NVML error gracefully yields vram_mb=0.0
  monkeypatch.setattr(SG,"_sp",lambda cmd:mock.Mock(returncode=9,stdout="Failed to initialize NVML\n")if cmd[0]=="/usr/bin/nvidia-smi"else _fake_sp(cmd))
  res_nvml=SG.discover_local_coding_envs(sensors=OK)
  llama_nvml=next(e for e in res_nvml["environments"]if e["name"]=="llama-server")
  assert llama_nvml["vram_mb"]==0.0 and llama_nvml["running"]is True
  # Cross-OS safe no-op when systemctl & /proc are absent
  monkeypatch.setattr(SG.sys,"platform","win32")
  monkeypatch.setattr(SG.shutil,"which",lambda _:None)
  res_win=SG.discover_local_coding_envs(sensors=OK)
  assert res_win["environments"]==[] and res_win["alignment_required"]is False
  # R1 P2: deduplicate shared unit names, keep disabled --user unit, and match script-backed vllm via aliases
  py_dir=td/"2002";py_dir.mkdir()
  (py_dir/"cmdline").write_bytes(b"/usr/bin/python3.12\0/usr/local/bin/vllm\0serve\0")
  (py_dir/"comm").write_text("python3.12\n",encoding="utf-8")
  (py_dir/"status").write_text("VmRSS:\t204800 kB\n",encoding="utf-8")
  monkeypatch.setattr(SG.sys,"platform","linux")
  monkeypatch.setattr(SG.glob,"glob",lambda p:[str(py_dir)]if p=="/proc/[0-9]*"else[])
  monkeypatch.setattr(SG.shutil,"which",lambda b:"/usr/bin/systemctl"if b=="systemctl"else None)
  def _fake_sp_r1(cmd):
   if"ollama.service"in cmd:return mock.Mock(returncode=0,stdout="active\n"if"is-active"in cmd else"enabled\n")
   if"--user"in cmd and"vllm.service"in cmd:return mock.Mock(returncode=3 if"is-active"in cmd else 1,stdout="inactive\n"if"is-active"in cmd else"disabled\n")
   return mock.Mock(returncode=4,stdout="inactive\n"if"is-active"in cmd else"not-found\n")
  monkeypatch.setattr(SG,"_sp",_fake_sp_r1)
  res_r1=SG.discover_local_coding_envs(sensors=OK)
  ol=next(e for e in res_r1["environments"]if e["name"]=="ollama")
  assert ol["units"]==["ollama.service"]
  vl=next(e for e in res_r1["environments"]if e["name"]=="vllm")
  assert vl["running"]is True and vl["boot_enabled"]is False and vl["rollback_hint"]=="systemctl --user start vllm.service"
  # R2 P2: non-interpreter arg1 (e.g. rg /path/to/opencode) must NOT match as running; enabled --user unit beats disabled system unit
  rg_dir=td/"2003";rg_dir.mkdir()
  (rg_dir/"cmdline").write_bytes(b"/usr/bin/rg\0/var/log/opencode\0")
  (rg_dir/"comm").write_text("rg\n",encoding="utf-8")
  (rg_dir/"status").write_text("VmRSS:\t10240 kB\n",encoding="utf-8")
  monkeypatch.setattr(SG.glob,"glob",lambda p:[str(rg_dir)]if p=="/proc/[0-9]*"else[])
  def _fake_sp_r2(cmd):
   if"ollama.service"in cmd and"--user"not in cmd:return mock.Mock(returncode=3 if"is-active"in cmd else 1,stdout="inactive\n"if"is-active"in cmd else"disabled\n")
   if"ollama.service"in cmd and"--user"in cmd:return mock.Mock(returncode=3 if"is-active"in cmd else 0,stdout="inactive\n"if"is-active"in cmd else"enabled\n")
   return mock.Mock(returncode=4,stdout="inactive\n"if"is-active"in cmd else"not-found\n")
  monkeypatch.setattr(SG,"_sp",_fake_sp_r2)
  res_r2=SG.discover_local_coding_envs(sensors=OK)
  assert not any(e["name"]=="opencode"for e in res_r2["environments"])
  ol2=next(e for e in res_r2["environments"]if e["name"]=="ollama")
  assert ol2["boot_enabled"]is True and ol2["rollback_hint"]=="systemctl --user enable ollama.service"
def test_1594_top_procs_on_pause_throttle_and_omitted_on_ok(monkeypatch,capsys):
 """#1594: --top-procs / top_procs=True attaches capped sorted process summary only on PAUSE/THROTTLE."""
 snap=[
  {"name":"low_cpu_small","pid":10,"rss_mib":100.2,"cpu_pct":1.0},
  {"name":"mid_cpu_big","pid":20,"rss_mib":2048.5,"cpu_pct":45.0},
  {"name":"mid_cpu_small","pid":30,"rss_mib":512.0,"cpu_pct":45.0},
  {"name":"hot_cpu","pid":40,"rss_mib":300.0,"cpu_pct":98.7},
  {"name":"idle_big","pid":50,"rss_mib":4096.0,"cpu_pct":0.0},
  {"name":"tie_a","pid":60,"rss_mib":1024.0,"cpu_pct":12.5},
  {"name":"tie_b","pid":70,"rss_mib":1024.0,"cpu_pct":12.5},
 ]
 boom=mock.Mock(side_effect=AssertionError("must not invoke procs_fn"))
 assert "top_procs" not in EV(OK,top_procs=True,procs_fn=boom)
 assert "top_procs" not in EV({**OK,"cpu_c":77.0},top_procs=False,procs_fn=boom)
 assert "top_procs" not in EV({**OK,"cpu_c":86.0},top_procs=False,procs_fn=boom)
 assert boom.call_count==0
 for sens,exp_st in(({**OK,"cpu_c":77.0},"THROTTLE"),({**OK,"cpu_c":86.0},"PAUSE")):
  calls=[]
  r=EV(sens,top_procs=True,procs_fn=lambda c=calls:(c.append(1) or list(snap)))
  assert r[_ST]==exp_st and calls==[1]
  tp=r["top_procs"]
  assert len(tp)==5
  assert all(set(row)=={"name","pid","rss_mib","cpu_pct"} for row in tp)
  assert [row["pid"] for row in tp]==[40,20,30,60,70]
 # CLI --top-procs on OK / THROTTLE / PAUSE
 with mock.patch.object(SG,"collect_top_procs",return_value=snap[:5]) as mcp:
  with mock.patch.object(SG,"probe_sensors",return_value=OK):
   assert MN(["--top-procs"])==0
  d_ok=json.loads(capsys.readouterr().out)
  assert "top_procs" not in d_ok and mcp.call_count==0
  for sens,ec in(({**OK,"cpu_c":77.0},1),({**OK,"cpu_c":86.0},2)):
   with mock.patch.object(SG,"probe_sensors",return_value=sens):
    assert MN(["--top-procs"])==ec
   d=json.loads(capsys.readouterr().out)
   assert "top_procs" in d and len(d["top_procs"])==5
  assert mcp.call_count==2
 # collect_top_procs parses ps output safely, filters self ps PID & caps at 5
 ps_out="\n".join([
  "999 ps 1024 99.9",
  "101 python3 204800 55.2",
  "102 my helper 102400 88.4",
  "103 chrome 512000 12.1",
  "104 rustc 307200 12.1",
  "105 ps 2048 2.0",
  "106 sleep 1024 0.0",
  "badline",
 ])
 monkeypatch.setattr(SG.os,"name","posix")
 monkeypatch.setattr(SG.shutil,"which",lambda b:"/bin/ps" if b=="ps" else None)
 class _FakePopen:
  def __init__(self,stdout="",rc=0,pid=999,timeout=False):
   self.pid,self.returncode,self._out,self._timeout,self.killed,self.comms,self.timeouts=pid,rc,stdout,timeout,False,0,[]
  def __enter__(self):return self
  def __exit__(self,*_):return False
  def kill(self):self.killed=True;self._timeout=False
  def communicate(self,timeout=None):
   self.comms+=1;self.timeouts.append(timeout)
   if self._timeout:raise SG.S.TimeoutExpired(["ps"],timeout)
   return self._out,""
 seen_env=[]
 seen_kwargs=[]
 def _fake_popen(*a,**k):
  seen_env.append(k.get("env"))
  seen_kwargs.append(k)
  return _FakePopen(ps_out,pid=999)
 monkeypatch.setattr(SG.S,"Popen",_fake_popen)
 parsed=SG.collect_top_procs(10)
 assert seen_env and seen_env[0]["LC_ALL"]=="C"
 assert seen_kwargs and seen_kwargs[0].get("errors")=="replace"
 assert len(parsed)==5
 assert parsed[0]=={"name":"my helper","pid":102,"rss_mib":100.0,"cpu_pct":88.4}
 assert [p["pid"] for p in parsed]==[102,101,103,104,105]
 assert parsed[4]=={"name":"ps","pid":105,"rss_mib":2.0,"cpu_pct":2.0}
 monkeypatch.setattr(SG.S,"Popen",lambda *a,**k:_FakePopen("107 locale_proc 20480 42,7\n108 ok_proc 10240 1,5\n",pid=999))
 loc_parsed=SG.collect_top_procs(5)
 assert loc_parsed==[{"name":"locale_proc","pid":107,"rss_mib":20.0,"cpu_pct":42.7},{"name":"ok_proc","pid":108,"rss_mib":10.0,"cpu_pct":1.5}]
 timed=_FakePopen(timeout=True,pid=999)
 monkeypatch.setattr(SG.S,"Popen",lambda *a,**k:timed)
 assert SG.collect_top_procs()==[]
 assert timed.killed and timed.comms==2 and timed.timeouts==[3,2]
 monkeypatch.setattr(SG.os,"name","nt")
 assert SG.collect_top_procs()==[]
 with mock.patch.object(SG,"probe_sensors",return_value=OK):
  assert MN(["--help"])==0
 assert "--top-procs" in capsys.readouterr().out
def test_ce3_top_rss_procs_surfaces_mid_cpu_memory_leakers(monkeypatch,capsys):
 """CE-3 RSI: --top-procs surfaces top RSS leakers in top_rss_procs alongside CPU top_procs."""
 ps_out="\n".join([
  "101 cc1 128000 95.0",
  "102 cc2 128000 90.0",
  "103 cc3 128000 85.0",
  "104 cc4 128000 80.0",
  "105 cc5 128000 75.0",
  "201 unittest_leak 4194304 2.5",
  "202 browser_leak 2097152 1.0",
 ])
 monkeypatch.setattr(SG.os,"name","posix")
 monkeypatch.setattr(SG.shutil,"which",lambda b:"/bin/ps" if b=="ps" else None)
 class _FakePopen:
  def __init__(self):self.pid,self.returncode=999,0
  def __enter__(self):return self
  def __exit__(self,*_):return False
  def communicate(self,timeout=None):return ps_out,""
 monkeypatch.setattr(SG.S,"Popen",lambda *a,**k:_FakePopen())
 with mock.patch.object(SG,"probe_sensors",return_value={**OK,"mem_avail_gib":5.2}):
  assert MN(["--top-procs"])==2
 d=json.loads(capsys.readouterr().out)
 assert [r["pid"] for r in d["top_procs"]]==[101,102,103,104,105]
 assert [r["pid"] for r in d["top_rss_procs"][:2]]==[201,202]
 assert d["top_rss_procs"][0]["name"]=="unittest_leak" and d["top_rss_procs"][0]["rss_mib"]==4096.0
 assert "top_rss_procs" not in EV(OK,top_procs=True)
