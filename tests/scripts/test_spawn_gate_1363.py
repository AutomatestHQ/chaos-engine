"""Fail-closed tests for tool.py spawn-gate (#1363)."""
import json,sys
from unittest import mock
import pytest
from tests.support import HARNESS,_TDP,load_path_mod
SG=load_path_mod(HARNESS/"runtime"/"spawn_gate.py","spawn_gate_1363")
OK={"cpu_c":58.0,"gpu_c":52.0,"gpu_probe_error":False,"loadavg_1m":1.2,"mem_avail_gib":20.0,"disk_free_gib":80.0,"platform_profile":"quiet","custom_fan_curve":True}
@pytest.mark.parametrize("o,k",[
 ({"cpu_c":84},"cpu_c"),({"gpu_c":80},"gpu_c"),({"loadavg_1m":7},"loadavg_1m"),
 ({"mem_avail_gib":5.9},"mem_avail_gib"),({"disk_free_gib":14.9},"disk_free_gib"),
 ({"cpu_c":None},"sensor_unreadable:cpu_c"),({"loadavg_1m":None},"sensor_unreadable:loadavg_1m"),
 ({"mem_avail_gib":None},"sensor_unreadable:mem_avail_gib"),({"disk_free_gib":None},"sensor_unreadable:disk_free_gib"),
 ({"gpu_c":None,"gpu_probe_error":True},"sensor_unreadable:gpu_c"),({"cpu_c":float("nan")},"sensor_unreadable:cpu_c"),({"cpu_c":-5},"sensor_unreadable:cpu_c"),
])
def test_pause(o,k):
 r=SG.evaluate_spawn_gate({**OK,**o})
 assert r["status"]=="PAUSE" and r["max_concurrent"]==0 and r["stagger_s"]==60
 assert any(k in x for x in r["reasons"])
def test_require_gpu():
 r=SG.evaluate_spawn_gate({**OK,"gpu_c":None},require_gpu=True)
 assert r["status"]=="PAUSE"
 assert "sensor_unreadable:gpu_c" in r["reasons"]
 assert SG.main(["--ok-max","0"])==2
@pytest.mark.parametrize("o,k",[
 ({"cpu_c":76},"cpu_c"),({"gpu_c":72},"gpu_c"),({"loadavg_1m":4},"loadavg_1m"),
 ({"mem_avail_gib":9.9},"mem_avail_gib"),({"disk_free_gib":29.9},"disk_free_gib"),
 ({"platform_profile":"performance"},"platform_profile=performance"),({"custom_fan_curve":False},"custom_fan_curve=inactive"),
])
def test_throttle(o,k):
 r=SG.evaluate_spawn_gate({**OK,**o})
 assert r["status"]=="THROTTLE" and r["max_concurrent"]==1 and r["stagger_s"]==60
 assert any(k in x for x in r["reasons"])
def test_ok_and_advisory():
 q=SG.evaluate_spawn_gate(OK,ok_max=3)
 assert q["status"]=="OK" and q["max_concurrent"]==3 and q["stagger_s"]==30
 assert q["reasons"]==[]
 b=SG.evaluate_spawn_gate({**OK,"platform_profile":"balanced"})
 assert b["status"]=="OK"
 assert b["reasons"]==["advisory:platform_profile=balanced"]
def test_non_linux(monkeypatch):
 monkeypatch.setattr(SG.sys,"platform","win32")
 monkeypatch.setattr(SG.os,"getloadavg",None,raising=False)
 monkeypatch.setattr(SG.shutil,"which",lambda _:None)
 s=SG.probe_sensors()
 assert s["cpu_c"] is s["gpu_c"] is s["loadavg_1m"] is s["platform_profile"] is None
 assert SG.evaluate_spawn_gate(s)["status"]=="PAUSE"
def test_cli_and_mutex(capsys):
 for o,ec in[({},0),({"cpu_c":77},1),({"cpu_c":None},2)]:
  with mock.patch.object(SG,"probe_sensors",return_value={**OK,**o}):
   assert SG.main(["--ok-max","2"])==ec
  d=json.loads(capsys.readouterr().out)
  assert set(d)=={"status","max_concurrent","cloud_max_concurrent","stagger_s","heavy_build_mutex","reasons","sensors"}
  assert d["heavy_build_mutex"]["max_slots"]==1 and d["heavy_build_mutex"]["nice"]==12
  assert d["heavy_build_mutex"]["ionice_class"]==3
 with _TDP() as td:
  lp=td/"b.lock"
  with SG.heavy_build_mutex(lp) as g:
   assert g==lp
   assert lp.exists()
  assert SG.main(["--lock-path",str(lp),"--exec","--",sys.executable,"-c","raise SystemExit(7)"])==7
