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
def probe_sensors(path=None):
 l=sys.platform.startswith("linux");g,e=_gp();r=_rd("/sys/firmware/acpi/platform_profile")if l else None
 ld=getattr(os,"getloadavg",None);leg=os.name!="nt"and _dl()!="/tmp/ce-heavy-build.lock"and P("/tmp/ce-heavy-build.lock").exists()
 return dict(cpu_c=_cp()if l else None,gpu_c=g,gpu_probe_error=e,loadavg_1m=_t(lambda:float(ld()[0]))if callable(ld)else None,mem_avail_gib=_mm(),disk_free_gib=_t(lambda:shutil.disk_usage("."if path is None else str(path)).free/_G),platform_profile=r.lower()if r else None,custom_fan_curve=_fn()if l else None,cpu_boost=_cb()if l else None,legacy_tmp_lock=leg)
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
def main(argv=None):
 raw=list(sys.argv[1:]if argv is None else argv);cmd=[]
 if"--"in raw:i=raw.index("--");raw,cmd=raw[:i],raw[i+1:]
 o={"--ok-max":"4","--path":None,"--lock-path":None};rg=ex=False;i=0
 while i<len(raw):
  x=raw[i]
  if x in("-h","--help"):print("usage: spawn-gate [--ok-max N] [--path P] [--require-gpu] [--lock-path [L]] [--print-lock-path] [--exec -- CMD]");return 0
  if x=="--print-lock-path"or(x=="--lock-path"and not ex and not cmd and i+1>=len(raw)):print(_dl());return 0
  if x=="--require-gpu":rg=True
  elif x=="--exec":ex=True
  elif x in o and i+1<len(raw)and not raw[i+1].startswith("-"):i+=1;o[x]=raw[i]
  else:print(f"bad arg: {x}",file=sys.stderr);return 2
  i+=1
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
