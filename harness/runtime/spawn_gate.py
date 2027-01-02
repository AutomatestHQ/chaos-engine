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
def _fn(pw=None):
 if(pw:=_gv(_H+"pwm*_enable")if pw is None else pw):return any(v in("0","1")for v in pw)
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
  total=0;found=False
  for cand in (base/"identity-health.jsonl",*base.glob("identity-health.*.jsonl.gz")):
   try:st=os.lstat(cand)
   except OSError:continue
   if stat.S_ISREG(st.st_mode):total+=st.st_size;found=True
  return round(total/1048576,2)if found else None
 return _t(r,OSError)
def _fr():
 vs=[int(v)for x in _gv(_H+"fan*_input")if(v:=_t(lambda:float(x),ValueError))is not None and math.isfinite(v)and v>=0]
 return max(vs)if vs else None
def _fa(rpm,cpu,gpu=None,pw=None):
 if not(pw:=_gv(_H+"pwm*_enable")if pw is None else pw):return None
 r,c,g=_n(rpm),_n(cpu),_n(gpu)
 return any(v=="2"for v in pw)and not any(v=="3"for v in pw)and r is not None and(r>0 or(c is not None and c<60 and(gpu is None or(g is not None and g<60))))
def probe_sensors(path=None):
 l=sys.platform.startswith("linux");g,e=_gp();r=_rd("/sys/firmware/acpi/platform_profile")if l else None
 c,fr,pw=(_cp(),_fr(),_gv(_H+"pwm*_enable"))if l else(None,None,None)
 ld=getattr(os,"getloadavg",None);leg=os.name!="nt"and _dl()!="/tmp/ce-heavy-build.lock"and P("/tmp/ce-heavy-build.lock").exists()
 return dict(cpu_c=c,gpu_c=g,gpu_probe_error=e,loadavg_1m=_t(lambda:float(ld()[0]))if callable(ld)else None,mem_avail_gib=_mm(),disk_free_gib=_t(lambda:shutil.disk_usage("."if path is None else str(path)).free/_G),platform_profile=r.lower()if r else None,custom_fan_curve=_fn(pw)if l else None,fan_rpm=fr,firmware_auto_fans=_fa(fr,c,g,pw)if l else None,cpu_boost=_cb()if l else None,legacy_tmp_lock=leg,runner_worker_count=_rw(),docker_cache_reclaimable_gib=_dc(),identity_health_mb=_ih())
def _norm_top_procs(rows,limit=5,*,sort_by="cpu"):
 cap=min(max(1,_t(lambda:int(limit),(TypeError,ValueError))or 5),5);out=[]
 if not isinstance(rows,(list,tuple)):return out
 for r in rows:
  if not isinstance(r,dict):continue
  nm=str(r.get("name")or"").strip();pid=_t(lambda:int(r["pid"]),(KeyError,TypeError,ValueError))
  rss=_n(_t(lambda:float(r.get("rss_mib",0.0)),(TypeError,ValueError)));cpu=_n(_t(lambda:float(r.get("cpu_pct",0.0)),(TypeError,ValueError)))
  if not nm or pid is None or pid<0 or rss is None or cpu is None:continue
  out.append(dict(name=nm,pid=pid,rss_mib=round(rss,1),cpu_pct=round(cpu,1)))
 if sort_by=="rss":out.sort(key=lambda r:(-r["rss_mib"],-r["cpu_pct"],r["pid"]))
 else:out.sort(key=lambda r:(-r["cpu_pct"],-r["rss_mib"],r["pid"]))
 return out[:cap]
