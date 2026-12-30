"""Fail-closed tests for tool.py spawn-gate (#1363)."""
import json,sys
from unittest import mock
import pytest
from tests.support import HARNESS,_TDP,load_path_mod
SG=load_path_mod(HARNESS/"runtime"/"spawn_gate.py","spawn_gate_1363");EV=SG.evaluate_spawn_gate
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
 assert r["status"]=="PAUSE" and r["max_concurrent"]==0 and r["stagger_s"]==60
 assert any(k in x for x in r["reasons"])
def test_require_gpu():
 r=EV({**OK,"gpu_c":None},require_gpu=True)
 assert r["status"]=="PAUSE"
 assert "sensor_unreadable:gpu_c" in r["reasons"]
 assert SG.main(["--ok-max","0"])==2
@pytest.mark.parametrize("o,k",[
 ({"cpu_c":76},"cpu_c"),({"gpu_c":72},"gpu_c"),({"loadavg_1m":4},"loadavg_1m"),
 ({"mem_avail_gib":9.9},"mem_avail_gib"),({"disk_free_gib":29.9},"disk_free_gib"),
 ({"platform_profile":"performance"},"platform_profile=performance"),({"custom_fan_curve":False},"custom_fan_curve=inactive"),
])
def test_throttle(o,k):
 r=EV({**OK,**o})
 assert r["status"]=="THROTTLE" and r["max_concurrent"]==1 and r["stagger_s"]==60
 assert any(k in x for x in r["reasons"])
def test_ok_and_advisory():
 q=EV(OK,ok_max=3)
 assert q["status"]=="OK" and q["max_concurrent"]==3 and q["stagger_s"]==30
 assert q["reasons"]==[]
 b=EV({**OK,"platform_profile":"balanced"})
 assert b["status"]=="OK"
 assert b["reasons"]==["advisory:platform_profile=balanced"]
def test_non_linux(monkeypatch):
 monkeypatch.setattr(SG.sys,"platform","win32")
 monkeypatch.setattr(SG.os,"getloadavg",None,raising=False)
 monkeypatch.setattr(SG.shutil,"which",lambda _:None)
 s=SG.probe_sensors()
 assert s["cpu_c"] is s["gpu_c"] is s["loadavg_1m"] is s["platform_profile"] is None
 assert EV(s)["status"]=="PAUSE"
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
 ok_p=EV({**OK,"platform_profile":"performance","cpu_boost":False,"custom_fan_curve":True,"legacy_tmp_lock":True})
 assert ok_p["status"]=="OK"
 assert any("boost=0" in r for r in ok_p["reasons"]) and any("legacy_lock_present=/tmp/ce-heavy-build.lock" in r for r in ok_p["reasons"])
 for bad in({"cpu_boost":True},{"custom_fan_curve":False},{"cpu_c":77},{"gpu_c":73},{"loadavg_1m":4.5},{"mem_avail_gib":9.5}):
  assert EV({**OK,"platform_profile":"performance","cpu_boost":False,"custom_fan_curve":True,**bad})["status"]=="THROTTLE"
 assert EV({**OK,"platform_profile":"performance","cpu_boost":False,"custom_fan_curve":True,"cpu_c":84})["status"]=="PAUSE"
def test_1455_firmware_auto_fans_and_rpm_probe(monkeypatch):
 with _TDP() as td:
  a,c=td/"hwmon5",td/"hwmon6";a.mkdir();c.mkdir()
  for f,v in((a/"fan1_input","7000"),(a/"fan2_input","4900"),(a/"pwm1_enable","2"),(a/"pwm2_enable","2"),(c/"pwm1_enable","2"),(c/"pwm2_enable","2")):f.write_text(v+"\n")
  monkeypatch.setattr(SG,"_H",str(td/"hwmon*")+"/")
  assert SG._fn()is False and SG._fr()==7000 and SG._fa(7000,66)is True
  (a/"fan1_input").write_text("0\n");(a/"fan2_input").write_text("0\n")
  assert SG._fr()==0 and SG._fa(0,52)is True and SG._fa(0,60)is False and SG._fa(0,68)is False
  assert SG._fa(None,52)is False
  (c/"pwm1_enable").write_text("3\n")
  assert SG._fa(4900,55)is False
 pa={**OK,"platform_profile":"performance","cpu_boost":False,"custom_fan_curve":False,"firmware_auto_fans":True,"fan_rpm":4900,"cpu_c":66.0}
 r=EV(pa)
 assert r["status"]=="OK"and r["max_concurrent"]==4==r["cloud_max_concurrent"]
 assert any("firmware_auto_fans=active"in x for x in r["reasons"])
 assert not any("custom_fan_curve=inactive"in x for x in r["reasons"])
 assert EV({**pa,"fan_rpm":0,"cpu_c":52.0})["status"]=="OK"
 rq=EV({**OK,"custom_fan_curve":False,"firmware_auto_fans":True,"fan_rpm":3200})
 assert rq["status"]=="OK"and"advisory:firmware_auto_fans=active"in rq["reasons"]
 for hot in({"fan_rpm":0,"cpu_c":60},{"fan_rpm":0,"cpu_c":68},{"custom_fan_curve":True,"fan_rpm":0,"cpu_c":65}):
  rh=EV({**pa,**hot})
  assert rh["status"]=="PAUSE"and rh["max_concurrent"]==0==rh["cloud_max_concurrent"]
  assert any("fans_stopped_hot"in x for x in rh["reasons"])
 assert EV({**pa,"fan_rpm":None})["status"]=="THROTTLE"
 assert EV({**pa,"cpu_boost":True})["status"]=="THROTTLE"