def test_dl_xdg_and_exec_ionice(monkeypatch):
 import os,stat,tempfile
 with _TDP() as td:
  xdg=td/"run";xdg.mkdir(mode=0o700);os.chmod(xdg,0o700)
  monkeypatch.setattr(SG.os,"name","posix")
  monkeypatch.setenv("XDG_RUNTIME_DIR",str(xdg))
  expected=str(xdg/"ce-heavy-build.lock")
  assert SG._dl()==expected
  ev=SG.evaluate_spawn_gate(OK)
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
  assert SG.main(["--lock-path",str(lp),"--exec","--","echo","ok"])==0
  assert SG.main(["--lock-path",str(lp),"--exec","--","/usr/bin/ionice","-c","2","echo","ok"])==0
  assert seen==[["/usr/bin/ionice","-c","3","echo","ok"],["/usr/bin/ionice","-c","2","echo","ok"]]
  monkeypatch.setattr(SG.S,"run",mock.Mock(side_effect=SG.S.SubprocessError("boom")))
  assert SG.main(["--lock-path",str(lp),"--exec","--","echo","fail"])==126
def test_1388_lock_path_helper_legacy_warn_and_perf_boost0(capsys):
 for fl in("--lock-path","--print-lock-path"):
  assert SG.main([fl])==0 and capsys.readouterr().out.strip()==SG._dl()
 assert SG.main(["--lock-path","--exec","--","echo","hi"])==2
 assert SG.main(["--exec","--lock-path","--","echo","hi"])==2
 ok_p=SG.evaluate_spawn_gate({**OK,"platform_profile":"performance","cpu_boost":False,"custom_fan_curve":True,"legacy_tmp_lock":True})
 assert ok_p["status"]=="OK"
 assert any("boost=0" in r for r in ok_p["reasons"]) and any("legacy_lock_present=/tmp/ce-heavy-build.lock" in r for r in ok_p["reasons"])
 for bad in({"cpu_boost":True},{"custom_fan_curve":False},{"cpu_c":77},{"gpu_c":73},{"loadavg_1m":4.5},{"mem_avail_gib":9.5}):
  assert SG.evaluate_spawn_gate({**OK,"platform_profile":"performance","cpu_boost":False,"custom_fan_curve":True,**bad})["status"]=="THROTTLE"
 assert SG.evaluate_spawn_gate({**OK,"platform_profile":"performance","cpu_boost":False,"custom_fan_curve":True,"cpu_c":84})["status"]=="PAUSE"
def test_1455_firmware_auto_fans_and_rpm_probe(monkeypatch):
 with _TDP() as td:
  a=td/"hwmon5";c=td/"hwmon6";a.mkdir();c.mkdir()
  (a/"fan1_input").write_text("7000\n");(a/"fan2_input").write_text("4900\n")
  (a/"pwm1_enable").write_text("2\n");(a/"pwm2_enable").write_text("2\n")
  (c/"pwm1_enable").write_text("2\n");(c/"pwm2_enable").write_text("2\n")
  monkeypatch.setattr(SG,"_H",str(td/"hwmon*")+"/")
  assert SG._fn() is False and SG._fr()==7000 and SG._fa(7000,66.0) is True
  (a/"fan1_input").write_text("0\n");(a/"fan2_input").write_text("0\n")
  assert SG._fr()==0 and SG._fa(0,52.0) is True and SG._fa(0,60.0) is False and SG._fa(0,68.0) is False
  assert SG._fa(None,52.0) is False
  (c/"pwm1_enable").write_text("3\n")
  assert SG._fa(4900,55.0) is False
 perf_auto={**OK,"platform_profile":"performance","cpu_boost":False,"custom_fan_curve":False,"firmware_auto_fans":True,"fan_rpm":4900,"cpu_c":66.0}
 r_ok=SG.evaluate_spawn_gate(perf_auto)
 assert r_ok["status"]=="OK" and r_ok["max_concurrent"]==4 and r_ok["cloud_max_concurrent"]==4
 assert any("firmware_auto_fans=active" in x for x in r_ok["reasons"])
 assert not any("custom_fan_curve=inactive" in x for x in r_ok["reasons"])
 r_idle=SG.evaluate_spawn_gate({**perf_auto,"fan_rpm":0,"cpu_c":52.0})
 assert r_idle["status"]=="OK" and r_idle["max_concurrent"]==4
 r_quiet=SG.evaluate_spawn_gate({**OK,"custom_fan_curve":False,"firmware_auto_fans":True,"fan_rpm":3200})
 assert r_quiet["status"]=="OK" and "advisory:firmware_auto_fans=active" in r_quiet["reasons"]
 for hot in({"fan_rpm":0,"cpu_c":60.0},{"fan_rpm":0,"cpu_c":68.0},{"custom_fan_curve":True,"fan_rpm":0,"cpu_c":65.0}):
  r_hot=SG.evaluate_spawn_gate({**perf_auto,**hot})
  assert r_hot["status"]=="PAUSE" and r_hot["max_concurrent"]==0 and r_hot["cloud_max_concurrent"]==0
  assert any("fans_stopped_hot" in x for x in r_hot["reasons"])
 r_unr=SG.evaluate_spawn_gate({**perf_auto,"fan_rpm":None})
 assert r_unr["status"]=="THROTTLE" and r_unr["max_concurrent"]==1
 r_boost=SG.evaluate_spawn_gate({**perf_auto,"cpu_boost":True})
 assert r_boost["status"]=="THROTTLE" and "platform_profile=performance" in r_boost["reasons"]
