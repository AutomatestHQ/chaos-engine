import contextlib as C,errno,glob,json,math,os,re,shutil,stat,subprocess as S,sys,tempfile as T,time
from pathlib import Path as P
_H="/sys/class/hwmon/hwmon*/";_G=1<<30;_E=(OSError,S.SubprocessError,ValueError)
def _ok_dir(p):
 try:st=os.lstat(p);return stat.S_ISDIR(st.st_mode)and st.st_uid==os.getuid()and(st.st_mode&0o077)==0
 except OSError:return False
def _dl():
 if os.name=="nt":return str(P(T.gettempdir())/"ce-heavy-build.lock")
 x=os.environ.get("XDG_RUNTIME_DIR","").strip()
 if x and P(x).is_absolute() and _ok_dir(x):return str(P(x)/"ce-heavy-build.lock")
 return str(P(T.gettempdir())/f"ce-heavy-build-{os.getuid()}"/"ce-heavy-build.lock")
def _n(v):return float(v)if type(v)in(int,float)and math.isfinite(v)and v>=0 else None
def _t(f,e=OSError):
 try:return f()
 except e:return None
_rd=lambda p:_t(lambda:P(p).read_text(encoding="utf-8",errors="replace").strip())
_gv=lambda p:[v for f in glob.glob(p)if(v:=_rd(f))]
_sp=lambda c:S.run(c,capture_output=True,text=True,timeout=5,check=False)
def _cp():
 vs=[c for x in _gv("/sys/class/thermal/thermal_zone*/temp")+_gv(_H+"temp*_input")if(c:=_t(lambda:float(x),ValueError))is not None and 0<(c:=c/1e3 if c>200 else c)<150]
 return max(vs)if vs else None
def _gp():
 if not(sm:=shutil.which("nvidia-smi")):return None,False
 def r():
  o=_sp([sm,"--query-gpu=temperature.gpu","--format=csv,noheader,nounits"])
  vs=[float(x)for x in o.stdout.splitlines()if x.strip()and 0<float(x)<150]if o.returncode==0 else[]
  return(max(vs),False)if vs else(None,True)
 return _t(r,_E)or(None,True)
def _mm():
 if sys.platform.startswith("linux"):return int(m[1])/1048576 if(m:=re.search(r"^MemAvailable:\s+(\d+)\s*kB",_rd("/proc/meminfo")or"",re.M))else None
 if os.name=="nt":
  def w():
   import ctypes as c
   class M(c.Structure):_fields_=[("l",c.c_ulong),("d",c.c_ulong)]+[(k,c.c_ulonglong)for k in"abcefgz"]
   m=M(l=c.sizeof(M));return m.b/_G if c.windll.kernel32.GlobalMemoryStatusEx(c.byref(m))else None
  return _t(w,Exception)
 if sys.platform=="darwin":
  def d():
   o=_sp(["vm_stat"]).stdout;m=re.search(r"page size of (\d+)",o)
   return sum(int(x[1])for k in("free","inactive","speculative")if(x:=re.search(rf"Pages {k}:\s+(\d+)\.",o)))*(int(m[1])if m else 4096)/_G or None
  return _t(d,_E)
def _fn():
 if pw:=_gv(_H+"pwm*_enable"):return any(v in("0","1")for v in pw)
 if bs:=_gv("/sys/devices/platform/*/fan_boost_mode"):return any(v=="1"for v in bs)
def _cb():
 if(v:=_rd("/sys/devices/system/cpu/cpufreq/boost"))in("0","1"):return v=="1"
 if(v:=_rd("/sys/devices/system/cpu/intel_pstate/no_turbo"))in("0","1"):return v=="0"
def _rw():
 if not sys.platform.startswith("linux"):return None
 def r():
  c=0
  for p in glob.glob("/proc/[0-9]*/cmdline"):
   try:
    parts=P(p).read_bytes().split(b"\0")
    if not parts or not parts[0]:continue
    exe=parts[0].rsplit(b"/",1)[-1]
    if exe==b"Runner.Worker"or(exe in(b"dotnet",b"dotnet.exe")and any(a.rsplit(b"/",1)[-1]==b"Runner.Worker.dll"for a in parts[1:])):c+=1
   except OSError:continue
  return c
 return _t(r,OSError)
def _parse_sz_gib(raw):
 m=re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?i?B)\b",str(raw or""),re.I)
 if not m:return None
 v,u=float(m.group(1)),m.group(2).lower()
 mult={"b":1/_G,"kb":1e3/_G,"kib":1024/_G,"mb":1e6/_G,"mib":1048576/_G,"gb":1e9/_G,"gib":1.0,"tb":1e12/_G,"tib":1024.0}.get(u)
 return round(v*mult,2)if mult is not None else None