def _collect_proc_rows():
 if os.name!="posix"or not(ps:=shutil.which("ps")):return []
 def r():
  with S.Popen([ps,"-eo","pid=,comm=,rss=,%cpu="],stdin=S.DEVNULL,stdout=S.PIPE,stderr=S.PIPE,text=True,errors="replace",env={**os.environ,"LC_ALL":"C"}) as p:
   ps_pid=p.pid
   try:out,_=p.communicate(timeout=3)
   except S.TimeoutExpired:p.kill();p.communicate(timeout=2);return []
   if p.returncode!=0:return []
  rows=[]
  for ln in out.splitlines():
   pts=ln.split()
   if len(pts)<4:continue
   pid=_t(lambda:int(pts[0]),ValueError);rss=_t(lambda:float(pts[-2]),ValueError);cpu=_t(lambda:float(pts[-1].replace(",",".")),ValueError)
   nm=" ".join(pts[1:-2]).strip()
   if not nm or pid is None or pid<0 or pid==ps_pid or rss is None or cpu is None:continue
   if not(math.isfinite(rss)and rss>=0 and math.isfinite(cpu)and cpu>=0):continue
   rows.append(dict(name=nm,pid=pid,rss_mib=round(rss/1024.0,1),cpu_pct=round(cpu,1)))
  return rows
 return _t(r,_E)or[]
def collect_top_procs(limit:int=5,*,sort_by:str="cpu"):
 cap=min(max(1,_t(lambda:int(limit),(TypeError,ValueError))or 5),5)
 return _norm_top_procs(_collect_proc_rows(),cap,sort_by=sort_by)
