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
  assert set(d)=={"status","max_concurrent","stagger_s","heavy_build_mutex","reasons","sensors"}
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