def _dc():
 if os.environ.get("CHAOS_ENGINE_SPAWN_GATE_DOCKER","").strip()=="0"or not(dk:=shutil.which("docker")):return None
 def r():
  o=S.run([dk,"system","df","--format","{{json .}}"],stdin=S.DEVNULL,capture_output=True,text=True,timeout=2,check=False)
  if o.returncode!=0:return None
  for ln in o.stdout.splitlines():
   if not ln.strip():continue
   row=json.loads(ln)
   if isinstance(row,dict)and"build" in str(row.get("Type","")).lower():
    return _parse_sz_gib(row.get("Reclaimable"))
  return None
 return _t(r,(*_E,json.JSONDecodeError))
def _ih():
 def r():
  sd=os.environ.get("CHAOS_ENGINE_STATE_DIR","").strip()
  if sd:base=P(sd).expanduser()
  else:
   hm=os.environ.get("CHAOS_ENGINE_USER_HOME","").strip()
   h=P(hm).expanduser()if hm else P.home()
   if os.name=="nt":
    la=os.environ.get("LOCALAPPDATA","").strip()
    base=(P(la).expanduser()if la else h/"AppData"/"Local")/"chaos-engine"/"state"
   elif sys.platform=="darwin":
    base=h/"Library"/"Application Support"/"chaos-engine"/"state"
   else:
    xdg=os.environ.get("XDG_STATE_HOME","").strip()
    base=(P(xdg).expanduser()if xdg else h/".local"/"state")/"chaos-engine"
  f=base/"identity-health.jsonl"
  st=os.lstat(f)
  return round(st.st_size/1048576,2)if stat.S_ISREG(st.st_mode)else None
 return _t(r,OSError)
def probe_sensors(path=None):
 l=sys.platform.startswith("linux");g,e=_gp();r=_rd("/sys/firmware/acpi/platform_profile")if l else None
 ld=getattr(os,"getloadavg",None);leg=os.name!="nt"and _dl()!="/tmp/ce-heavy-build.lock"and P("/tmp/ce-heavy-build.lock").exists()
 return dict(cpu_c=_cp()if l else None,gpu_c=g,gpu_probe_error=e,loadavg_1m=_t(lambda:float(ld()[0]))if callable(ld)else None,mem_avail_gib=_mm(),disk_free_gib=_t(lambda:shutil.disk_usage("."if path is None else str(path)).free/_G),platform_profile=r.lower()if r else None,custom_fan_curve=_fn()if l else None,cpu_boost=_cb()if l else None,legacy_tmp_lock=leg,runner_worker_count=_rw(),docker_cache_reclaimable_gib=_dc(),identity_health_mb=_ih())
def evaluate_spawn_gate(sensors=None,*,ok_max=4,require_gpu=False,lock_path=None):
 s=probe_sensors()if sensors is None else sensors;p,t,a=[],[],[]
 for k,h,x,y in(("cpu_c",1,84,76),("gpu_c",1,80,72),("loadavg_1m",1,7,4),("mem_avail_gib",0,6,10),("disk_free_gib",0,15,30)):
  v=_n(s.get(k))
  if v is None:
   if k!="gpu_c"or require_gpu or s.get("gpu_probe_error"):p.append(f"sensor_unreadable:{k}")
  else:
   for lim,dst in((x,p),(y,t)):
    if(v>=lim if h else v<lim):dst.append(f"{k}={v:.1f}{'>='if h else'<'}{lim}");break
 r=str(s.get("platform_profile")or"").lower()
 if r=="performance":
  if s.get("cpu_boost")is False and s.get("custom_fan_curve")is True:a.append("advisory:platform_profile=performance(boost=0,custom_fan_curve=active)")
  else:t.append("platform_profile=performance")
 elif r=="balanced":a.append("advisory:platform_profile=balanced")
 if s.get("custom_fan_curve")is False:t.append("custom_fan_curve=inactive")
 st,mc,sg=("PAUSE",0,60)if p else("THROTTLE",1,60)if t else("OK",max(0,int(ok_max)),30);lp=str(lock_path or _dl())
 if s.get("legacy_tmp_lock")is True and lp!="/tmp/ce-heavy-build.lock":a.append("advisory:legacy_lock_present=/tmp/ce-heavy-build.lock")
 if(rwc:=_n(s.get("runner_worker_count")))is not None and rwc>=1:a.append(f"advisory:runner_worker_count={int(rwc)}(ci_contention)")
 if(dc:=_n(s.get("docker_cache_reclaimable_gib")))is not None and dc>=20.0:a.append(f"advisory:docker_buildkit_cache_reclaimable_gib={dc:.1f}>=20")
 if(ih:=_n(s.get("identity_health_mb")))is not None and ih>250.0:a.append(f"advisory:identity_health_mb={ih:.1f}>250")
 return dict(status=st,max_concurrent=mc,stagger_s=sg,heavy_build_mutex=dict(lock_path=lp,max_slots=1,nice=12,ionice_class=3,posix_prefix=["flock","-x",lp,"nice","-n","12","ionice","-c","3"]),reasons=p+t+a,sensors=dict(s))