_DEFAULT_COLLECT_TOP_PROCS=collect_top_procs
def evaluate_spawn_gate(sensors=None,*,ok_max=4,require_gpu=False,lock_path=None,top_procs=False,procs_fn=None):
 s=probe_sensors()if sensors is None else sensors;p,t,a=[],[],[]
 for k,h,x,y in(("cpu_c",1,84,76),("gpu_c",1,80,72),("loadavg_1m",1,7,4),("mem_avail_gib",0,6,10),("disk_free_gib",0,15,30)):
  v=_n(s.get(k))
  if v is None:
   if k!="gpu_c"or require_gpu or s.get("gpu_probe_error"):p.append(f"sensor_unreadable:{k}")
  else:
   for lim,dst in((x,p),(y,t)):
    if(v>=lim if h else v<lim):dst.append(f"{k}={v:.1f}{'>='if h else'<'}{lim}");break
 c,g,m,dk=_n(s.get("cpu_c")),_n(s.get("gpu_c")),_n(s.get("mem_avail_gib")),_n(s.get("disk_free_gib"))
 rpm=_n(s.get("fan_rpm"));sh=rpm is not None and rpm==0 and(c is None or c>=60 or(g is not None and g>=60))
 ao=s.get("firmware_auto_fans")is True and not sh and rpm is not None
 r=str(s.get("platform_profile")or"").lower()
 if r=="performance":
  if s.get("cpu_boost")is False and not sh and(s.get("custom_fan_curve")is True or ao):
   a.append(f"advisory:platform_profile=performance(boost=0,{'custom_fan_curve'if s.get('custom_fan_curve')is True else'firmware_auto_fans'}=active)")
  else:t.append("platform_profile=performance")
 elif r=="balanced":a.append("advisory:platform_profile=balanced")
 if s.get("custom_fan_curve")is False:
  if ao:
   if r!="performance":a.append("advisory:firmware_auto_fans=active")
  else:t.append("custom_fan_curve=inactive")
 if sh:p.append(f"fans_stopped_hot:fan_rpm=0@{'cpu'if c is not None and c>=60 else'gpu'}_c={(c if c is not None and c>=60 else g):.1f}"if(c is not None and c>=60)or(g is not None and g>=60)else"fans_stopped_hot:fan_rpm=0")
 om=max(0,int(ok_max));st,mc,sg=("PAUSE",0,60)if p else("THROTTLE",1,60)if t else("OK",om,30);lp=str(lock_path or _dl())
 pnl=[x for x in p if not x.startswith("loadavg_1m=")];tnl=[x for x in t if not x.startswith("loadavg_1m=")]
 gpu_err_only=not require_gpu and s.get("gpu_probe_error")is True and g is None and(rpm is None or rpm>0)and pnl==["sensor_unreadable:gpu_c"]
 pnl_cloud=[]if gpu_err_only else pnl
 cs=(not pnl_cloud and c is not None and c<80 and(g is None or g<76)and m is not None and m>=8 and dk is not None and dk>=30 and"platform_profile=performance"not in tnl and"custom_fan_curve=inactive"not in tnl)
 has_loadavg=any(x.startswith("loadavg_1m=")for x in p+t)
 cmc=mc if st=="OK"else(max(mc,om if not tnl else min(om,2))if(has_loadavg or gpu_err_only)and cs else mc)
 if st!="OK"and cmc>mc:
  if gpu_err_only:a.append("advisory:gpu_probe_error_cloud_allowed")
  if has_loadavg:a.append(f"advisory:cloud_agents_allowed({'loadavg_only'if not tnl else'loadavg_warm'},cloud_max_concurrent={cmc})")
 if s.get("legacy_tmp_lock")is True and lp!="/tmp/ce-heavy-build.lock":a.append("advisory:legacy_lock_present=/tmp/ce-heavy-build.lock")
 if(rwc:=_n(s.get("runner_worker_count")))is not None and rwc>=1:a.append(f"advisory:runner_worker_count={int(rwc)}(ci_contention)")
 if(dc:=_n(s.get("docker_cache_reclaimable_gib")))is not None and dc>=20.0:a.append(f"advisory:docker_buildkit_cache_reclaimable_gib={dc:.1f}>=20")
 if(ih:=_n(s.get("identity_health_mb")))is not None and ih>250.0:a.append(f"advisory:identity_health_mb={ih:.1f}>250")
 res=dict(status=st,max_concurrent=mc,cloud_max_concurrent=cmc,stagger_s=sg,heavy_build_mutex=dict(lock_path=lp,max_slots=1,nice=12,ionice_class=3,posix_prefix=["flock","-x",lp,"nice","-n","12","ionice","-c","3"]),reasons=p+t+a,sensors=dict(s))
 if top_procs and st in("PAUSE","THROTTLE"):
  if callable(procs_fn):raw=_t(procs_fn,Exception)
  elif collect_top_procs is _DEFAULT_COLLECT_TOP_PROCS:raw=_t(_collect_proc_rows,Exception)
  else:raw=_t(lambda:collect_top_procs(5),Exception)
  rows=raw if raw is not None else[]
  res["top_procs"]=_norm_top_procs(rows,5,sort_by="cpu")
  res["top_rss_procs"]=_norm_top_procs(rows,5,sort_by="rss")
 return res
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
_GENVS=(
 ("ollama","ollama",(("ollama.service",False),("ollama.service",True)),"ollama*.service"),
 ("llama-server","llama-server",(("llama-server.service",True),("llama-server.service",False)),"llama*.service"),
 ("vllm","vllm",(("vllm.service",True),("vllm.service",False)),"vllm*.service"),
 ("opencode","opencode",(("opencode.service",True),("opencode.service",False)),"opencode*.service"),
)
_UNIT_NAME_RE=re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:-]{0,127}\.service$")
_EDEC=frozenset({"use","leave","disable","ask_each_time"});_ESCP=frozenset({"one_off","standing"});_EMUT=frozenset({"none","use_running_only","start_stop_once"})
def _jload(s):return json.loads(s,parse_constant=lambda c:(_ for _ in()).throw(ValueError(f"non-finite: {c}")))
def _metric(v,k):
 if v is None:return 0.0
 if(x:=_n(v))is None:raise ValueError(f"bad {k}")
 return x
def _cgroup_unit(pid):
 if not sys.platform.startswith("linux")or not isinstance(pid,int):return None
 raw=_rd(f"/proc/{pid}/cgroup")
 if not raw:return None
 for ln in raw.splitlines():
  m=re.search(r"/([A-Za-z0-9][A-Za-z0-9@._:-]{0,127}\.service)(?:$|\s)",ln)
  if m and not m.group(1).startswith("user@"):return(m.group(1),"user@"in ln)
 return None