def test_1455_cloud_max_concurrent_and_cli_flag(capsys):
 ext={**OK,"loadavg_1m":12.5}
 r_ext=SG.evaluate_spawn_gate(ext,ok_max=4)
 assert r_ext["status"]=="PAUSE" and r_ext["max_concurrent"]==0 and r_ext["cloud_max_concurrent"]==4
 assert any("cloud_agents_allowed(loadavg_only" in x for x in r_ext["reasons"])
 r_warm=SG.evaluate_spawn_gate({**ext,"cpu_c":77.0,"gpu_c":73.0,"mem_avail_gib":9.0,"disk_free_gib":35.0},ok_max=4)
 assert r_warm["status"]=="PAUSE" and r_warm["max_concurrent"]==0 and r_warm["cloud_max_concurrent"]==2
 r_th_only=SG.evaluate_spawn_gate({**OK,"cpu_c":77.0},ok_max=4)
 assert r_th_only["status"]=="THROTTLE" and r_th_only["max_concurrent"]==1 and r_th_only["cloud_max_concurrent"]==1
 assert not any("cloud_agents_allowed" in x for x in r_th_only["reasons"])
 for hard in(
  {"cpu_c":84.0},{"gpu_c":80.0},{"mem_avail_gib":5.9},{"disk_free_gib":14.9},
  {"loadavg_1m":None},{"cpu_c":None},{"fan_rpm":0,"cpu_c":65.0},
  {**ext,"cpu_c":80.0},{**ext,"gpu_c":76.0},{**ext,"mem_avail_gib":7.9},{**ext,"disk_free_gib":29.9},
  {**ext,"custom_fan_curve":False},{**ext,"platform_profile":"performance","cpu_boost":True},
 ):
  rh=SG.evaluate_spawn_gate({**OK,**hard},ok_max=4)
  assert rh["cloud_max_concurrent"]==0,hard
 for sens,args,ec,exp_cmc in[
  (ext,["--ok-max","4"],2,4),
  (ext,["--ok-max","4","--cloud-agents"],0,4),
  ({**ext,"cpu_c":77.0},["--ok-max","4","--cloud-agents"],1,2),
  ({**OK,"cpu_c":84.0},["--ok-max","4","--cloud-agents"],2,0),
  ({**OK,"mem_avail_gib":5.5},["--ok-max","4","--cloud-agents"],2,0),
  ({**OK,"fan_rpm":0,"cpu_c":65.0},["--ok-max","4","--cloud-agents"],2,0),
 ]:
  with mock.patch.object(SG,"probe_sensors",return_value=sens):
   assert SG.main(args)==ec
  d=json.loads(capsys.readouterr().out)
  assert d["cloud_max_concurrent"]==exp_cmc
def test_1455_real_e2e_subprocess_and_flock_serialization():
 import subprocess,time
 tool=str(HARNESS/"tool.py")
 hp=subprocess.run([sys.executable,tool,"spawn-gate","--help"],capture_output=True,text=True,timeout=15,check=False)
 assert hp.returncode==0 and "--cloud-agents" in hp.stdout
 with _TDP() as td:
  lp=td/"e2e.lock";log=td/"events.log"
  worker="import pathlib,sys,time;p=pathlib.Path(sys.argv[1]);w=sys.argv[2]\nwith p.open('a') as f:f.write(f'{w}:start:{time.monotonic():.6f}\\n')\ntime.sleep(0.25)\nwith p.open('a') as f:f.write(f'{w}:end:{time.monotonic():.6f}\\n')\n"
  p1=subprocess.Popen([sys.executable,tool,"spawn-gate","--lock-path",str(lp),"--exec","--",sys.executable,"-c",worker,str(log),"w1"])
  p2=subprocess.Popen([sys.executable,tool,"spawn-gate","--lock-path",str(lp),"--exec","--",sys.executable,"-c",worker,str(log),"w2"])
  assert p1.wait(timeout=15)==0 and p2.wait(timeout=15)==0
  evs=[ln.split(":")[:2]for ln in log.read_text().splitlines()if ln.strip()]
  assert len(evs)==4 and evs[0][1]=="start" and evs[1]==[evs[0][0],"end"] and evs[2][1]=="start" and evs[3]==[evs[2][0],"end"] and evs[0][0]!=evs[2][0]