def test_1455_cloud_and_e2e_flock(capsys):
 import subprocess
 ext={**OK,"loadavg_1m":12.5};re_=EV(ext,ok_max=4)
 assert re_["status"]=="PAUSE"and re_["max_concurrent"]==0 and re_["cloud_max_concurrent"]==4
 assert any("loadavg_only"in x for x in re_["reasons"])
 rw=EV({**ext,"cpu_c":77,"gpu_c":73,"mem_avail_gib":9,"disk_free_gib":35},ok_max=4)
 assert rw["status"]=="PAUSE"and rw["max_concurrent"]==0 and rw["cloud_max_concurrent"]==2
 rt=EV({**OK,"cpu_c":77},ok_max=4)
 assert rt["status"]=="THROTTLE"and rt["max_concurrent"]==1==rt["cloud_max_concurrent"]
 assert not any("cloud_agents_allowed"in x for x in rt["reasons"])
 for h in({"cpu_c":84},{"gpu_c":80},{"mem_avail_gib":5.9},{"disk_free_gib":14.9},{"loadavg_1m":None},{"cpu_c":None},{"fan_rpm":0,"cpu_c":65},{**ext,"cpu_c":80},{**ext,"gpu_c":76},{**ext,"mem_avail_gib":7.9},{**ext,"disk_free_gib":29.9},{**ext,"custom_fan_curve":False},{**ext,"platform_profile":"performance","cpu_boost":True}):
  assert EV({**OK,**h},ok_max=4)["cloud_max_concurrent"]==0,h
 for s,ag,ec,cm in((ext,["--ok-max","4"],2,4),(ext,["--ok-max","4","--cloud-agents"],0,4),({**ext,"cpu_c":77},["--ok-max","4","--cloud-agents"],1,2),({**OK,"cpu_c":84},["--ok-max","4","--cloud-agents"],2,0),({**OK,"mem_avail_gib":5.5},["--ok-max","4","--cloud-agents"],2,0),({**OK,"fan_rpm":0,"cpu_c":65},["--ok-max","4","--cloud-agents"],2,0)):
  with mock.patch.object(SG,"probe_sensors",return_value=s):assert SG.main(ag)==ec
  assert json.loads(capsys.readouterr().out)["cloud_max_concurrent"]==cm
 tl=str(HARNESS/"tool.py")
 hp=subprocess.run([sys.executable,tl,"spawn-gate","--help"],capture_output=True,text=True,timeout=15,check=False)
 assert hp.returncode==0 and"--cloud-agents"in hp.stdout
 with _TDP() as td:
  lp,lg=td/"e.lock",td/"e.log"
  w1="import pathlib,sys;p=pathlib.Path(sys.argv[1]);p.open('a').write('a:s\\n');print('go',flush=True);sys.stdin.read();p.open('a').write('a:e\\n')"
  w2="import pathlib,sys;p=pathlib.Path(sys.argv[1]);p.open('a').write('b:s\\n');p.open('a').write('b:e\\n')"
  p1=subprocess.Popen([sys.executable,tl,"spawn-gate","--lock-path",str(lp),"--exec","--",sys.executable,"-c",w1,str(lg)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
  assert p1.stdout.readline().strip()=="go"
  p2=subprocess.Popen([sys.executable,tl,"spawn-gate","--lock-path",str(lp),"--exec","--",sys.executable,"-c",w2,str(lg)])
  p1.stdin.close()
  assert p1.wait(timeout=15)==0 and p2.wait(timeout=15)==0
  assert lg.read_text().splitlines()==["a:s","a:e","b:s","b:e"]
