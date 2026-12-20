"""Drift/doctor/cgroup."""
import json,os,re,sys
_C=re.compile(r"(?i)\b(?:cat|type)\b[^\n]*agents\.md")
def audit_host_spec_drift(rd=None):
 from runtime import hosts;cl=len(hosts.lifecycle_event_names("claude"));ok=cl==35
 return {"ok":ok,"status":"pass" if ok else "drift","event_counts":{"claude":cl},"violations":[] if ok else [f"claude:{cl}!=35"]}
def check_claude_env_and_rules(p,*,env=None,platform=None):
 ev,pl=os.environ if env is None else env,sys.platform if platform is None else platform
 w=["DISABLE_ATTACHMENTS=1"] if ev.get("CLAUDE_CODE_DISABLE_ATTACHMENTS")=="1" else []
 if pl.startswith("linux") and ev.get("CLAUDE_CODE_TOOL_MEMORY_LIMIT") and not {"hooks","mcp"}<={x.strip().lower() for x in ev.get("CLAUDE_CODE_TOOL_MEMORY_CGROUP_EXCLUDE","").split(",")}:w+=["cgroup exclude"]
 rd=p/".claude/rules";w+=[f"{f.name}:symlink" for f in sorted(rd.glob("*.md")) if f.is_symlink()] if rd.is_dir() else []
 for c in sorted((p/".claude").glob("settings*.json")) if (p/".claude").is_dir() else ():
  if c.is_symlink() or not c.is_file():continue
  try:d=json.loads(c.read_text(encoding="utf-8"))
  except (OSError,ValueError):continue
  if not isinstance(d,dict):continue
  if (d.get("env") or {}).get("CLAUDE_CODE_DISABLE_ATTACHMENTS")=="1":w+=[f"{c.name}:DISABLE_ATTACHMENTS=1"]
  if any("cc-plugin-agents-md@builtin" in k and v for k,v in (d.get("enabledPlugins") or {}).items()) and any(isinstance(h,dict) and _C.search(str(h.get("command") or "")) for g in ((d.get("hooks") or {}).get("SessionStart") or ()) if isinstance(g,dict) for h in g.get("hooks") or ()):w+=[f"{c.name}:dup AGENTS.md"]
 return w