def _glob_units(pattern):
 if not pattern or not(sc:=shutil.which("systemctl")):return []
 out=[]
 for is_usr in(True,False):
  base=[sc,"--user"]if is_usr else[sc]
  o=_t(lambda:_sp([*base,"list-unit-files","--type=service","--no-legend","--no-pager",pattern]),_E)
  if o is None or o.returncode!=0:continue
  for ln in o.stdout.splitlines():
   ps=ln.split()
   if ps and _UNIT_NAME_RE.fullmatch(ps[0])and(ps[0],is_usr)not in out:out.append((ps[0],is_usr))
 return out
def _ptab():
 if not sys.platform.startswith("linux"):return []
 rs=[]
 for p in glob.glob("/proc/[0-9]*"):
  pd=P(p)
  if not pd.name.isdigit():continue
  pid=int(pd.name)
  try:
   exe=_t(lambda:os.readlink(str(pd/"exe")),OSError)
   eb=P(exe.removesuffix(" (deleted)")).name if exe else ""
   cmd_b=_t(lambda:(pd/"cmdline").read_bytes(),OSError)
   parts=[x.rsplit(b"/",1)[-1].decode("utf-8",errors="replace").strip()for x in(cmd_b.split(b"\0")[:2]if cmd_b else[])if x]
   cb=parts[0]if parts else""
   cm=_rd(str(pd/"comm"))or""
   nm=eb or cb or cm
   if not nm:continue
   arg1=parts[1]if len(parts)>1 and re.match(r"^(?:python(?:\d+(?:\.\d+)*)?|node|bun|deno|sh|bash|zsh|dash|env|uv)$",(eb or cb).casefold())else""
   aliases=frozenset(x for x in(eb,cb,arg1,cm)if x)
   rm=re.search(r"^VmRSS:\s+(\d+)\s+kB",_rd(str(pd/"status"))or"",re.M)
   rs.append((nm,round(int(rm[1])/1024,1)if rm else 0.0,pid,aliases))
  except OSError:continue
 return rs
def _vram_map():
 if not(sm:=shutil.which("nvidia-smi")):return {}
 def r():
  o=_sp([sm,"--query-compute-apps=pid,used_gpu_memory","--format=csv,noheader,nounits"])
  if o.returncode!=0:return {}
  out={}
  for ln in o.stdout.splitlines():
   ps=[x.strip()for x in ln.split(",")]
   if len(ps)>=2 and ps[0].isdigit():
    v=_t(lambda:float(ps[1]),ValueError)
    if(nv:=_n(v))is not None:out[int(ps[0])]=out.get(int(ps[0]),0.0)+nv
  return out
 return _t(r,_E)or{}
def _ust_detail(u,*,user=False):
 if not u or not(sc:=shutil.which("systemctl")):return None,None,False
 base=[sc,"--user"]if user else[sc]
 def q(s):
  o=_t(lambda:_sp([*base,s,u]),_E)
  return o.stdout.strip()if o is not None and o.returncode in(0,1,3,4)else None
 a,e=q("is-active"),q("is-enabled")
 act=a=="active"if a else None
 en=e in("enabled","enabled-runtime","static")if e else None
 ex=bool(act)or(bool(e)and e not in("not-found","unknown"))
 return act,en,ex
def _ust(u,*,user=False):
 a,e,_=_ust_detail(u,user=user);return a,e