@C.contextmanager
def heavy_build_mutex(lock_path=None):
 p=P(lock_path or _dl());nt=os.name=="nt"
 if nt:p.parent.mkdir(parents=True,exist_ok=True)
 elif lock_path is None or p.parent==P(T.gettempdir())/f"ce-heavy-build-{os.getuid()}":
  os.makedirs(p.parent,mode=0o700,exist_ok=True)
  if not _ok_dir(p.parent):raise PermissionError(f"unsafe lock dir: {p.parent}")
 else:p.parent.mkdir(parents=True,exist_ok=True)
 fd=os.open(str(p),os.O_CREAT|os.O_RDWR|(0 if nt else getattr(os,"O_NOFOLLOW",0)),0o600)
 with os.fdopen(fd,"a+b")as f:
  if nt:
   import msvcrt as m;f.seek(0,2);f.tell()or(f.write(b"\0"),f.flush())
   while True:
    f.seek(0)
    try:m.locking(f.fileno(),m.LK_NBLCK,1);break
    except OSError as e:
     if e.errno not in(errno.EACCES,errno.EDEADLK,13,36)and getattr(e,"winerror",None)!=33:raise
     time.sleep(0.1)
  else:import fcntl as m;m.flock(f.fileno(),m.LOCK_EX)
  try:yield p
  finally:
   with C.suppress(OSError):
    if nt:f.seek(0);m.locking(f.fileno(),m.LK_UNLCK,1)
    else:m.flock(f.fileno(),m.LOCK_UN)
_GENERIC_LOCAL_ENVS=(("ollama","ollama","ollama.service"),("llama-server","llama-server",None),("vllm","vllm",None),("opencode","opencode",None))
_VALID_ENV_DECISIONS=frozenset({"use","leave","disable","ask_each_time"})
_VALID_ENV_SCOPES=frozenset({"one_off","standing"})
def _proc_table():
 if not sys.platform.startswith("linux"):return []
 rows=[]
 for p in glob.glob("/proc/[0-9]*/cmdline"):
  try:
   raw=P(p).read_bytes().replace(b"\0",b" ").decode("utf-8",errors="replace").strip()
   if not raw:continue
   st=_rd(str(P(p).parent/"status"))or""
   rm=re.search(r"^VmRSS:\s+(\d+)\s+kB",st,re.M)
   rows.append(dict(cmdline=raw,ram_mb=round(int(rm[1])/1024,1)if rm else 0.0))
  except OSError:continue
 return rows
def _unit_state(unit):
 if not unit or not(sc:=shutil.which("systemctl")):return None,None
 def q(sub):
  o=_sp([sc,sub,unit])
  return o.stdout.strip()if o.returncode in(0,1,3,4)else None
 act=q("is-active");en=q("is-enabled")
 return(act=="active"if act else None),(en in("enabled","enabled-runtime","static")if en else None)
