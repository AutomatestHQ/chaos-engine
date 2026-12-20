"""Drift/doctor/cgroup."""
import json,os,re,sys
from pathlib import Path
_C,_T,_DA,_M=re.compile(r"(?i)\b(?:cat|type)\b[^\n]*agents\.md"),{"1","True","true"},"CLAUDE_CODE_DISABLE_ATTACHMENTS","DISABLE_ATTACHMENTS=1"
_D,_L,_DA1=lambda x:x if isinstance(x,dict)else{},lambda x:x if isinstance(x,list)else(),lambda m:str(m.get(_DA,""))in _T
def _ex(s,k,p):return set(re.findall(p,(m:=re.search(rf"(?m)^{k}\s*=\s*[\(\{{]([^)\}}]+)",s))and m[1]or""))
def audit_host_spec_drift(rd=None):
 from runtime import hosts;he=set(hosts.lifecycle_event_names("claude"));kp=((p.parent if(p:=Path(rd)).name=="runtime"else p)/"hooks/kernel_parts/00.py")if rd else None
 if kp and kp.is_file()and not kp.is_symlink():
  try:s=re.sub(r"#.*","",kp.read_text(encoding="utf-8"));ke=_ex(s,"CLAUDE_EVENTS",r'"(\w+)"')|_ex(s,"_OFFICIAL_SUBAGENT_START",r'"(\w+)"\s*:')
  except OSError:ke=set()
 else:from hooks import kernel;ke=set(kernel.HOST_CAPABILITIES["claude"].event_aliases)
 v=([f"claude:{len(he)}!=35"]if len(he)!=35 else[])+([f"k:{','.join(sorted(he^ke))}"]if he!=ke else[])
 return{"ok":not v,"status":"drift"if v else"pass","event_counts":{"claude":len(he),"kernel":len(ke)},"violations":v}
def check_claude_env_and_rules(p,*,env=None,platform=None):
 ev,pl=os.environ if env is None else env,sys.platform if platform is None else platform
 w=[_M]if _DA1(ev)else[]
 if pl.startswith("linux")and ev.get("CLAUDE_CODE_TOOL_MEMORY_LIMIT")and not{"hooks","mcp"}<={x.strip().lower()for x in str(ev.get("CLAUDE_CODE_TOOL_MEMORY_CGROUP_EXCLUDE","")).split(",")}:w+=["cgroup exclude"]
 cd,rd=p/".claude",p/".claude/rules";w+=["rules:symlink"]if rd.is_symlink()else[f"{f.relative_to(rd)}:symlink"for f in sorted(rd.rglob("*.md"))if f.is_symlink()]if rd.is_dir()else[]
 if cd.is_symlink():return w+[".claude:symlink"]
 for c in sorted(cd.glob("settings*.json"))if cd.is_dir()else():
  if c.is_symlink()or not c.is_file():continue
  try:d=json.loads(c.read_text(encoding="utf-8"))
  except(OSError,ValueError):continue
  if not isinstance(d,dict):continue
  if _DA1(_D(d.get("env"))):w+=[f"{c.name}:{_M}"]
  if any("cc-plugin-agents-md@builtin"in k and v for k,v in _D(d.get("enabledPlugins")).items())and any(isinstance(h,dict)and _C.search(str(h.get("command")or""))for g in _L(_D(d.get("hooks")).get("SessionStart"))if isinstance(g,dict)for h in _L(g.get("hooks"))):w+=[f"{c.name}:dup AGENTS.md"]
 return w