def _probe_units(units):
 if not units or not shutil.which("systemctl"):return False,None,None,False,[]
 prim=None;p_usr=False;fb_prim=None;fb_usr=False;any_act=False;any_en=False;found=[]
 for u,is_usr in units:
  ua,ue,ex=_ust_detail(u,user=is_usr)
  if ua is True or ue is True:
   if u not in found:found.append(u)
   if prim is None or(ua is True and not any_act):prim,p_usr=u,is_usr
   if ua is True:any_act=True
   if ue is True:any_en=True
  elif ex and ue is False and fb_prim is None:fb_prim,fb_usr=u,is_usr
 if prim is None and fb_prim is not None:prim,p_usr=fb_prim,fb_usr
 be=True if any_en else(False if fb_prim is not None else None)
 return any_act,be,prim,p_usr,found
def discover_local_coding_envs(fixture_rows=None,*,policy=None,sensors=None):
 """Read-only local coding env discovery & alignment policy (#1450, #1562)."""
 g=evaluate_spawn_gate(probe_sensors()if sensors is None else sensors);envs=[]
 if fixture_rows is not None:
  if not isinstance(fixture_rows,list):raise ValueError("fixture must be list")
  for i,r in enumerate(fixture_rows):
   if not isinstance(r,dict)or not isinstance(r.get("name"),str)or not r["name"].strip():raise ValueError(f"bad row {i}")
   nm=r["name"].strip()
   envs.append(dict(name=nm,installed=bool(r.get("installed",True)),running=bool(r.get("running",False)),boot_enabled=r.get("boot_enabled"),ram_mb=_metric(r.get("ram_mb"),"ram_mb"),vram_mb=_metric(r.get("vram_mb"),"vram_mb"),rollback_hint=str(r.get("rollback_hint")or f"restore {nm}")))
 else:
  pt=_ptab();vm=None
  for nm,bn,uns,upat in _GENVS:
   rows=[(r[1],r[2]if len(r)>2 else None)for r in pt if r[0]==bn or(len(r)>3 and bn in r[3])]
   mt=[m for m,_ in rows];pids=[pid for _,pid in rows if isinstance(pid,int)]
   cg_units=[cu for pid in pids if(cu:=_cgroup_unit(pid))is not None]
   cand_units=list(dict.fromkeys([*cg_units,*uns,*_glob_units(upat)]))
   ua,ue,un,is_usr,f_units=_probe_units(cand_units)
   rn=bool(mt)or bool(ua);inst=bool(shutil.which(bn))or bool(mt)or bool(f_units)
   if inst or rn or ue:
    if pids and vm is None:vm=_vram_map()
    vram=round(sum((vm or{}).get(pid,0.0)for pid in pids),1)
    pfx="systemctl --user"if is_usr else"systemctl"
    ht=(f"{pfx} start {un}"if rn else(f"{pfx} enable {un}"if ue else f"{pfx} stop {un}"))if un else f"restore {nm}"
    row=dict(name=nm,installed=inst,running=rn,boot_enabled=ue,ram_mb=round(sum(mt),1),vram_mb=vram,rollback_hint=ht)
    if f_units:row["units"]=f_units
    envs.append(row)
 if policy is not None:
  if not isinstance(policy,dict):raise ValueError("policy must be object")
  dec,scp=str(policy.get("decision")or"").strip().casefold(),str(policy.get("scope")or"").strip().casefold()
  if dec not in _EDEC:raise ValueError(f"bad decision: {dec!r}")
  if scp not in _ESCP:raise ValueError(f"bad scope: {scp!r}")
  rm=policy.get("allowed_mutations")
  if rm is not None and str(rm).strip():
   mut=str(rm).strip().casefold()
   if mut not in _EMUT or(dec in("leave","ask_each_time")and mut!="none"):raise ValueError(f"bad allowed_mutations: {mut!r}")
  else:mut="none"if dec in("leave","ask_each_time")else("use_running_only"if dec=="use"else"start_stop_once")
  al=bool(envs)and dec=="ask_each_time"
  rb=str(policy.get("rollback_path")or("; ".join(e["rollback_hint"]for e in envs)if envs else"none"))
 else:dec,scp,mut,al,rb="ask_each_time","one_off","none",bool(envs),("; ".join(e["rollback_hint"]for e in envs)if envs else"none")
 pr=f"Local coding envs ({', '.join(e['name']for e in envs)}): align use|leave|disable|ask_each_time and one_off|standing before changes."if al else""
 return dict(environments=envs,alignment_required=al,alignment_prompt=pr,decision_options=["use","leave","disable","ask_each_time"],scope_options=["one_off","standing"],local_coding_env_policy=dict(decision=dec,scope=scp,allowed_mutations=mut,rollback_path=rb,headroom_gate=f"tool.py spawn-gate ({g['status']}, max_concurrent={g['max_concurrent']})"),safety_gates=dict(gpu_ram_headroom_gate="tool.py spawn-gate",headroom_status=g["status"],single_stop_start_budget_per_session=1,post_change_health_check_required=True,boot_mutation_requires_alignment=True,rollback_command_required=True))