def discover_local_coding_envs(fixture_rows=None,*,policy=None,sensors=None):
 """Read-only discovery of generic local coding environments & alignment policy (#1450)."""
 s=probe_sensors()if sensors is None else sensors
 gate=evaluate_spawn_gate(s)
 envs=[]
 if fixture_rows is not None:
  for row in fixture_rows:
   if not isinstance(row,dict)or not row.get("name"):continue
   nm=str(row["name"]).strip()
   envs.append(dict(name=nm,installed=bool(row.get("installed",True)),running=bool(row.get("running",False)),boot_enabled=row.get("boot_enabled"),ram_mb=_n(row.get("ram_mb"))or 0.0,vram_mb=_n(row.get("vram_mb"))or 0.0,rollback_hint=str(row.get("rollback_hint")or f"restore prior state for {nm}")))
 else:
  procs=_proc_table()
  for name,bin_name,unit in _GENERIC_LOCAL_ENVS:
   inst=bool(shutil.which(bin_name))
   matched=[r for r in procs if re.search(rf"(?:^|[ /]){re.escape(bin_name)}(?:\s|$)",r["cmdline"])]
   u_act,u_en=_unit_state(unit)
   running=bool(matched)or bool(u_act)
   ram=round(sum(r["ram_mb"]for r in matched),1)
   if inst or running or u_en:
    hint=f"systemctl {'start' if running else 'stop'} {unit}"if unit else f"restore prior state for {name}"
    envs.append(dict(name=name,installed=inst,running=running,boot_enabled=u_en,ram_mb=ram,vram_mb=0.0,rollback_hint=hint))
 pol=policy if isinstance(policy,dict)else{}
 dec=str(pol.get("decision")or"").strip().casefold()
 scp=str(pol.get("scope")or"").strip().casefold()
 valid=dec in _VALID_ENV_DECISIONS and scp in _VALID_ENV_SCOPES and dec!="ask_each_time"
 need_align=bool(envs)and not valid
 eff_dec=dec if valid else"ask_each_time"
 eff_scp=scp if valid else"one_off"
 eff_mut=str(pol.get("allowed_mutations")or("none"if eff_dec in("leave","ask_each_time")else"start_stop_once"))
 eff_rb=str(pol.get("rollback_path")or("; ".join(e["rollback_hint"]for e in envs)if envs else"none"))
 prompt=(f"Local coding environments detected ({', '.join(e['name']for e in envs)}). Align decision (use|leave|disable|ask_each_time) and scope (one_off|standing) before any start/stop/boot change."if need_align else"")
 return dict(environments=envs,alignment_required=need_align,alignment_prompt=prompt,decision_options=["use","leave","disable","ask_each_time"],scope_options=["one_off","standing"],local_coding_env_policy=dict(decision=eff_dec,scope=eff_scp,allowed_mutations=eff_mut,rollback_path=eff_rb,headroom_gate=f"tool.py spawn-gate ({gate['status']}, max_concurrent={gate['max_concurrent']})"),safety_gates=dict(gpu_ram_headroom_gate="tool.py spawn-gate",headroom_status=gate["status"],single_stop_start_budget_per_session=1,post_change_health_check_required=True,boot_mutation_requires_alignment=True,rollback_command_required=True))
def main(argv=None):
 raw=list(sys.argv[1:]if argv is None else argv);cmd=[]
 if"--"in raw:i=raw.index("--");raw,cmd=raw[:i],raw[i+1:]
 o={"--ok-max":"4","--path":None,"--lock-path":None,"--envs-fixture":None,"--policy-file":None};rg=ex=de=False;i=0
 while i<len(raw):
  x=raw[i]
  if x in("-h","--help"):print("usage: spawn-gate [--ok-max N] [--path P] [--require-gpu] [--lock-path [L]] [--print-lock-path] [--discover-envs [--envs-fixture F] [--policy-file F]] [--exec -- CMD]");return 0
  if x=="--print-lock-path"or(x=="--lock-path"and not ex and not cmd and i+1>=len(raw)):print(_dl());return 0
  if x=="--require-gpu":rg=True
  elif x=="--exec":ex=True
  elif x=="--discover-envs":de=True
  elif x in o and i+1<len(raw)and not raw[i+1].startswith("-"):i+=1;o[x]=raw[i]
  else:print(f"bad arg: {x}",file=sys.stderr);return 2
  i+=1
 if de:
  try:
   fix=json.loads(P(o["--envs-fixture"]).read_text(encoding="utf-8"))if o["--envs-fixture"]else None
   pol=json.loads(P(o["--policy-file"]).read_text(encoding="utf-8"))if o["--policy-file"]else None
  except(OSError,ValueError)as e:print(f"bad fixture/policy: {e}",file=sys.stderr);return 2
  print(json.dumps(discover_local_coding_envs(fix,policy=pol),sort_keys=True));return 0
 if(om:=_t(lambda:int(o["--ok-max"]),ValueError))is None or om<1:print("bad --ok-max",file=sys.stderr);return 2
 if ex:
  if not cmd:print("missing -- <cmd>",file=sys.stderr);return 2
  io=shutil.which("ionice")if sys.platform.startswith("linux")and P(cmd[0]).name!="ionice"else None
  run_cmd=[io,"-c","3",*cmd]if io else cmd
  def _nice12():
   with C.suppress(OSError):os.nice(12)
  with heavy_build_mutex(o["--lock-path"]):
   try:return S.run(run_cmd,check=False,preexec_fn=_nice12 if hasattr(os,"nice")else None).returncode
   except(OSError,S.SubprocessError)as e:print(f"exec failed: {e}",file=sys.stderr);return 127 if isinstance(e,FileNotFoundError)else 126
 r=evaluate_spawn_gate(probe_sensors(o["--path"]),ok_max=om,require_gpu=rg,lock_path=o["--lock-path"])
 print(json.dumps(r,sort_keys=True));return{"OK":0,"THROTTLE":1,"PAUSE":2}[r["status"]]
if __name__=="__main__":raise SystemExit(main())