def main(argv=None):
 raw=list(sys.argv[1:]if argv is None else argv);cmd=[]
 if"--"in raw:i=raw.index("--");raw,cmd=raw[:i],raw[i+1:]
 o={"--ok-max":"4","--path":None,"--lock-path":None,"--envs-fixture":None,"--policy-file":None,"--for":None};rg=ex=de=ca=az=tp=False;i=0
 while i<len(raw):
  x=raw[i]
  if x in("-h","--help"):print("usage: spawn-gate [--ok-max N] [--path P] [--require-gpu] [--cloud-agents] [--for local|cloud] [--advisory-exit-zero] [--top-procs] [--lock-path [L]] [--print-lock-path] [--discover-envs [--envs-fixture F] [--policy-file F]] [--exec -- CMD]");return 0
  if x=="--print-lock-path"or(x=="--lock-path"and not ex and not cmd and i+1>=len(raw)):print(_dl());return 0
  if x=="--require-gpu":rg=True
  elif x=="--cloud-agents":ca=True
  elif x=="--advisory-exit-zero":az=True
  elif x=="--top-procs":tp=True
  elif x.startswith("--for="):o["--for"]=x.split("=",1)[1]
  elif x=="--exec":ex=True
  elif x=="--discover-envs":de=True
  elif x in o and i+1<len(raw)and not raw[i+1].startswith("-"):i+=1;o[x]=raw[i]
  else:print(f"bad arg: {x}",file=sys.stderr);return 2
  i+=1
 if o["--for"]is not None:
  wf=o["--for"].strip().lower()
  if wf=="cloud":ca=True
  elif wf=="local":ca=False
  else:print(f"bad --for: {o['--for']} (expected local|cloud)",file=sys.stderr);return 2
 if de:
  try:
   fix=_jload(P(o["--envs-fixture"]).read_text(encoding="utf-8"))if o["--envs-fixture"]else None
   pol=_jload(P(o["--policy-file"]).read_text(encoding="utf-8"))if o["--policy-file"]else None
   res=discover_local_coding_envs(fix,policy=pol)
  except(OSError,ValueError,TypeError)as e:print(f"bad fixture/policy: {e}",file=sys.stderr);return 2
  print(json.dumps(res,sort_keys=True));return 0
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
 r=evaluate_spawn_gate(probe_sensors(o["--path"]),ok_max=om,require_gpu=rg,lock_path=o["--lock-path"],top_procs=tp)
 print(json.dumps(r,sort_keys=True))
 if ca:
  if r["cloud_max_concurrent"]==0:return 2
  gpu_ok="advisory:gpu_probe_error_cloud_allowed"in r["reasons"]
  return 0 if(az or not any(not x.startswith(("loadavg_1m=","advisory:"))and not(gpu_ok and x=="sensor_unreadable:gpu_c")for x in r["reasons"]))else 1
 if az and r["status"]!="PAUSE":return 0
 if az and r["cloud_max_concurrent"]>0:return 0
 return{"OK":0,"THROTTLE":1,"PAUSE":2}[r["status"]]
if __name__=="__main__":raise SystemExit(main())
