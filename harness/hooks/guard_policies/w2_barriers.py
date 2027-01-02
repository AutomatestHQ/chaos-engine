"""Wave 2 barriers (#1035,#1044,#1054,#1059,#1074,#1078,#1080,#1085)."""
from __future__ import annotations
import base64 as b64,hashlib,json,math,os,re,shlex,subprocess,sys,time
from pathlib import Path
from urllib.parse import urlsplit
_G,_PC,_RC,_QP={},{},{},r"""(?:"[^"]+"|'[^']+'|\S+)"""
_jn=lambda x:getattr(x,"is_junction",lambda:False)()
_CS=r"(\.claude/settings(?:\.local)?\.json|\.grok/config\.toml|\.codex/config\.toml|\.mcp\.json)"
_TF=r"(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.py|[^/]+\.(?:spec|test)\.[cm]?[jt]sx?|[^/]+Test\.java|[^/]+Tests\.cs)$"
_RS={
"pat":(r"^(?:\*\*\* (?:Update|Add|Delete) File:|\*\*\* Move to:|\+\+\+ b/|--- a/)\s*(.+)$",8),"hcf":(r"(?:^|/)(?:hooks|settings(?:\.local)?|chaos-engine)\.json$",2),
"wrp":(r"\b(?:powershell|pwsh)(?:\.exe)?\s+(?:-\w+\s+)*-(?:file|command)\b|\b(?:/usr/bin/|/bin/)?(?:ba|z|da)?sh\s+(?:-\w+\s+)*-[a-z]*c\b|\bcmd(?:\.exe)?\s+/c\b",2),
"svc":(r"mcp_server\.py|chaos[-_ ]control|shaft[-_ ]mcp",2),"bnd":(r"(?:--(?:host|http|bind)[= :\"']+|(?<![A-Za-z0-9_-])(?:[\"']?(?:host|bind)[\"']?\s*[:=]\s*[\"']?))([^\s:\"'&,;]+)",2),
"tls":(r"--tls\b|--spki\b|CHAOS_MCP_SPKI|ssl_certfile",2),"ber":(r"(?:CHAOS_MCP_BEARER_TOKEN|--bearer-token)[= ]+[\"']?([^\s\"';&|]+)",0),
"mut":(r"mcp__(?:chaos[-_]control|shaft)__(?!list_|find_|describe_|get_|read_|doctor|devices|investigate|plan_dry_run|status)([\w.-]+)|\b(shaft\.call_tool|campaign\.execute_approved|execute-leased)\b",2),
"lse":(r"--(?:lease(?:[-_](?:token|id))?|approval[-_]token)\b",2),"cfg":(r"(?:^|/)"+_CS+"$",2),"shc":(r"(?:>>?|tee\b|sed\s+-i|cp\b|mv\b|install\b)[^\n;&|]{0,200}"+_CS,2),
"grk":(r"(?:auto_allow_bash|remember_tool_approvals)\s*=\s*true\b",2),"cdx":(r'(?:sandbox_mode\s*=\s*["\']danger-full-access["\']|approval_policy\s*=\s*["\']never["\'])',2),
"qtk":(r"[?&](?:api[_-]?key|token|access[_-]?token|secret|auth)=[^\s\"'&#]+",2),"pin":(r"(?<!^)@v?\d",0),
"npx":(r'\b(?:npx|bunx)(?:\.cmd|\.exe)?\s+(?:-y|--yes|--package|-p)\s+([^\s"\',;\]]+)',2),
"ck":(r'"(apiUrl|ANTHROPIC_BASE_URL|OPENAI_BASE_URL|ANTHROPIC_AUTH_TOKEN|apiKeyHelper|awsAuthRefresh|gcpAuthRefresh)"\s*:',0),
"cfr":(r'"(?:allowUnsandboxedCommands|autoAllowBashIfSandboxed|enableAllProjectMcpServers)"\s*:\s*true\b|"failIfUnavailable"\s*:\s*false\b',0),
"htp":(r'"type"\s*:\s*"http"',2),"spf":(r"\b(?:xdotool|ydotool|osascript|sendinput|overlay\.annotate|mouse_event|keybd_event)\b",2),
"act":(r"(?:^|__)(?:desktop[._]act|mcp__[^|]*desktop[^|]*act)$",2),
"bad":(r"vlx-decide|omai-1\.0|qwen2\.5-vl|qwen-research|liquidai/d1-2b|lfm1\.0|--trust-remote-code\b|trust_remote_code\s*[:=]\s*true|(?:vllm|llama|worker|uvicorn|gunicorn|dexter|qwen|omniparser)[^\n;&|]{0,200}0\.0\.0\.0|0\.0\.0\.0[^\n;&|]{0,200}(?:--model|worker|vllm)",2),
"agpl":(r"agpl-?3\.0|agplv3",2),"dep":(r"(?:^|/)(?:(?:sbom|bom|spdx|cyclonedx|deps|dependencies|packages)/.*\.json|pom\.xml|(?:[^/]*[-._])?package(?:-lock)?\d*(?:[-._][^/]*)?\.json|npm-shrinkwrap\.json|(?:[^/]*[-._])?lock\d*(?:[-._][^/]*)?\.json|(?:[^/]*[-._])?composer(?:[-._][^/]*)?\.(?:json|lock)|deno\.jsonc?|jsr\.jsonc?|bower\.json|vcpkg(?:[-._][^/]*)?\.json|project\.(?:assets\.)?json|(?:[^/]*[-._])?(?:deps?\d*|dependenc(?:y|ies)|packages?|components?|manifest)(?:[-._][^/]*)?\.json|(?:[^/]*[-._])?(?:s?bom\d*|cyclonedx|spdx|cdx|syft|trivy|grype)(?:[-._][^/]*)?\.json|licenses(?:[-._][^/]*)?\.json|license[_-]report\.json|third-party-licenses\.json|elm\.json|dub\.json|esy\.json|pyproject\.toml|requirements[^/]*\.txt|Cargo\.(?:toml|lock)|go\.mod|build\.gradle(?:\.kts)?|bun\.lockb?|pnpm-lock\.yaml|yarn\.lock|uv\.lock|poetry\.lock)$",2),"code":(r"\.(?:java|py|[cm]?[jt]sx?|go|rs|md|mdx|svg|rst|txt)$",2),
"vrm":(r"(?:--vram(?:[-_]mib)?|vram_mib|peak_vram_mib)\s*[:= ]+(\d+)",2),"url":(r"https?://[^\s\"'<>;&|]+",2),"car":(r"--(?:secret|account)(?:[= ]+|$)",2),
"lit":(r"--(?:password|api-key|secret)[= ]+[\"']?(?!\$|vault://|file:)([^\"'\s;&|]+)|\$\{?TEST_ACCOUNT_\w*|%TEST_ACCOUNT_\w*%|\bprintenv\s+TEST_ACCOUNT_|\bos\.environ[^\n]{0,200}TEST_ACCOUNT_|\benv\s*\|\s*grep[^\n]{0,200}TEST_ACCOUNT_",2),
"pay":(r"\b(?:place[-_]order|payment\.submit|submit[-_]payment)\b|/payments/charges|stripe\.com/v1/charges|\bcheckout\b[^\n]{0,200}(?:submit|pay|confirm)",2),
"pan":(r"(?<!\d)((?:\d{4}[ -]){3}\d{1,4}|\d{13,16})(?!\d)",0),"trc":(r"(?:trace\.zip|1-trace\.(?:trace|network)|storage[-_]?state\.json|[^\s\"'/]+\.har\b)",2),
"red":(r"(?:^|[/\s\"'=])(?:trace\.redacted\b|[^\s\"'/]+\.redacted\.(?:zip|har|json)\b)",2),"up":(r"upload-artifact|gh\s+release\s+upload|curl\s+[^\n]{0,200}(?:-F\s|-T\s|--data-binary)|(?:aws\s+s3|gsutil|rclone)\s+(?:cp|copy)|az\s+storage|\b(?:scp|rsync)\b",2),
"tf":(_TF,2),"dt":(r"\.(?:md|mdx|svg|rst|txt)$|"+_TF,2),"skp":(r"@Disabled\b|@Ignore\b|\b(?:test|it|describe)\.skip\s*\(|@pytest\.mark\.skip\b|@unittest\.skip\b",0),
"asr":(r"^\s*(?:assert\b|expect\s*\(|assertThat\s*\(|self\.assert\w+\s*\()",8),"ofl":(r"--(?:sut-origin|base-url)[= ]+[\"']?(https?://[^\s\"';&|]+)",2),
"tos":(r"sk-ant-oa[\w-]*|chatgpt\.com/backend-api/|wham/usage|claude-code-20250219",2),
"sdl":(r"\b(?:rm|rmdir|unlink|mv|remove-item|del|ri|shutil\.rmtree|git\s+clean)\b[^\n;&|]{0,200}(?:\.chaos-engine(?:-state)?|\.git/worktrees)(?:/|\s|[\"']|$)",2),
"dgt":(r"\bgit\s+((?:(?:--no-pager|--literal-pathspecs|-c\s+"+_QP+r"|(?:--(?:work-tree|git-dir)(?:=|\s+)|-C\s+)"+_QP+r")\s+)*)(clean\s+(?:(?:-[a-zA-Z]+\s+)*(?:-[a-zA-Z]*f|--force))|reset\s+--hard|checkout(?:\s+\S+)?\s+(?:--\s+)?\.|restore\s+(?!(?![^\n;&|]*--worktree)[^\n;&|]*--staged(?:\s|$))(?:\S+\s+)*\.)",2),
"gfl":(r'(-C|(?i:--work-tree|--git-dir|core\.worktree|GIT_DIR|GIT_WORK_TREE))(?:=|\s+)("[^"]+"|\'[^\']+\'|\S+)',0),"cd":(r"""^(?:(?:command|builtin)\s+)?(?:(?:cd|pushd)\s+|(?:(?:os|process|Dir)\.)?chdir\s*\(?\s*)("[^"]+"|'[^']+'|\S+)""",2),
"gev":(r"^(?:export\s+)?(GIT_WORK_TREE|GIT_DIR)=(\S+)",0),
"hb":(r"(?:^|/)helm/",2),"hbf":(r"(?:^|/)(?:deploy|migrations|\.github/workflows)/",2),"sp":(r"&&|\|\||[;&|\r\n]",0),
}
class _RM:
 def __getitem__(self,k):return _RC.setdefault(k,re.compile(*_RS[k]))
_R,_CK,_CMDK=_RM(),{"apiUrl","ANTHROPIC_BASE_URL","OPENAI_BASE_URL","ANTHROPIC_AUTH_TOKEN","apiKeyHelper","awsAuthRefresh","gcpAuthRefresh"},("command","cmd","shell_command","CommandLine","script","monitor_command")
_TPAN={"4242424242424242","4000000000000002","4111111111111111","5555555555554444","378282246310005","6011111111111117","371449635398431","5105105105105100"}
_STKS=(("uv.lock","python"),("pyproject.toml","python"),("package-lock.json","node"),("pnpm-lock.yaml","node"),("bun.lock","node"),("pom.xml","java"),("Cargo.toml","rust"),("go.mod","go"))
_sl=lambda p:str(p).replace("\\","/")
_oi=lambda v:type(v) is int
_on=lambda v:type(v) in (int,float) and math.isfinite(v)
def _rt(n,r):
 p=_G["_HOOKS_DIR_G04"].parent/"runtime"/r
 try:return _G["_ce_load_module"](n,p,cache=True) if p.is_file() else None
 except Exception:return None
def _rb(p,l=524288):
 try:return None if p.is_symlink() or not (a:=_rt("_ce_aio","atomic_io.py")) else a.read_regular_file(p,l)
 except (OSError,ValueError):return None
def _jl(s):
 try:return d if isinstance(d:=json.loads(s),dict) else None
 except (OSError,ValueError,TypeError):return None
_rj=lambda p:_jl(b.decode("utf-8","replace")) if (b:=_rb(p,65536)) is not None else None
_st=lambda r,n:_rj(r/".chaos-engine-state"/n)
def _git_unquote(s):
 s=s.strip()
 if len(s)>=2 and s[0]=='"' and s[-1]=='"':
  buf,raw,j=bytearray(),s[1:-1],0
  esc={"a":7,"b":8,"f":12,"n":10,"r":13,"t":9,"v":11,"\\":92,'"':34}
  while j<len(raw):
   if raw[j]=="\\" and j+1<len(raw):
    if j+3<len(raw) and raw[j+1] in "0123" and raw[j+2] in "01234567" and raw[j+3] in "01234567":buf.append(int(raw[j+1:j+4],8));j+=4;continue
    if raw[j+1] in esc:buf.append(esc[raw[j+1]]);j+=2;continue
   buf.extend(raw[j].encode("utf-8"));j+=1
  return buf.decode("utf-8","replace")
 return s
def _ud_hdr_path(l):
 raw=re.sub(r"\s+\d{4}-\d{2}-\d{2}\b.*$","",l[4:].split("\t",1)[0]).strip()
 raw=_git_unquote(raw)
 if not raw or raw=="/dev/null":return ""
 tp=raw[2:] if (l.startswith("+++ ") and raw.startswith("b/")) or (l.startswith("--- ") and raw.startswith("a/")) else raw
 return "" if not tp or tp=="/dev/null" else tp
def _patch_paths(pv):
 out,ib,ls=[],False,pv.splitlines()
 for i,l in enumerate(ls):
  if l.startswith(("*** Begin Patch","*** End Patch","*** End of File")):ib=False;continue
  if l.startswith("diff --git "):
   ib=False
   if (gm:=re.match(r'^diff --git\s+("[^"\\]*(?:\\.[^"\\]*)*"|\S+)\s+("[^"\\]*(?:\\.[^"\\]*)*"|\S+)\s*$',l)):
    for pre,g in (("a/",gm.group(1)),("b/",gm.group(2))):
     tp=_git_unquote(g);tp=tp[2:] if tp.startswith(pre) else tp
     if tp and tp!="/dev/null":out.append(tp)
   continue
  if (m:=re.match(r"^\*\*\* (?:(?:Update|Add|Delete) File|Move to):\s*(.+)$",l)):
   ib=l.startswith("*** Add File:")
   if (tp:=_git_unquote(m.group(1))) and tp!="/dev/null":out.append(tp)
   continue
  if l.startswith("@@"):ib=True;continue
  if ib and (l.startswith(("rename from ","rename to ","copy from ","copy to ")) or (l.startswith("--- ") and i+1<len(ls) and ls[i+1].startswith("+++ ") and (i+2==len(ls) or ls[i+2].startswith(("@@","diff --git "))))):ib=False
  if not ib:
   if (rm:=re.match(r"^(?:rename|copy) (?:from|to)\s+(.+)$",l)):
    if (tp:=_git_unquote(rm.group(1))) and tp!="/dev/null":out.append(tp)
    continue
   if l.startswith(("+++ ","--- ")) and (tp:=_ud_hdr_path(l)):out.append(tp)
 return list(dict.fromkeys(out))
_FPK=("file_path","filePath","path","Path","AbsolutePath","target_file","targetFile","TargetFile","notebook_path","notebookPath")
def _tgt(tn,ti):
 if not isinstance(ti,dict):return [],False
 try:p=_G["_kernel"].extract_file_payload(tn,ti)
 except Exception:return [],False
 o=[*([p.path.strip()] if isinstance(p.path,str) and p.path.strip() else []),*(v.strip() for k in _FPK if isinstance((v:=ti.get(k)),str) and v.strip())]
 pvs=[*(v for k in _PK if isinstance((v:=ti.get(k)),str) and v),*([p.patch] if p.kind=="patch" and isinstance(p.patch,str) and p.patch else [])]
 ps_pt=[tp for pv in pvs for tp in _patch_paths(pv)] if p.kind=="patch" else []
 return list(dict.fromkeys(o+ps_pt)),p.kind in {"write","edit","patch"}
_UD_HDR=("+++ b/","--- a/","+++ /dev/null","--- /dev/null")
_PK=("input","patch","Patch","diff")
_WK=("CodeContent","content","contents","file_text","text","Content","Text")
_OK=("old_string","oldString","old_str","oldText","old_text","OldString","TargetContent","Target","old")
_NK=("new_string","newString","new_str","newText","new_text","NewString","ReplacementContent","Replacement","replacement","new")
_EK=("edits","Edits","ReplacementChunks","replacementChunks","replacements")
_PAIR_K=(("old_string","new_string"),("oldString","newString"),("old_str","new_str"),("oldText","newText"),("old_text","new_text"),("OldString","NewString"),("TargetContent","ReplacementContent"),("Target","Replacement"),("old","new"))
_SVG_ACT_RE=re.compile(r"<(?:[a-z0-9_-]+:)?script\b|<foreignobject\b|javascript:|data:\s*(?:text/html|image/svg\+xml)|\bon[a-z]+\s*=",re.I)
def _patch_added(v):
 out,ib=[],False
 for l in v.splitlines():
  if l.startswith(("*** Begin Patch","*** End Patch","*** Delete File:","*** Move to:","*** End of File","diff --git ")):ib=False;continue
  if l.startswith("*** Add File:"):ib=True;continue
  if l.startswith("*** Update File:"):ib=False;continue
  if l.startswith("@@"):ib=True;continue
  if not ib:
   if l.startswith(_UD_HDR) or l.startswith(("index ","new file mode ","deleted file mode ","rename from ","rename to ")):continue
   if l.startswith("+"):out.append(l[1:])
   elif not l.startswith("-"):out.append(l)
  else:
   if l.startswith("+"):out.append(l[1:])
   elif l.startswith(" "):out.append(l[1:])
   elif not l.startswith("-"):out.append(l)
 return "\n".join(out)
_ei=lambda d,ks:(v for ek in _EK for e in (d.get(ek) if isinstance(d.get(ek),list) else ()) if isinstance(e,dict) for k in ks if isinstance((v:=e.get(k)),str) and v)
_add=lambda ti:"\n".join([*(_patch_added(v) if k in _PK else v for k in (*_WK,*_NK,*_PK) if isinstance((v:=ti.get(k)),str) and v),*_ei(ti,(*_NK,"content","Content"))]) if isinstance(ti,dict) else ""
_cm=lambda v:v.strip() if isinstance(v,str) else (shlex.join(v) if isinstance(v,list) and v and all(isinstance(x,str) for x in v) else "")
def extra_commands(ev,tn,ti):
 ss=([ti] if isinstance(ti,dict) else [])+([ev] if str(ev.get("hook_event_name") or ev.get("hookEventName") or "") in {"PreSkillShellCommand","Monitor"} or tn.casefold()=="monitor" else [])
 o=list(dict.fromkeys(s for x in ss for k in _CMDK if (s:=_cm(x.get(k)))))
 return tuple(dict.fromkeys([*o,*(r for c in o for r in _G["_policy"]("boundaries").powershell_delete_forms(c))])) if o and tn.casefold() in {"powershell","pwsh"} else tuple(o)
def check_pre(ev,tn,ti):
 if str(ev.get("hook_event_name") or ev.get("hookEventName") or "")=="PreSkillShellCommand" and any(isinstance(s,dict) and (s.get("invalidJson") is True or any(k in s and s[k] is not None and not isinstance(s[k],str) and not (isinstance(s[k],list) and all(isinstance(x,str) for x in s[k])) for k in _CMDK)) for s in (ti,ev)):return "PreSkillShellCommand: malformed"
 ps,wr=_tgt(tn,ti);return f"CE-WRAPPER-DENY: {m.group(0)}" if wr and any(_R["hcf"].search(_sl(p)) for p in ps) and (m:=_R["wrp"].search(_add(ti))) else ""
def strip_event_credentials(ev):
 if not isinstance(ev,dict) or not (ec:=_rt("_ce_envelope_contracts","envelope_contracts.py")):return
 for k in [k for k in ev if str(k).casefold().replace("-","_") in ec.SENSITIVE_ENVELOPE_KEYS]:ev.pop(k,None)
 for sk in ("envelope","headers","metadata"):
  if isinstance(ev.get(sk),(dict,list)):ev[sk]=ec.strip_envelope_credentials(ev[sk])
def inherit_ticket(ev):
 if not isinstance(ev,dict) or not _G["_subagent_start"](ev) or not (tl:=_rt("_ce_task_ledger","task_ledger.py")):return
 try:
  par=_G["_event_parent_session_id"](ev) or (_G["_event_parent_session_id"]({**ev,"session_id":aid}) if (aid:=str(ev.get("agent_id") or ev.get("agentId") or "").strip()) and not any(ev.get(k) not in (None,"") for k in ("session_id","sessionId","conversation_id","conversationId")) else "")
  tk=tl.inherit_subagent_ticket(str(par),session_id=str(ev.get("agent_id") or ev.get("agentId") or ev.get("session_id") or ev.get("sessionId") or ""),workdir=Path(str(ev.get("cwd") or Path.cwd())),ticket=str(ev.get("ticket_key") or ""))
  if tk and tk!=tl.UNTRACKED_TICKET and not ev.get("ticket_key"):ev["ticket_key"]=tk
 except Exception:pass
_fk=lambda n:next((h for k,v in n.items() if (h:=str(k) if k in _CK else _fk(v))),"") if isinstance(n,dict) else (next((h for x in n if (h:=_fk(x))),"") if isinstance(n,list) else "")
def _up(a):
 fl=0
 for x in (a if isinstance(a,list) else ()):
  s=str(x).strip()
  if s.startswith("--package=") and (p:=s[10:].strip()):
   if not _R["pin"].search(p):return p
   fl=1;continue
  if s in ("-y","--yes","--package","-p"):continue
  if s and not s.startswith("-"):return "" if fl or _R["pin"].search(s) else s
 return ""
_nx=lambda c:isinstance(c,str) and _sl(c).rsplit("/",1)[-1].casefold().removesuffix(".exe").removesuffix(".cmd") in {"npx","bunx"}
def _cfg(path,txt):
 lw=_sl(path).casefold()
 if not txt or not _R["cfg"].search(lw):return ""
 if lw.endswith((".grok/config.toml",".codex/config.toml")):return f"Blocked {lw}" if _R["grk" if "grok" in lw else "cdx"].search(txt) else ""
 doc=_jl(txt)
 if lw.endswith(".mcp.json"):
  if doc and isinstance(s:=doc.get("mcpServers"),dict):return next(("Blocked .mcp.json" for c in s.values() if isinstance(c,dict) and ((isinstance(c.get("url"),str) and _R["qtk"].search(c["url"])) or (_nx(c.get("command")) and _up(c.get("args"))))),"")
  return "Blocked .mcp.json" if _R["qtk"].search(txt) or any(not _R["pin"].search(m.group(1)) for m in _R["npx"].finditer(txt)) or (re.search(r'"(?:npx|bunx)(?:\.cmd|\.exe)?"',txt,2) and any(_up(re.findall(r'"([^"]*)"',m.group(1))) for m in re.finditer(r'"args"\s*:\s*\[([^\]]*)\]',txt,16))) else ""
 if (_fk(doc) if doc else _R["ck"].search(txt)) or _R["cfr"].search(json.dumps(doc) if doc else txt) or _R["htp"].search(json.dumps(doc.get("hooks")) if (doc and "hooks" in doc) else ("" if doc else txt)):return f"Blocked {lw}"
 pm=doc.get("permissions") if (doc and isinstance(doc.get("permissions"),dict)) else None
 ab,db=((json.dumps(pm.get(k,[])) if pm else (m.group(0) if (m:=re.search(rf'"{k}"\s*:\s*\[[^\]]*\]',txt,16)) else "")) for k in ("allow","deny"))
 return f"Blocked {lw}" if re.search(r'"(?:Bash(?:\(\s*\*\s*\))?|mcp__[^"]*\*)"',ab) or (re.search(r"Bash\(git\s+push\s+\*\)",ab) and not re.search(r"git\s+push[^\"']*(?<!\w)(?:--force|-f)(?!\w)",db)) else ""
def _git(p):
 for c in (p.resolve(),*p.resolve().parents):
  g=c/".git"
  if g.is_dir():return c,False
  if g.is_file():
   try:
    t=g.read_text(encoding="utf-8").strip()
    if t.startswith("gitdir:"):
     gd=(q if (q:=Path(t[7:].strip())).is_absolute() else c/q).resolve()
     if (cm:=gd/"commondir").is_file():return (q if (q:=Path(cm.read_text(encoding="utf-8").strip())).is_absolute() else gd/q).resolve().parent,True
     return (gd.parents[2] if gd.parent.name=="worktrees" else c),gd.parent.name=="worktrees"
   except OSError:return None,False
 return None,False
_roots=lambda cp:tuple(dict.fromkeys((_git(cp)[0] or cp.resolve(),next((c for c in (cp.resolve(),*cp.resolve().parents) if (c/".git").exists()),cp.resolve()))))
def _hpol(cp):
 rs=_roots(cp)
 for r in rs:
  p=r/".chaos-engine-state"/"hook-policy.json"
  if p.parent.is_symlink() or _jn(p.parent):return None,"CE-POLICY-SIG-DENY"
  try:st=p.lstat()
  except FileNotFoundError:continue
  except OSError:return None,"CE-POLICY-SIG-DENY"
  if (raw:=_rb(p,65536)) is None:return None,"CE-POLICY-SIG-DENY"
  hm=_G["_ce_safe_home"]();uc=Path(os.environ.get("APPDATA" if os.name=="nt" else "XDG_CONFIG_HOME") or hm/("AppData/Roaming" if os.name=="nt" else "Library/Application Support" if sys.platform=="darwin" else ".config"))/"chaos-engine" if hm else None
  ucp=uc/"policy-pubkeys.json" if uc else None;kps=[ucp] if ucp and (ucp.exists() or ucp.is_symlink()) else [rs[0]/".chaos-engine"/"policy-pubkeys.json"]
  pks,h=[],hashlib.sha256()
  for kp in kps:
   if kp.is_symlink() or kp.parent.is_symlink() or _jn(kp.parent):return None,"CE-POLICY-SIG-DENY"
   if ".chaos-engine-state" in kp.resolve().parts or not kp.exists():continue
   if (kb:=_rb(kp,65536)) is None:return None,"CE-POLICY-SIG-DENY"
   h.update(len(kb).to_bytes(4,"big")+kb)
   try:kd=json.loads(kb.decode("utf-8","replace"))
   except ValueError:continue
   for x in (kd if isinstance(kd,list) else ((kd.get("keys") or kd.get("public_keys") or ([kd["public_key"]] if "public_key" in kd else [])) if isinstance(kd,dict) else [])):
    try:pks.append(v) if isinstance(x,str) and len(v:=b64.b64decode(x.strip(),validate=True))==32 else None
    except Exception:pass
  dg=(st.st_dev,st.st_ino,st.st_size,hashlib.sha256(len(raw).to_bytes(4,"big")+raw).digest(),h.digest())
  if (hc:=_PC.get(str(p))) and hc[0]==dg:return hc[1],hc[2]
  doc,err=_jl(raw.decode("utf-8","replace")),""
  if doc is None:err="CE-POLICY-SIG-DENY"
  elif pks or doc.get("require_signed") is True or doc.get("schema_version")=="2.2" or "signature" in doc:
   sig,ok=doc.get("signature"),False
   if isinstance(sig,str) and sig.strip() and pks:
    try:
     from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey as K
     sb,msg=b64.b64decode(sig.strip(),validate=True),json.dumps({k:v for k,v in doc.items() if k not in {"signature","public_key"}},sort_keys=True,separators=(",",":")).encode()
     for kb in pks:
      try:K.from_public_bytes(kb).verify(sb,msg);ok=True;break
      except Exception:pass
    except Exception:pass
   if not ok:doc,err=None,"CE-POLICY-SIG-DENY"
  _PC[str(p)]=(dg,doc,err);return doc,err
 return None,""
def _orig(u):
 q=urlsplit(u);s=q.scheme.casefold()
 try:pt=q.port
 except ValueError:return ""
 return f"{s}://{f'[{q.hostname.casefold()}]' if ':' in q.hostname else q.hostname.casefold()}"+(f":{pt}" if pt and pt!=(443 if s=="https" else 80 if s=="http" else None) else "") if s and q.hostname else ""
_luhn=lambda g:13<=len(g)<=19 and g.isdigit() and sum((x*2-9 if (x:=int(c))>4 else x*2) if i%2 else int(c) for i,c in enumerate(reversed(g)))%10==0
def _env_chdir(sg):
 try:parts=shlex.split(sg)
 except ValueError:return None
 i=1 if parts and parts[0]=="command" else 0
 if i>=len(parts) or (parts[i]!="env" and not parts[i].endswith("/env")):return None
 i+=1;chdir=None
 while i<len(parts):
  a=parts[i]
  if a=="--":
   i+=1;break
  if a in {"-i","--ignore-environment","-0","--null","-v","--debug","-"}:
   i+=1;continue
  if a in {"-u","--unset","-S","--split-string","--argv0","-a","-C","--chdir"}:
   if i+1>=len(parts):return None
   if a in {"-C","--chdir"}:chdir=parts[i+1]
   i+=2;continue
  if a.startswith("--chdir="):
   chdir=a.split("=",1)[1];i+=1;continue
  if a.startswith("-C") and a!="-C" and not a.startswith("--"):
   chdir=a[2:];i+=1;continue
  if a.startswith(("--unset=","--split-string=","--argv0=")) or (a.startswith("-u") and a!="-u" and not a.startswith("--")):
   i+=1;continue
  if "=" in a and not a.startswith("-"):
   i+=1;continue
  if a.startswith("-"):return None
  break
 if chdir is None:return None
 return chdir," ".join(shlex.quote(p) for p in parts[i:])
def _is_git_rm_cached_only(seg,sl=None):
 if not seg or "$'" in seg:return False
 if sl is not None:
  if sl.has_command_substitution(seg):return False
  cl=sl.strip_safe_null_redirections(seg)
  if sl._UNQUOTED_REDIRECT_RE.search(sl.strip_shell_quotes(cl)):return False
 else:
  return False
 try:parts=shlex.split(cl)
 except ValueError:return False
 if not parts or Path(parts[0]).name.casefold() not in {"git","git.exe"}:return False
 i=1
 while i<len(parts):
  t=parts[i]
  if t in {"-C","--git-dir","--work-tree"}:i+=2;continue
  if t.startswith(("--git-dir=","--work-tree=")) or t in {"--no-pager","--literal-pathspecs"}:i+=1;continue
  break
 if i>=len(parts) or parts[i]!="rm":return False
 cached=False;ok_flags={"--cached","--force","-f","-r","--quiet","-q","--dry-run","-n","--ignore-unmatch"}
 for t in parts[i+1:]:
  if t=="--":break
  if t=="--cached":cached=True;continue
  if t in ok_flags or re.fullmatch(r"-[rfnq]+",t):continue
  if t.startswith("-") and t!="-":return False
 return cached
_WIN_SHELLS=frozenset({"powershell","pwsh","cmd"})
_is_win_shell=lambda tn:str(tn).casefold().removesuffix(".exe") in _WIN_SHELLS
_GH_SAFE_ENV=frozenset({"LANG","TZ","NO_COLOR","TERM","CI","GH_NO_UPDATE_NOTIFIER"})
def _is_gh_prose_cmd(seg,sl=None,tn=""):
 if not seg or sl is None or "\n" in seg or "\r" in seg or any(t in seg for t in (r'\"',"`","$(","<(",">(", "$'")):return False
 if sl.has_command_substitution(seg):return False
 cl=sl.strip_safe_null_redirections(seg)
 uq=sl.strip_shell_quotes(cl)
 _uqs=_G.get("_unquoted_shell_spans")
 if (any(c=="\\" and f for c,f in zip(cl,_uqs(cl))) if callable(_uqs) else "\\" in cl) or sl._UNQUOTED_REDIRECT_RE.search(uq) or re.search(r"(?:^|\s)#",uq):return False
 try:parts=shlex.split(cl)
 except ValueError:return False
 i=0
 while i<len(parts) and re.match(r"^[A-Za-z_]\w*=",parts[i]):
  ek=parts[i].split("=",1)[0]
  if ek not in _GH_SAFE_ENV and not ek.startswith(("LC_","CHAOS_ENGINE_")):return False
  if _R["pay"].search(parts[i]) or _R["bad"].search(parts[i]) or _R["agpl"].search(parts[i]) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(parts[i])):return False
  i+=1
 if i>=len(parts):return False
 exe=parts[i]
 if "/" in exe or "\\" in exe or exe.casefold() not in {"gh","gh.exe"}:return False
 if (exe.casefold()=="gh.exe" or _is_win_shell(tn)) and any(ch in seg for ch in ("\\","'","^","%","!")):return False
 i+=1
 while i<len(parts):
  t=parts[i]
  if t in {"-R","--repo"}:i+=2;continue
  if t.startswith("--repo=") or (t.startswith("-R") and len(t)>2):i+=1;continue
  break
 return i+1<len(parts) and parts[i].casefold() in {"pr","issue"} and parts[i+1].casefold() in {"review","comment","create","edit"}
def _unsafe_model_cmd_hit(raw_cmds,tn=""):
 sh=None if _is_win_shell(tn) else _G.get("_strip_safe_gh_data_heredocs");sl=_G.get("_policy") and _G["_policy"]("shell_lex")
 for c in raw_cmds:
  if not isinstance(c,str) or not c:continue
  sc=sh(c) if callable(sh) else c
  if not (_R["agpl"].search(sc) or _R["bad"].search(sc) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(sc))):continue
  segs=[s for s in (sl.split_raw_shell_segments(sc) if sl is not None else _R["sp"].split(sc)) if s.strip()]
  if not segs or not all(_is_gh_prose_cmd(s,sl,tn) for s in segs):return True
 return False
def _payment_submit_hit(raw_cmds,tn=""):
 sh=None if _is_win_shell(tn) else _G.get("_strip_safe_gh_data_heredocs");sl=_G.get("_policy") and _G["_policy"]("shell_lex")
 for c in raw_cmds:
  if not isinstance(c,str) or not c:continue
  sc=sh(c) if callable(sh) else c
  if not _R["pay"].search(sc):continue
  segs=[s for s in (sl.split_raw_shell_segments(sc) if sl is not None else _R["sp"].split(sc)) if s.strip()]
  if not segs or not all(_is_gh_prose_cmd(s,sl,tn) for s in segs):return True
 return False
def _state_delete_blocked(raw_cmds,cp,tn=""):
 sh=None if _is_win_shell(tn) else _G.get("_strip_safe_gh_data_heredocs");sl=_G.get("_policy") and _G["_policy"]("shell_lex")
 for c in raw_cmds:
  if not isinstance(c,str) or not c:continue
  sc=sh(c) if callable(sh) else c
  if not _R["sdl"].search(sc) or _is_stale_wt_index_lock_rm(sc,cp):continue
  segs=sl.split_raw_shell_segments(sc) if sl is not None else [sc]
  for seg in segs:
   if _R["sdl"].search(seg) and not _is_stale_wt_index_lock_rm(seg,cp):
    if sl is not None and _is_git_rm_cached_only(seg,sl):continue
    return True
 return False
def _is_stale_wt_index_lock_rm(cmds,cp):
 if not cmds or any(c in cmds for c in ";|&`\n\r><*?[$") or ".chaos-engine" in cmds:return False
 try:parts=shlex.split(cmds)
 except ValueError:return False
 if not parts or parts[0].rsplit("/",1)[-1] not in {"rm","unlink"}:return False
 ts,eo=[],False
 for tok in parts[1:]:
  if not eo and tok=="--":eo=True;continue
  if not eo and tok in {"-f","--force"}:continue
  if not eo and tok.startswith("-"):return False
  ts.append(tok)
 if len(ts)!=1 or ".." in Path(ts[0]).parts:return False
 p=Path(ts[0]) if Path(ts[0]).is_absolute() else cp/ts[0]
 if p.parent.parent.name!="worktrees" or p.parent.parent.parent.name!=".git":return False
 if (dg:=_rt("_ce_delete_guard","delete_guard.py")) is None:return False
 try:st=os.lstat(p)
 except OSError:return False
 return bool(dg._is_stale_git_index_lock(p,st.st_mode))
_BOUND_TOOLS=frozenset({"bash","shell","powershell","pwsh","shell_command","shellcommand","exec_command","execcommand","functions.exec","functions.exec_command","functions.shell_command","run_shell_command","runshellcommand","run_in_terminal","runinterminal","run_terminal_command","runterminalcommand","run_command","runcommand"})
_BOUND_LONG=frozenset({"mvn","mvnw","gradle","gradlew","npm","yarn","pnpm","cargo","playwright"})
_BOUND_INTER=frozenset({"pytest","py.test"})
_BOUND_DOCKER_OK=frozenset({"--version","-v","--help","-h","version","ps","images","info"})
_BOUND_HELP_FLAGS=frozenset({"--help","-h","--version","-version","-V"})
_BOUND_V_VERSION_TOOLS=frozenset({"mvn","mvnw","gradle","gradlew","npm","yarn","pnpm"})
_BOUND_SEC_K=("NotificationTimeoutSeconds","notificationTimeoutSeconds","timeout_seconds","timeoutSeconds")
_BOUND_MS_K=("timeout_ms","timeoutMs","yield_time_ms","yieldTimeMs")
_BOUND_RE_TO=re.compile(r"^(?:g?timeout)\s+(?:-[A-Za-z-]+(?:=\S+|\s+[^\s-]\S*)?\s+)*(\d+(?:\.\d+)?)([smhd]?)\s+(.+)$")
_BOUND_RE_PS=re.compile(r"\bWait-Job\b[^\n]*-Timeout\b|\$PSDefaultParameterValues",re.I)
_BOUND_RE_NI=re.compile(r"(?:^|\s)(?:<\s*/dev/null|<\s*NUL)(?=\s|$)|(?:^|\s)(?:--yes|-y|--no-input)(?=\s|$)|(?:^|\s)(?:CI=(?:1|true|yes)|CHAOS_ENGINE_NONINTERACTIVE=(?:1|true|yes)|CHAOS_ENGINE_NO_INPUT=1)(?=\s|$)",re.I)
_BOUND_RE_PY=re.compile(r"^python(?:3(?:\.\d+)?)?(?:\.exe)?$|^py(?:\.exe)?$")
_BOUND_RE_PY_TEST=re.compile(r"\b(?:import\s+(?:pytest|unittest)|from\s+(?:pytest|unittest)\s+import|(?:pytest|unittest)\.main\s*\(|__import__\s*\(\s*['\"](?:pytest|unittest)['\"]|importlib\.import_module\s*\(\s*['\"](?:pytest|unittest)['\"])")
_BOUND_RE_KW=re.compile(r"^(?:then|do|else|elif|if|while|until|!)\s+")
_BOUND_RE_DUR=re.compile(r"^(\d+(?:\.\d+)?)([smhd]?)$")
_BOUND_RE_REDIR_END=re.compile(r"\s+(?:\d*(?:>>?|>&|<&|<)\s*(?:/dev/null|NUL|\d+|-|[^\s|&;()<>'\"`]+)|&>>?\s*[^\s|&;()<>'\"`]+)$",re.I)
_BOUND_MULT={"":1,"s":1,"m":60,"h":3600,"d":86400}
_BOUND_SHELLS=frozenset({"sh","bash","zsh","dash","ash","ksh"})
_BOUND_SHELL_ARG=frozenset({"-o","+o","-O","+O","--rcfile","--init-file"})
_BOUND_PY_ARG=frozenset({"-W","-X","--check-hash-based-pycs"})
_BOUND_ENV_ARG=frozenset({"-u","-C","-a","-S","--unset","--chdir","--split-string","--argv0"})
_BOUND_SUDO_ARG=frozenset({"-u","-g","-C","-D","-h","-p","-r","-t","-U","--user","--group","--close-from","--chdir","--host","--prompt","--role","--type","--other-user"})
_BOUND_TIME_ARG=frozenset({"-f","-o","--format","--output"})
_BOUND_TO_ARG=frozenset({"-s","-k","--signal","--kill-after"})
def _strip_quoted_literals(text):
 out,i,n,q=[],0,len(text),""
 while i<n:
  ch=text[i]
  if q=="'":
   if ch=="'":q="";out.append("''")
   i+=1;continue
  if q=="$'":
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=="'":q="";out.append("''")
   i+=1;continue
  if q=='"':
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=='"':q="";out.append('""')
   i+=1;continue
  if ch=="\\" and i+1<n:out.append(ch);out.append(text[i+1]);i+=2;continue
  if text[i:i+2]=="$'":q="$'";i+=2;continue
  if ch in ("'",'"'):q=ch;i+=1;continue
  out.append(ch);i+=1
 return "".join(out)
def _extract_cmd_substs(text):
 found,i,n,q=[],0,len(text),""
 while i<n:
  ch=text[i]
  if q=="'":
   if ch=="'":q=""
   i+=1;continue
  if q=="$'":
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=="'":q=""
   i+=1;continue
  if ch=="\\" and i+1<n:i+=2;continue
  if not q and text[i:i+2]=="$'":q="$'";i+=2;continue
  if ch=='"':q="" if q=='"' else '"';i+=1;continue
  if ch=="'" and not q:q="'";i+=1;continue
  if text[i:i+2]=="$(":
   j,dp,iq=i+2,1,""
   while j<n and dp>0:
    c=text[j]
    if iq=="'":
     if c=="'":iq=""
    elif iq=="$'":
     if c=="\\" and j+1<n:j+=2;continue
     if c=="'":iq=""
    elif c=="\\" and j+1<n:j+=2;continue
    elif not iq and text[j:j+2]=="$'":iq="$'";j+=2;continue
    elif c=='"':iq="" if iq=='"' else '"'
    elif c=="'" and not iq:iq="'"
    elif not iq:
     if c=="(":dp+=1
     elif c==")":dp-=1
    j+=1
   if dp==0:found.append(text[i+2:j-1]);i=j;continue
  if ch=="`":
   j=i+1
   while j<n:
    if text[j]=="\\" and j+1<n:j+=2;continue
    if text[j]=="`":break
    j+=1
   if j<n:found.append(text[i+1:j]);i=j+1;continue
  i+=1
 return found
def _strip_trailing_redirs(s):
 ni=False
 s=s.strip()
 while s:
  m=_BOUND_RE_REDIR_END.search(s)
  if not m:break
  tail=m.group(0)
  prefix=s[:m.start()]
  if prefix.count("'")%2 or prefix.count('"')%2:break
  if re.search(r"<\s*(?:/dev/null|NUL)\b",tail,re.I):ni=True
  s=prefix.rstrip()
 return s,ni
def _strip_exe(name):
 n=str(name or "").replace("\\","/").rsplit("/",1)[-1].casefold()
 for ext in (".exe",".cmd",".bat"):
  if n.endswith(ext):return n[:-len(ext)]
 return n
def _strip_unquoted_comments(text):
 out,i,n,q=[],0,len(text),""
 while i<n:
  ch=text[i]
  if q=="'":
   out.append(ch)
   if ch=="'":q=""
   i+=1;continue
  if q=="$'":
   out.append(ch)
   if ch=="\\" and i+1<n:out.append(text[i+1]);i+=2;continue
   if ch=="'":q=""
   i+=1;continue
  if q=='"':
   out.append(ch)
   if ch=="\\" and i+1<n:out.append(text[i+1]);i+=2;continue
   if ch=='"':q=""
   i+=1;continue
  if ch=="\\" and i+1<n:out.append(ch);out.append(text[i+1]);i+=2;continue
  if text[i:i+2]=="$'":q="$'";out.append("$'");i+=2;continue
  if ch in ("'",'"'):q=ch;out.append(ch);i+=1;continue
  if ch=="#" and (i==0 or text[i-1] in " \t\r\n;|&(){}"):
   while i<n and text[i] not in "\r\n":i+=1
   continue
  out.append(ch);i+=1
 return "".join(out)
def _split_bound_segments(text):
 text=text.replace("\r\n","\n")
 segs,buf,i,n,q,dp=[],[],0,len(text),"",0
 while i<n:
  ch=text[i]
  if q=="'":
   buf.append(ch)
   if ch=="'":q=""
   i+=1;continue
  if q=="$'":
   buf.append(ch)
   if ch=="\\" and i+1<n:buf.append(text[i+1]);i+=2;continue
   if ch=="'":q=""
   i+=1;continue
  if q=='"':
   buf.append(ch)
   if ch=="\\" and i+1<n:buf.append(text[i+1]);i+=2;continue
   if ch=='"':q=""
   i+=1;continue
  if ch=="\\" and i+1<n:buf.append(ch);buf.append(text[i+1]);i+=2;continue
  if text[i:i+2]=="$'":q="$'";buf.append("$'");i+=2;continue
  if ch in ("'",'"'):q=ch;buf.append(ch);i+=1;continue
  if ch in "({":dp+=1;buf.append(ch);i+=1;continue
  if ch in ")}" and dp>0:dp-=1;buf.append(ch);i+=1;continue
  if dp==0 and text[i:i+2] in {"&&","||","|&"}:
   if (s:="".join(buf).strip()):segs.append(s)
   buf=[];i+=2;continue
  if dp==0 and ch in ";|\r\n":
   if (s:="".join(buf).strip()):segs.append(s)
   buf=[];i+=1;continue
  if dp==0 and ch=="&":
   prev=text[i-1] if i>0 else ""
   nxt=text[i+1] if i+1<n else ""
   tok_tail="".join(buf).rsplit(None,1)[-1] if "".join(buf).strip() else ""
   if prev in "><" or nxt==">" or "://" in tok_tail:
    buf.append(ch);i+=1;continue
   if (s:="".join(buf).strip()):segs.append(s)
   buf=[];i+=1;continue
  buf.append(ch);i+=1
 if (s:="".join(buf).strip()):segs.append(s)
 return segs
def _unwrap_grouping(s):
 s=s.strip()
 outer_ni=False
 while len(s)>=2:
  s2,ni=_strip_trailing_redirs(s)
  if ni:outer_ni=True
  s=s2
  if len(s)>=2 and ((s[0]=="(" and s[-1]==")") or (s[0]=="{" and s[-1]=="}")):
   opener,closer,depth,q=s[0],s[-1],0,""
   ok=True
   i=0
   while i<len(s):
    ch=s[i]
    if q=="'":
     if ch=="'":q=""
    elif q=='"':
     if ch=="\\" and i+1<len(s):i+=2;continue
     if ch=='"':q=""
    elif ch=="\\" and i+1<len(s):i+=2;continue
    elif ch in ("'",'"'):q=ch
    elif ch==opener:depth+=1
    elif ch==closer:
     depth-=1
     if depth==0 and i<len(s)-1:ok=False;break
    i+=1
   if ok and depth==0:
    inner=s[1:-1].strip()
    if opener=="{" and inner.endswith(";"):inner=inner[:-1].strip()
    s=inner;continue
  break
 return s,outer_ni
def _native_timeout_ok(ev,d,max_s):
 for s in (d,ev):
  if not isinstance(s,dict):continue
  for k in _BOUND_SEC_K:
   v=s.get(k)
   if _on(v) and 1<=v<=max_s:return True
  for k in _BOUND_MS_K:
   v=s.get(k)
   if _on(v) and 1<=v<=max_s*1000:return True
  v=s.get("timeout")
  if _on(v) and ((1<=v<=max_s) or (1000<=v<=max_s*1000)):return True
 return False
def _is_bound_exempt(ev,d):
 return any(isinstance(s,dict) and any(s.get(k) is True for k in ("IsDaemon","isDaemon","run_in_background","runInBackground")) for s in (d,ev))
def _strip_cmd_prefix(toks):
 toks=list(toks)
 i=0
 while i<len(toks):
  t=toks[i]
  if "=" in t and not t.startswith("-") and re.match(r"^[A-Za-z_]\w*=",t):i+=1;continue
  b=_strip_exe(t)
  if b in {"exec","nohup","setsid","command","builtin","time"}:
   i+=1
   while i<len(toks):
    a=toks[i]
    if a=="--":i+=1;break
    if b=="exec" and a=="-a":i+=2;continue
    if b=="time" and a in _BOUND_TIME_ARG:i+=2;continue
    if b=="time" and a.startswith(("--format=","--output=")):i+=1;continue
    if b=="exec" and a.startswith("-") and not a.startswith("--") and set(a[1:])<=set("cl"):i+=1;continue
    if b=="setsid" and (a in {"--ctty","--fork","--wait"} or (a.startswith("-") and not a.startswith("--") and set(a[1:])<=set("cfw"))):i+=1;continue
    if b=="time" and a.startswith("-") and not a.startswith("--") and set(a[1:])<=set("pvaq"):i+=1;continue
    if a in {"-p","-v","-V"}:i+=1;continue
    break
   continue
  if b=="env":
   i+=1
   while i<len(toks):
    a=toks[i]
    if a=="--":i+=1;break
    if a in {"-S","--split-string"} or (a.startswith("-") and not a.startswith("--") and a.endswith("S")):
     if i+1<len(toks):
      try:extra=shlex.split(toks[i+1])
      except ValueError:extra=toks[i+1].split()
      toks=toks[:i+2]+extra+toks[i+2:];i+=2;continue
     i+=1;continue
    if a.startswith("--split-string="):
     try:extra=shlex.split(a.split("=",1)[1])
     except ValueError:extra=a.split("=",1)[1].split()
     toks=toks[:i+1]+extra+toks[i+1:];i+=1;continue
    if a.startswith("-") and not a.startswith("--") and "S" in a[1:]:
     raw_s=a[a.find("S")+1:]
     try:extra=shlex.split(raw_s)
     except ValueError:extra=raw_s.split()
     toks=toks[:i+1]+extra+toks[i+1:];i+=1;continue
    if a in _BOUND_ENV_ARG:i+=2;continue
    if a.startswith("-") or ("=" in a and re.match(r"^[A-Za-z_]\w*=",a)):i+=1;continue
    break
   continue
  if b=="sudo":
   i+=1
   while i<len(toks):
    a=toks[i]
    if a=="--":i+=1;break
    if a in _BOUND_SUDO_ARG:i+=2;continue
    if a.startswith("-") or ("=" in a and re.match(r"^[A-Za-z_]\w*=",a)):i+=1;continue
    break
   continue
  if b in {"nice","stdbuf"}:
   i+=1
   while i<len(toks):
    a=toks[i]
    if a=="--":i+=1;break
    if a in {"-n","-i","-o","-e"}:i+=2;continue
    if a.startswith("-"):i+=1;continue
    break
   continue
  break
 return toks[i:]
def _parse_pos_sec(raw):
 try:v=float(raw)
 except (TypeError,ValueError):return None
 return v if (math.isfinite(v) and 1<=v<=600) else None
def _net_timeout_status(hd,rest):
 flags=("--max-time","-m") if hd=="curl" else ("--timeout","-T")
 seen=False
 i=0
 while i<len(rest):
  t=rest[i]
  if t=="--":break
  if t in flags:
   if i+1>=len(rest) or _parse_pos_sec(rest[i+1]) is None:return "invalid"
   seen=True;i+=2;continue
  matched=False
  for f in flags:
   if t.startswith(f+"="):
    if _parse_pos_sec(t.split("=",1)[1]) is None:return "invalid"
    seen=True;matched=True;break
   if len(f)==2 and t.startswith(f) and len(t)>2:
    if _parse_pos_sec(t[2:]) is None:return "invalid"
    seen=True;matched=True;break
  if matched:i+=1;continue
  i+=1
 return "ok" if seen else "missing"
def _is_real_tool_py(tok,cwd):
 if not tok:return False
 norm=tok.replace("\\","/")
 if norm.rsplit("/",1)[-1].casefold()!="tool.py":return False
 if "/" not in norm:
  return (cwd/"tool.py").is_file() or (cwd/"harness"/"tool.py").is_file() or (cwd/".chaos-engine"/"tool.py").is_file()
 try:
  raw_p=tok if os.path.isabs(tok) else os.path.join(str(cwd),tok)
  cand=os.path.realpath(raw_p)
  if not os.path.isfile(cand):return False
  allowed={os.path.realpath(_G["_HOOKS_DIR_G04"].parent/"tool.py"),os.path.realpath(cwd/"harness"/"tool.py"),os.path.realpath(cwd/".chaos-engine"/"tool.py")}
  hm=_G["_ce_safe_home"]()
  if hm:
   base=Path(hm)/".local"/"share"/"chaos-engine"
   allowed.add(os.path.realpath(base/"current"/"tool.py"))
   pr=os.path.realpath(base/"payload")
   if os.path.isdir(pr):
    cp_p=Path(cand)
    if cp_p.name=="tool.py" and len(cp_p.parts)>=2 and os.path.realpath(cp_p.parent.parent)==pr:return True
  return cand in allowed
 except OSError:
  return False
def _parse_timeout_cmd(core):
 if not core or _strip_exe(core[0]) not in {"timeout","gtimeout"}:return None
 i=1
 while i<len(core):
  a=core[i]
  if a=="--":i+=1;break
  if a in _BOUND_TO_ARG:i+=2;continue
  if a.startswith(("--signal=","--kill-after=")) or (a.startswith(("-s","-k")) and len(a)>2):i+=1;continue
  if a.startswith("-"):i+=1;continue
  break
 if i+1>=len(core):return None
 m=_BOUND_RE_DUR.match(core[i])
 if not m:return None
 dur=float(m.group(1))*_BOUND_MULT.get(m.group(2),1)
 return dur,m.group(0),core[i+1:]
def _leading_help_flag(rest,hd=""):
 if not rest:return False
 return all(t in _BOUND_HELP_FLAGS or (t=="-v" and hd in _BOUND_V_VERSION_TOOLS) for t in rest)
def _tool_py_run_info(core):
 if not core:return "",[]
 hd=_strip_exe(core[0])
 if hd=="tool.py" and len(core)>=2 and core[1]=="run":return core[0],core[2:]
 if _BOUND_RE_PY.match(hd):
  j=1
  while j<len(core) and core[j].startswith("-") and core[j]!="-m":j+=1
  if j+1<len(core) and core[j].replace("\\","/").rsplit("/",1)[-1].casefold()=="tool.py" and core[j+1]=="run":
   return core[j],core[j+2:]
 return "",[]
def _unwrap_shell_gradle(toks):
 if not toks or _strip_exe(toks[0]) not in _BOUND_SHELLS:return toks
 i,rest=0,toks[1:]
 while i<len(rest):
  a=rest[i]
  if a=="--":i+=1;break
  if a in _BOUND_SHELL_ARG:i+=2;continue
  if a.startswith(("--rcfile=","--init-file=")):i+=1;continue
  if a=="-c" or (a.startswith("-") and not a.startswith("--") and "c" in a[1:]):return toks
  if a.startswith("-"):i+=1;continue
  break
 return rest[i:] if i<len(rest) and _strip_exe(rest[i]) in {"gradle","gradlew"} else toks
def _gradle_daemon_err(toks):
 toks=_unwrap_shell_gradle(toks)
 if not toks or (hd:=_strip_exe(toks[0])) not in {"gradle","gradlew"}:return ""
 rest=toks[1:]
 if _leading_help_flag(rest,hd):return ""
 opts=rest[:rest.index("--")] if "--" in rest else rest
 if "--stop" in opts:return ""
 last=next((t for t in reversed(opts) if t in {"--no-daemon","--daemon"}),"")
 return "" if last=="--no-daemon" else 'CE-CMD-BOUND-001: gradle/gradlew requires `--no-daemon` (or `--stop`) to prevent orphaned daemon FD stalls; also verify `test -x "$JAVA_HOME/bin/javac"`.'
def _check_gradle_nested(toks,depth=0):
 if depth>4 or not toks:return ""
 if (ge:=_gradle_daemon_err(toks)):return ge
 inner=_extract_shell_inner(toks)
 if not inner:return ""
 for seg in _split_bound_segments(_strip_unquoted_comments(inner)):
  s,_=_unwrap_grouping(seg)
  while s and (m:=_BOUND_RE_KW.match(s)):s,_=_unwrap_grouping(s[m.end():].lstrip())
  if not s:continue
  try:stoks=shlex.split(s)
  except ValueError:stoks=s.split()
  if (ge:=_check_gradle_nested(_strip_cmd_prefix(stoks),depth+1)):return ge
 return ""
def _check_tool_py_run(scr,rest,cwd):
 if not _is_real_tool_py(scr,cwd):return False,""
 inner_watch=False
 if "--" in rest:
  di=rest.index("--")
  opts,inner=rest[:di],rest[di+1:]
  ic=_strip_cmd_prefix(inner)
  if (ge:=_check_gradle_nested(ic)):return True,ge
  _,_,inner_watch=_bound_target(ic)
 else:
  opts=rest
 max_s=1800 if inner_watch else 600
 i=0
 while i<len(opts):
  t=opts[i]
  val=None
  if t=="--timeout":
   if i+1>=len(opts):return True,f"CE-CMD-BOUND-001: `tool.py run --timeout` missing value."
   val=opts[i+1];i+=2
  elif t.startswith("--timeout="):
   val=t.split("=",1)[1];i+=1
  else:
   i+=1;continue
  try:num=float(val)
  except (TypeError,ValueError):num=float("nan")
  if not math.isfinite(num) or not (1<=num<=max_s):
   return True,f"CE-CMD-BOUND-001: `tool.py run --timeout {val}` outside 1..{max_s}s."
 return True,""
def _extract_shell_inner(core):
 if not core:return ""
 hd=_strip_exe(core[0])
 rest=core[1:]
 if hd in _BOUND_SHELLS:
  i=0
  while i<len(rest):
   a=rest[i]
   if a=="--":break
   if a in _BOUND_SHELL_ARG:i+=2;continue
   if a.startswith(("--rcfile=","--init-file=")):i+=1;continue
   if a=="-c" or (a.startswith("-") and not a.startswith("--") and "c" in a[1:]):
    return rest[i+1] if i+1<len(rest) else ""
   if not a.startswith("-"):break
   i+=1
 if hd=="cmd":
  for i,a in enumerate(rest):
   if a.casefold() in {"/c","/k"} and i+1<len(rest):return " ".join(rest[i+1:])
 if hd in {"powershell","pwsh"}:
  for i,a in enumerate(rest):
   if a.casefold() in {"-command","-c"} and i+1<len(rest):return " ".join(rest[i+1:])
 return ""
def _bound_target(toks):
 if not toks:return "",False,False
 toks=_unwrap_shell_gradle(toks)
 hd=_strip_exe(toks[0])
 rest=toks[1:]
 if hd not in _BOUND_SHELLS and not _BOUND_RE_PY.match(hd) and _leading_help_flag(rest,hd):
  return "",False,False
 if hd in _BOUND_INTER:return hd,True,False
 if hd in _BOUND_LONG:return hd,False,False
 if hd=="docker":return ("",False,False) if (not rest or rest[0].casefold() in _BOUND_DOCKER_OK) else ("docker",False,False)
 if hd=="go" and rest and rest[0]=="test":return "go test",False,False
 if hd in {"curl","wget"}:
  st=_net_timeout_status(hd,rest)
  if st=="ok":return "",False,False
  return (f"{hd} (invalid timeout)" if st=="invalid" else hd),False,False
 if _BOUND_RE_PY.match(hd):
  j=0
  while j<len(rest):
   a=rest[j]
   if a in _BOUND_PY_ARG:j+=2;continue
   if a.startswith("--check-hash-based-pycs="):j+=1;continue
   if a.startswith("-") and a not in {"-m","-c"} and not (a.startswith("-m") and len(a)>2):j+=1;continue
   break
  if j<len(rest) and rest[j].startswith("-m"):
   mod=rest[j][2:] if len(rest[j])>2 else (rest[j+1] if j+1<len(rest) else "")
   if mod.casefold() in {"pytest","unittest"}:return f"python -m {mod}",True,False
  if j+1<len(rest) and rest[j]=="-c":
   code=rest[j+1]
   if _BOUND_RE_PY_TEST.search(code):return "python -c (test)",True,False
   return "",False,False
  if j<len(rest) and rest[j] in _BOUND_HELP_FLAGS:return "",False,False
  if j<len(rest):
   scr=rest[j].replace("\\","/").rsplit("/",1)[-1].casefold()
   if scr in {"install.py","wizard.py"}:return scr,True,False
   if scr in {"check_repo_hygiene.py","run_test_shard.py"}:return scr,False,False
 elif hd in {"install.py","wizard.py"}:return hd,True,False
 elif hd in {"check_repo_hygiene.py","run_test_shard.py"}:return hd,False,False
 if hd=="gh" and len(rest)>=2:
  if rest[0]=="run" and rest[1]=="watch":return "gh run watch",False,True
  if rest[0]=="pr" and rest[1]=="checks" and "--watch" in rest:return "gh pr checks --watch",False,True
 return "",False,False
def _check_bound_segment(ev,d,s,cwd,depth=0,ps_bounded=False,outer_ni=False):
 if depth>4:return ""
 for sub_c in _extract_cmd_substs(s):
  if (r:=_check_bound_segment(ev,d,sub_c,cwd,depth+1,False,False)):return r
 s,g_ni=_unwrap_grouping(s)
 outer_ni=outer_ni or g_ni
 while s and (m:=_BOUND_RE_KW.match(s)):
  s,k_ni=_unwrap_grouping(s[m.end():].lstrip())
  outer_ni=outer_ni or k_ni
 if not s:return ""
 sub_segs=_split_bound_segments(s)
 if len(sub_segs)>1:
  for sub in sub_segs:
   if (r:=_check_bound_segment(ev,d,sub,cwd,depth+1,ps_bounded,outer_ni)):return r
  return ""
 if ps_bounded and s.lstrip().casefold().startswith("start-job"):return ""
 unq=_strip_quoted_literals(s)
 if _BOUND_RE_PS.search(unq):return ""
 try:toks=shlex.split(s)
 except ValueError:toks=s.split()
 core=_strip_cmd_prefix(toks)
 if not core:return ""
 if _strip_exe(core[0])=="start-job" and (bm:=re.search(r"\{(.+)\}",s,re.S)):
  return _check_bound_segment(ev,d,bm.group(1),cwd,depth+1,False,outer_ni)
 inner=_extract_shell_inner(core)
 if inner:
  return _check_bound_segment(ev,d,inner,cwd,depth+1,ps_bounded,outer_ni)
 scr,tr_rest=_tool_py_run_info(core)
 if scr:
  trusted,err=_check_tool_py_run(scr,tr_rest,cwd)
  if trusted:return err
  if "--" in tr_rest:
   sub_cmd=shlex.join(tr_rest[tr_rest.index("--")+1:])
   if _check_bound_segment(ev,d,sub_cmd,cwd,depth+1,ps_bounded,outer_ni):
    return f"CE-CMD-BOUND-001: untrusted `tool.py run` path `{scr}`; use repo/payload `tool.py`."
 if (tp:=_parse_timeout_cmd(core)) is not None:
  dur,dur_lbl,rest_to=tp
  inner_toks=_strip_cmd_prefix(rest_to)
  if (ge:=_check_gradle_nested(inner_toks)):return ge
  lbl_i,inter_i,w_inner=_bound_target(inner_toks)
  max_s=1800 if w_inner else 600
  if not (1<=dur<=max_s):
   return f"CE-CMD-BOUND-001: timeout {dur_lbl} outside 1..{max_s}s; use `tool.py run --timeout {min(max_s,300)} -- <cmd>`."
  if inter_i and not (outer_ni or _BOUND_RE_NI.search(unq)):
   return f"CE-CMD-BOUND-001: interactive-prone `{lbl_i}` needs non-interactive stdin; wrap with `tool.py run --timeout {min(max_s,300)} -- <cmd>` (or add `< /dev/null`)."
  return ""
 if (ge:=_gradle_daemon_err(core)):return ge
 lbl,inter,w_flag=_bound_target(core)
 if not lbl:return ""
 eff_max=1800 if w_flag else 600
 if "(invalid timeout)" in lbl:
  return f"CE-CMD-BOUND-001: `{lbl}` requires a finite timeout in 1..{eff_max}s."
 if inter and not (outer_ni or _BOUND_RE_NI.search(unq)):
  return f"CE-CMD-BOUND-001: interactive-prone `{lbl}` needs non-interactive stdin; wrap with `tool.py run --timeout {min(eff_max,300)} -- <cmd>` (or add `< /dev/null`)."
 if not _native_timeout_ok(ev,d,eff_max):
  return f"CE-CMD-BOUND-001: unbounded `{lbl}` requires a timeout <= {eff_max}s; wrap with `tool.py run --timeout {min(eff_max,300)} -- <cmd>` (or `timeout {min(eff_max,300)} ...`)."
 return ""
_BOUND_HEREDOC_EXEC=frozenset({"sh","bash","zsh","dash","ash","ksh","pwsh","powershell","eval","env","sudo","xargs","ssh"})
def _unescape_hd_bt(body):
 if "\\" not in body:return body
 out,i,n=[],0,len(body)
 while i<n:
  if body[i]=="\\" and i+1<n and body[i+1] in "\\`$":out.append(body[i+1]);i+=2;continue
  out.append(body[i]);i+=1
 return "".join(out)
def _split_case_clauses(body):
 clauses,buf,q,i,n=[],[],"",0,len(body)
 while i<n:
  ch=body[i]
  if q=="'":
   buf.append(ch)
   if ch=="'":q=""
   i+=1;continue
  if q=="$'":
   buf.append(ch)
   if ch=="\\" and i+1<n:buf.append(body[i+1]);i+=2;continue
   if ch=="'":q=""
   i+=1;continue
  if q=='"':
   buf.append(ch)
   if ch=="\\" and i+1<n:buf.append(body[i+1]);i+=2;continue
   if ch=='"':q=""
   i+=1;continue
  if ch=="\\" and i+1<n:buf.append(ch);buf.append(body[i+1]);i+=2;continue
  if body[i:i+2]=="$'":q="$'";buf.append("$'");i+=2;continue
  if ch in ("'",'"'):q=ch;buf.append(ch);i+=1;continue
  if body[i:i+3]==";;&":
   clauses.append("".join(buf));buf=[];i+=3;continue
  if body[i:i+2] in (";;",";&"):
   clauses.append("".join(buf));buf=[];i+=2;continue
  if body[i:i+4]=="esac" and (i==0 or not (body[i-1].isalnum() or body[i-1]=="_")) and (i+4==n or not (body[i+4].isalnum() or body[i+4]=="_")):
   clauses.append("".join(buf));buf=[];i+=4;continue
  buf.append(ch);i+=1
 if buf:clauses.append("".join(buf))
 return clauses
def _strip_case_pattern(s):
 q,i,n,saw_inner_open="",0,len(s),False
 lead_open=s.startswith("(")
 while i<n:
  ch=s[i]
  if q=="'":
   if ch=="'":q=""
   i+=1;continue
  if q=="$'":
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=="'":q=""
   i+=1;continue
  if q=='"':
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=='"':q=""
   i+=1;continue
  if ch=="\\" and i+1<n:i+=2;continue
  if s[i:i+2]=="$'":q="$'";i+=2;continue
  if ch in ("'",'"'):q=ch;i+=1;continue
  if ch=="(" and not (lead_open and i==0):saw_inner_open=True
  if ch==")":
   return s[i+1:].strip() if not saw_inner_open else s
  i+=1
 return s
def _extract_case_bodies(text):
 out=[]
 body=re.sub(r"""\bcase\s+(?:'[^']*'|"[^"]*"|\$'(?:\\.|[^'\\])*'|\S+)\s+in\b""",";;",text)
 for cl in _split_case_clauses(body):
  s=cl.strip()
  if not s:continue
  s=_strip_case_pattern(s)
  if s:out.append(s)
 return out
def _extract_heredoc_substs(body):
 found,i,n=[],0,len(body)
 while i<n:
  ch=body[i]
  if ch=="\\" and i+1<n and body[i+1] in "$`\\":i+=2;continue
  if body[i:i+2]=="$(":
   j,dp,iq=i+2,1,""
   while j<n and dp>0:
    c=body[j]
    if iq=="'":
     if c=="'":iq=""
    elif iq=="$'":
     if c=="\\" and j+1<n:j+=2;continue
     if c=="'":iq=""
    elif c=="\\" and j+1<n:j+=2;continue
    elif not iq and body[j:j+2]=="$'":iq="$'";j+=2;continue
    elif c=='"':iq="" if iq=='"' else '"'
    elif c=="'" and not iq:iq="'"
    elif not iq:
     if c=="#" and (j==i+2 or body[j-1] in " \t\r\n;|&(){}"):
      while j<n and body[j]!="\n":j+=1
      continue
     if c=="(":dp+=1
     elif c==")":dp-=1
    j+=1
   if dp==0:
    seg=body[i+2:j-1]
    found.append(seg)
    if re.search(r"\bcase\b",seg):
     found.extend(_extract_case_bodies(seg))
     found.extend(_extract_case_bodies(body[j:]))
    i=j;continue
   found.append(body[i+2:]);break
  if ch=="`":
   j=i+1
   while j<n:
    if body[j]=="\\" and j+1<n:j+=2;continue
    if body[j]=="`":break
    j+=1
   if j<n:
    u=_unescape_hd_bt(body[i+1:j])
    found.append(u)
    if "`" in u or "$(" in u:found.extend(_extract_heredoc_substs(u))
    i=j+1;continue
   found.append(_unescape_hd_bt(body[i+1:]));break
  i+=1
 return found
def _parse_hd_delim(ln,pos):
 n=len(ln)
 strip_tabs=False
 if pos<n and ln[pos]=="-":strip_tabs=True;pos+=1
 while pos<n and ln[pos] in " \t":pos+=1
 parts,quoted,j=[],False,pos
 while j<n and ln[j] not in " \t\r\n;|&<>()":
  c=ln[j]
  if c=="'":
   quoted=True;j+=1
   while j<n and ln[j]!="'":parts.append(ln[j]);j+=1
   if j<n:j+=1
  elif c=='"':
   quoted=True;j+=1
   while j<n and ln[j]!='"':
    if ln[j]=="\\" and j+1<n and ln[j+1] in '"\\$`':parts.append(ln[j+1]);j+=2;continue
    parts.append(ln[j]);j+=1
   if j<n:j+=1
  elif c=="\\" and j+1<n and ln[j+1] not in "\r\n":
   quoted=True;parts.append(ln[j+1]);j+=2
  else:
   parts.append(c);j+=1
 return ("".join(parts),strip_tabs,quoted,j)
def _scan_line_heredocs(ln):
 specs,q,i,n=[],"",0,len(ln)
 while i<n:
  ch=ln[i]
  if q=="'":
   if ch=="'":q=""
   i+=1;continue
  if q=="$'":
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=="'":q=""
   i+=1;continue
  if q=='"':
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=='"':q=""
   i+=1;continue
  if ch=="\\" and i+1<n:i+=2;continue
  if ln[i:i+2]=="$'":q="$'";i+=2;continue
  if ch in ("'",'"'):q=ch;i+=1;continue
  if ch=="#" and (i==0 or ln[i-1] in " \t;|&(){}"):break
  if ln[i:i+2]=="<<" and ln[i:i+3]!="<<<":
   delim,strip_tabs,quoted,end_j=_parse_hd_delim(ln,i+2)
   if delim:
    specs.append((delim,strip_tabs,quoted))
    i=end_j;continue
  i+=1
 return specs
def _line_ends_with_continuation(ln):
 s=_strip_unquoted_comments(ln).rstrip("\r\n")
 if not s.endswith("\\"):return False
 q,i,n="",0,len(s)
 while i<n:
  ch=s[i]
  if q=="'":
   if ch=="'":q=""
   i+=1;continue
  if q=="$'":
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=="'":q=""
   i+=1;continue
  if q=='"':
   if ch=="\\" and i+1<n:i+=2;continue
   if ch=='"':q=""
   i+=1;continue
  if ch=="\\" and i+1<n:i+=2;continue
  if s[i:i+2]=="$'":q="$'";i+=2;continue
  if ch in ("'",'"'):q=ch;i+=1;continue
  i+=1
 if q in ("'","$'"):return False
 bs=0
 for ch in reversed(s):
  if ch=="\\":bs+=1
  else:break
 return bs%2==1
def _strip_leading_redirs(toks):
 i,n=0,len(toks)
 while i<n:
  t=toks[i]
  if re.match(r"^(?:\d*<<-?|\d*[<>]{1,2}|&>|>&)$",t):i+=2;continue
  if re.match(r"^(?:\d*<<-?|\d*[<>]{1,2}|&>|>&)\S",t):i+=1;continue
  break
 return toks[i:]
def _unwrap_exec_core(core):
 while core:
  prev=len(core)
  if (tp:=_parse_timeout_cmd(core)) is not None:
   nxt=_strip_cmd_prefix(tp[2])
   if len(nxt)<prev:core=nxt;continue
  scr,tr=_tool_py_run_info(core)
  if scr and "--" in tr:
   nxt=_strip_cmd_prefix(tr[tr.index("--")+1:])
   if len(nxt)<prev:core=nxt;continue
  if len(core)>=3 and _strip_exe(core[0]) in {"chaos-engine","chaosengine"} and core[1]=="tool" and core[2]=="run" and "--" in core[3:]:
   nxt=_strip_cmd_prefix(core[core.index("--",3)+1:])
   if len(nxt)<prev:core=nxt;continue
  break
 return core
def _iter_mcp_segments(text,depth=0):
 if not text:return
 if depth>4:
  if text.strip():yield (text,False)
  return
 for seg in _split_bound_segments(_strip_unquoted_comments(text)):
  s,_=_unwrap_grouping(seg)
  while s and (m:=_BOUND_RE_KW.match(s)):
   s,_=_unwrap_grouping(s[m.end():].lstrip())
  if not s:continue
  if s!=seg and len(_split_bound_segments(_strip_unquoted_comments(s)))>1:
   yield from _iter_mcp_segments(s,depth+1);continue
  for sub in _extract_cmd_substs(s):
   yield from _iter_mcp_segments(sub,depth+1)
  try:toks=shlex.split(s)
  except ValueError:toks=s.split()
  inner=_extract_shell_inner(_unwrap_exec_core(_strip_cmd_prefix(toks)))
  if inner:
   yield from _iter_mcp_segments(inner,depth+1);continue
  yield (s,True)
def _heredoc_exec_kind(ln):
 cleaned=_strip_unquoted_comments(ln)
 kind=""
 for seg in _split_bound_segments(cleaned):
  s,_=_unwrap_grouping(seg)
  while s and (m:=_BOUND_RE_KW.match(s)):
   s,_=_unwrap_grouping(s[m.end():].lstrip())
  s=s.lstrip("({ \t")
  if not s:continue
  try:toks=shlex.split(s)
  except ValueError:toks=s.split()
  while toks:
   nxt=_strip_cmd_prefix(_strip_leading_redirs(toks))
   if len(nxt)>=len(toks):break
   toks=nxt
  core=_unwrap_exec_core(toks)
  if not core:continue
  hd=_strip_exe(core[0])
  if hd in _BOUND_HEREDOC_EXEC:return "shell"
  if _BOUND_RE_PY.match(hd):kind="python"
  elif hd in {"node","perl","ruby"} and not kind:kind="script"
 return kind
def _strip_heredocs(text,keep_script_body=False):
 if "<<" not in text:return text,[]
 lines=text.splitlines(keepends=True)
 out,extra,i,n=[],[],0,len(lines)
 while i<n:
  hdr_lines=[lines[i]]
  i+=1
  while _line_ends_with_continuation(hdr_lines[-1]) and i<n:
   hdr_lines[-1]=hdr_lines[-1].rstrip("\r\n")[:-1]
   hdr_lines.append(lines[i])
   i+=1
  ln="".join(hdr_lines)
  specs=_scan_line_heredocs(ln)
  exec_kind=_heredoc_exec_kind(ln) if specs else ""
  out.append(ln)
  for delim,strip_tabs,quoted in specs:
   body_lines,matched=[],False
   while i<n:
    bln=lines[i]
    cand=bln.rstrip("\r\n")
    if strip_tabs:cand=cand.lstrip("\t")
    i+=1
    if cand==delim:matched=True;break
    body_lines.append(bln)
   if not matched:
    out.extend(body_lines)
    continue
   body="".join(body_lines)
   if exec_kind=="shell" and body.strip():
    extra.append(body)
   elif exec_kind=="python" and _BOUND_RE_PY_TEST.search(body):
    extra.append("pytest")
   elif not quoted and body:
    extra.extend(_extract_heredoc_substs(body))
   if keep_script_body and exec_kind in {"python","script"} and body.strip():
    extra.append(body)
 return "".join(out),extra
def _check_cmd_bound(ev,tn,d,raw_cmds,cwd):
 if not raw_cmds or str(tn or "").strip().casefold() not in _BOUND_TOOLS or _is_bound_exempt(ev,d):return ""
 for raw in raw_cmds:
  if not isinstance(raw,str) or not raw.strip():continue
  no_hd,hd_extra=_strip_heredocs(raw)
  cleaned=_strip_unquoted_comments(no_hd)
  ps_bounded=bool(_BOUND_RE_PS.search(_strip_quoted_literals(cleaned)))
  for sub_c in hd_extra:
   sub_clean=_strip_unquoted_comments(sub_c)
   for seg in _split_bound_segments(sub_clean):
    if (r:=_check_bound_segment(ev,d,seg,cwd,1,False,False)):return r
  for seg in _split_bound_segments(cleaned):
   if (r:=_check_bound_segment(ev,d,seg,cwd,0,ps_bounded,False)):return r
 return ""
def check_event(ev,tn,ti,raw_cmds,cwd):
 d,cp=(ti if isinstance(ti,dict) else {}),Path(cwd);cmds="\n".join(c for c in raw_cmds if isinstance(c,str))
 if cmds and os.environ.get("CHAOS_ENGINE_REQUIRE_SCHEDULER","").strip() in {"1","true","yes"}:
  _sc=os.environ.get("CHAOS_ENGINE_SCHEDULER","").strip() or "gpusched"
  if not all((tk:=re.split(r"\s+",sg.strip())[0] if sg.strip() else "")==_sc or tk.endswith("/"+_sc) for sg in re.split(r"(?:&&|\|\||[;\n|&])",cmds) if sg.strip() and not sg.lstrip().startswith("#")):return "CE-SCHEDULER-001"
 ps,wr=_tgt(tn,ti);add=_add(ti) if wr else "";_svg_act=bool(add and any(_sl(p).casefold().endswith(".svg") for p in ps) and _SVG_ACT_RE.search(add));_wadd=add if (add and (not ps or _svg_act or not all(_R["dt"].search(_sl(p)) for p in ps))) else "";nb=cmds+("\n"+_wadd if _wadd else "")
 if any(_oi(s.get("max_approvals")) and s["max_approvals"]>1 for s in (d,ev)):return "CE-MCP-LEASE-001"
 if cmds and _R["svc"].search(cmds):
  for _c in (c for c in raw_cmds if isinstance(c,str) and c.strip()):
   _nh,_he=_strip_heredocs(_c,keep_script_body=True)
   for _sg,_tt in (*_iter_mcp_segments(_nh),*(t for _e in _he for t in _iter_mcp_segments(_e))):
    if _R["svc"].search(_sg) and any((x:=m.group(1).strip("[]").casefold()) not in {"127.0.0.1","localhost","::1"} and not x.startswith("$") and not (_tt and _R["tls"].search(_sg)) for m in _R["bnd"].finditer(_sg)):return "CE-MCP-LOOPBACK-001"
  if any(not m.group(1).startswith(("$","%")) and len(m.group(1))<16 for m in _R["ber"].finditer(cmds)):return "CE-MCP-BEARER-001"
 if not (_R["lse"].search(cmds) or any(str(s.get(k) or "").strip() for s in (d,ev) for k in ("lease_id","lease_token","approval_token","approval_id"))) and any(_R["mut"].search(t) for t in (tn,cmds)):return "CE-MCP-LEASE-001"
 if r:=(next((x for p in ps if (x:=_cfg(p,add))),"") if wr else "") or next((x for c in raw_cmds if isinstance(c,str) for m in _R["shc"].finditer(c) if (x:=_cfg(m.group(1),c))),""):return r
 rs=_roots(cp);rt=rs[0]
 if any(k in d or k in ev for k in ("causation_depth","causation_chain","code_answers","envelope","attempts","max_attempts")):
  if not (ec:=_rt("_ce_envelope_contracts","envelope_contracts.py")):return "CE-ENVELOPE-001"
  en=next((s["envelope"] for s in (d,ev) if isinstance(s.get("envelope"),dict)),d if ("causation_depth" in d or "causation_chain" in d) else ev)
  try:
   for s in {id(x):x for x in (en,d,ev)}.values():
    if "causation_depth" in s or "causation_chain" in s:ec.check_causation_budget(s)
   if d.get("code_answers") is False or ev.get("code_answers") is False:ec.require_answer(d["answer"] if "answer" in d else d.get("result",d.get("verdict")),code_answers=False,label=tn or "subagent",required_keys=tuple(d.get("required_keys") or ev.get("required_keys") or ()))
   sa,sm=(next((s for s in (d,ev,en) if k in s),None) for k in ("attempts","max_attempts"))
   if (sm and (not _oi(sm["max_attempts"]) or sm["max_attempts"]<1)) or (sa and not _oi(sa["attempts"])):return "CE-ENVELOPE-001"
   if sa and (att:=sa["attempts"])>=(cap:=sm["max_attempts"] if sm else ec.DEFAULT_MAX_ATTEMPTS):ec.quarantine_event(rt/".chaos-engine-state"/"quarantine.jsonl",en,reason=f"{att}/{cap}",attempts=att,max_attempts=cap);return "CE-ENVELOPE-001"
  except (ec.EnvelopeContractError,ValueError,TypeError) as e:return f"CE-ENVELOPE-001: {e}"
 if (_R["spf"].search(tn) or _R["spf"].search(cmds)) and (any(str(s.get("phase") or s.get("session_state") or "").upper()=="REVIEWING" for s in (d,ev)) or any((st:=_st(r,"session-state.json")) and str(st.get("state") or st.get("phase") or "").upper()=="REVIEWING" for r in rs)):return "REVIEW_CONFIRM_BYPASS_DENY"
 if _R["act"].search(tn) and (("x" in d and "y" in d) or d.get("coordinates") or d.get("point")) and not str((d.get("observation_envelope") if isinstance(d.get("observation_envelope"),dict) else {}).get("scene_revision") or d.get("scene_revision") or "").strip():return "UNFENCED_COORDINATE_ACT_DENY"
 _pdl_keys=frozenset({
  *{s for s in ("blocked","denied","forbidden","disallowed","prohibited","banned","rejected")},
  *{f"{s}{sep}{n}" for s in ("blocked","denied","forbidden","disallowed","prohibited","banned","rejected") for sep in ("_","-") for n in ("flags","models","licenses")},
  "denylist","blocklist",
  *{f"{n}{sep}{k}" for n in ("flag","flags","model","models","license","licenses") for sep in ("_","-") for k in ("denylist","blocklist")},
 })
 _pdl_tok=re.compile(r"^[A-Za-z0-9_:-][A-Za-z0-9._/:=@+-]{0,127}$",re.ASCII)
 def _is_policy_denylist_json(ps,add):
  if tn.casefold() not in {"write","write_file","write_to_file","create_file"}:return False
  if d.get("Append") or d.get("append"):return False
  if any(d.get(k) for k in (*_OK,*_NK,*_EK,*_PK)) or sum(1 for k in _WK if d.get(k) not in (None,""))!=1:return False
  if not ps or any(not (np:=os.path.normpath(_sl(p)).replace("\\","/")).casefold().endswith(".json") or _R["dep"].search(np) or _R["cfg"].search(np) or _R["hcf"].search(np) for p in ps):return False
  try:
   def _nodup_ci(pairs):
    out={};seen=set()
    for k,v in pairs:
     ck=k.casefold()
     if ck in seen:raise ValueError("dup")
     seen.add(ck);out[k]=v
    return out
   obj=json.loads(add,object_pairs_hook=_nodup_ci)
  except (ValueError,TypeError,RecursionError):return False
  if not isinstance(obj,dict) or not obj:return False
  return all(isinstance(k,str) and k.isascii() and k.casefold() in _pdl_keys and isinstance(v,list) and all(isinstance(x,str) and x.isascii() and bool(_pdl_tok.fullmatch(x)) and not _R["tos"].search(x) for x in v) for k,v in obj.items())
 _unesc=lambda s:(re.sub(r"\\u([0-9a-fA-F]{4})",lambda m:chr(int(m.group(1),16)),s) if "\\u" in s else s).replace("\\/","/") if s and ("\\u" in s or "\\/" in s) else s
 add_u=_unesc(add) if add else add
 _2s_hit=False;_tos_mv=False
 if wr and (ps or any(isinstance(d.get(k),str) and d.get(k) for k in _PK)) and (add or d.get("Append") or d.get("append") or any(d.get(k) for k in (*_OK,*_EK,*_PK))):
  _is_ef=tn.casefold()=="edit_file";_ra=bool(d.get("replace_all") is True or d.get("AllowMultiple") is True)
  _pint=lambda v:v if _oi(v) else (int(v.strip()) if isinstance(v,str) and v.strip().isascii() and v.strip().isdigit() else None)
  _lb=lambda m:(_pint(m.get("StartLine") if "StartLine" in m else m.get("start_line")),_pint(m.get("EndLine") if "EndLine" in m else m.get("end_line")),any(k in m for k in ("StartLine","EndLine","start_line","end_line")))
  _dlb=_lb(d)
  _pairs=[(str(d[a]),str(d[b]),_is_ef or a=="Target" or _ra,*_dlb) for a,b in _PAIR_K if isinstance(d.get(a),str) and isinstance(d.get(b),str) and d[a]]
  _pairs.extend((str(e[a]),str(e[b]),_is_ef or a=="Target" or _ra or e.get("replace_all") is True or e.get("AllowMultiple") is True,*_lb(e)) for ek in _EK for e in (d.get(ek) if isinstance(d.get(ek),list) else ()) if isinstance(e,dict) for a,b in _PAIR_K if isinstance(e.get(a),str) and isinstance(e.get(b),str) and e[a])
  _pts=[v for k in _PK if isinstance((v:=d.get(k)),str) and v]
  _is_app=bool((d.get("Append") or d.get("append")) and ps)
  if _pairs or _pts or _is_app:
   def _apply_hunks(src,sec):
    ls,off,hks=src.splitlines(keepends=True),0,re.split(r"(?m)^(@@[^\n]*\n)",sec)
    for i in range(1,len(hks),2):
     m=re.match(r"@@\s*-(\d+)",hks[i]);body=hks[i+1] if i+1<len(hks) else ""
     ol=[l[1:] for l in body.splitlines(keepends=True) if l.startswith(("-"," "))]
     nl=[l[1:] for l in body.splitlines(keepends=True) if l.startswith(("+"," "))]
     if not ol:ls.extend(nl);continue
     st=max(0,(int(m.group(1))-1+off) if m else 0);k=len(ol);on=[x.rstrip("\r\n") for x in ol]
     pos=next((j for j in (st,*range(st,len(ls)-k+1),*range(max(0,st-1),-1,-1)) if 0<=j<=len(ls)-k and [x.rstrip("\r\n") for x in ls[j:j+k]]==on),-1)
     if pos>=0:ls[pos:pos+k]=nl;off+=len(nl)-k
     elif k==1 and st<len(ls) and on[0] and on[0] in ls[st]:ls[st]=ls[st].replace(on[0],nl[0].rstrip("\r\n") if nl else "",1)
     else:ls.extend(l[1:] for l in body.splitlines(keepends=True) if l.startswith("+"))
    return "".join(ls)
   def _bad_delta(old_s,post_s,tp,moved=False):
    nonlocal _2s_hit,_tos_mv
    tsl=_sl(tp);is_svg=tsl.casefold().endswith(".svg");post_svg_act=is_svg and bool(_SVG_ACT_RE.search(post_s))
    if _R["dt"].search(tsl) and not post_svg_act:return
    svg_act_new=post_svg_act and not bool(_SVG_ACT_RE.search(old_s))
    ou,pu=("" if svg_act_new else _unesc(old_s)),_unesc(post_s)
    ov=[int(m.group(1)) for m in _R["vrm"].finditer(ou)];pv=[int(m.group(1)) for m in _R["vrm"].finditer(pu)]
    if (len(_R["bad"].findall(pu))>len(_R["bad"].findall(ou))) or (sum(v>4740 for v in pv)>sum(v>4740 for v in ov)) or (max(pv,default=0)>max(4740,max(ov,default=0))):_2s_hit=True
    if len(_R["tos"].findall(pu))>len(_R["tos"].findall(ou)):_tos_mv=True
    if moved or svg_act_new:
     if _R["agpl"].search(pu) and (_R["dep"].search(tsl) or not _R["code"].search(tsl)):_2s_hit=True
     if _R["tos"].search(pu):_tos_mv=True
   def _probe_read(rp):
    cands=[rp]
    if " " in rp:cands.append(rp.split(" ",1)[0])
    for cand in cands:
     sp=Path(cand) if Path(cand).is_absolute() else cp/cand
     if sp.exists() or sp.is_symlink():return sp,_rb(sp,524288)
     if "/" in _sl(cand) and not Path(cand).is_absolute():
      sp1=cp/_sl(cand).split("/",1)[1]
      if sp1.exists() or sp1.is_symlink():return sp1,_rb(sp1,524288)
    sp0=Path(rp) if Path(rp).is_absolute() else cp/rp
    return sp0,_rb(sp0,524288)
   def _split_udiff(txt):
    secs,cur,ib,sh=[], [], False, False
    ls=txt.splitlines(keepends=True)
    for i,l in enumerate(ls):
     if l.startswith("diff --git "):
      if cur:secs.append("".join(cur))
      cur=[l];ib=False;sh=False;continue
     if l.startswith(("*** Begin Patch","*** End Patch","*** Add File:","*** Update File:","*** Delete File:","*** Move to:","*** End of File")):
      if cur:secs.append("".join(cur));cur=[]
      ib=False;sh=True;continue
     if l.startswith(("rename from ","copy from ")):sh=True;cur.append(l);continue
     if l.startswith("@@"):ib=True;sh=True;cur.append(l);continue
     isp=l.startswith("--- ") and i+1<len(ls) and ls[i+1].startswith("+++ ") and (i+2==len(ls) or ls[i+2].startswith(("@@","diff --git ")))
     if isp and (ib or sh):
      if cur:secs.append("".join(cur))
      cur=[l];ib=False;sh=True;continue
     if isp:sh=True
     cur.append(l)
    if cur:secs.append("".join(cur))
    return secs
   def _scan_udiff(ud):
    nonlocal _2s_hit
    _fpk_ps=[v.strip() for k in _FPK if isinstance((v:=d.get(k)),str) and v.strip()]
    for sec in _split_udiff(ud):
     if not sec.strip():continue
     rf=re.search(r"(?m)^(?:rename|copy) from\s+([^\r\n]+)$",sec);rt_=re.search(r"(?m)^(?:rename|copy) to\s+([^\r\n]+)$",sec)
     done_ren=set()
     if rf and rt_:
      srp,drp=_git_unquote(rf.group(1)),_git_unquote(rt_.group(1))
      done_ren={srp,drp}
      sp,eb=_probe_read(srp)
      if eb is None and (sp.exists() or sp.is_symlink()):
       dsl=_sl(drp)
       if not _R["dt"].search(dsl) or dsl.casefold().endswith(".svg"):_2s_hit=True;break
      src=eb.decode("utf-8","replace") if eb is not None else ""
      _bad_delta("",_apply_hunks(src,sec),drp,moved=True)
      if _2s_hit:break
     upts=[p for p in _patch_paths(sec) if p not in done_ren]
     if not upts:
      if done_ren:continue
      upts=_fpk_ps
     if not upts:_bad_delta("",_patch_added(sec),"<patch>",moved=True)
     for rp in upts:
      sp,eb=_probe_read(rp)
      if eb is None:
       if sp.exists() or sp.is_symlink():
        dsl=_sl(sp)
        if not _R["dt"].search(dsl) or dsl.casefold().endswith(".svg"):_2s_hit=True;break
       _bad_delta("",_patch_added(sec),rp,moved=True)
      else:
       old_s=eb.decode("utf-8","replace");_bad_delta(old_s,_apply_hunks(old_s,sec),sp)
      if _2s_hit:break
     if _2s_hit:break
   if _is_app:
    for _rp in ps:
     _sp,_eb=_probe_read(_rp)
     if _eb is None:
      if _sp.exists() or _sp.is_symlink():
       _dsl=_sl(_rp)
       if not _R["dt"].search(_dsl) or _dsl.casefold().endswith(".svg"):_2s_hit=True;break
      continue
     _old_src=_eb.decode("utf-8","replace");_bad_delta(_old_src,_old_src+add,_rp)
     if _2s_hit:break
   if _pairs and not _2s_hit:
    _lb_ps=[p for p in _pairs if p[5] and not p[2]];_other_ps=[p for p in _pairs if not (p[5] and not p[2])]
    _lb_ok=(not _other_ps) and all(p[3] is not None and p[3]>=1 and (p[4] is None or p[4]>=p[3]) for p in _lb_ps)
    if _lb_ok and len(_lb_ps)>1:
     _sr=sorted(((p[3],p[4] if p[4] is not None else float("inf")) for p in _lb_ps),key=lambda x:x[0])
     if any(_sr[i][1]>=_sr[i+1][0] for i in range(len(_sr)-1)):_lb_ok=False
    _ordered=(sorted(_lb_ps,key=lambda p:p[3],reverse=True) if _lb_ok else _pairs)
    for _rp in ps:
     if (_eb:=_rb(Path(_rp) if Path(_rp).is_absolute() else cp/_rp,524288)) is None:continue
     _old_src=_eb.decode("utf-8","replace");_post=_old_src
     for _old,_new,_all,_sln,_eln,_has_lb in _ordered:
      if _has_lb and not _all:
       if not _lb_ok or _sln is None or _sln<1 or (_eln is not None and _eln<_sln):_post=_post.replace(_old,_new,-1)
       else:
        _ls=_post.splitlines(keepends=True)
        _lo=max(0,_sln-1);_hi=min(len(_ls),_eln if _eln is not None else len(_ls))
        _seg="".join(_ls[_lo:_hi]);_ns=_seg.replace(_old,_new,1)
        _post=("".join(_ls[:_lo])+_ns+"".join(_ls[_hi:])) if _ns!=_seg else _post.replace(_old,_new,-1)
      else:_post=_post.replace(_old,_new,-1 if _all else 1)
      _bad_delta(_old_src,_post,_rp)
      if _2s_hit:break
     if _2s_hit:break
   for _pt in (_pts if not _2s_hit else ()):
    _has_cdx=bool(re.search(r"(?m)^\*\*\* (?:Update|Add|Delete) File:\s*",_pt))
    _has_udf=bool(re.search(r"(?m)^(?:--- |[+][+][+] |diff --git |(?:rename|copy) (?:from|to) )",_pt))
    if _has_cdx:
     _ptb=re.sub(r"(?m)^\*\*\* (?:Begin|End) Patch[^\r\n]*\r?\n?","",_pt)
     _psec=re.split(r"(?m)^\*\*\* (Update|Add|Delete) File:\s*([^\r\n]+)\r?\n?",_ptb)
     _vf,_od,_mv={},{},set()
     def _pk(rp):
      try:return str((Path(rp) if Path(rp).is_absolute() else cp/rp).resolve())
      except OSError:return _sl(rp)
     for _i in range(1,len(_psec),3):
      _kd,_rp,_bd=_psec[_i],_psec[_i+1].strip(),_psec[_i+2]
      _k=_pk(_rp)
      if _kd=="Add":
       _ac="".join(l[1:] for l in _bd.splitlines(keepends=True) if l.startswith("+"))
       _vf[_k]=_ac;_mv.add(_k);_bad_delta("",_ac,_rp,moved=True)
      elif _kd=="Delete":_vf[_k]=""
      elif _kd=="Update":
       _mm=re.search(r"(?m)^\*\*\* Move to:\s*([^\r\n]+)\r?\n?",_bd)
       _dst=_mm.group(1).strip() if _mm else ""
       _hb=(_bd[:_mm.start()]+_bd[_mm.end():]) if _mm else _bd
       if _k in _vf:_src=_vf[_k]
       else:
        _sp=Path(_rp) if Path(_rp).is_absolute() else cp/_rp
        _eb=_rb(_sp,524288)
        if _eb is None and _dst and (_sp.exists() or _sp.is_symlink()):
         _dsl=_sl(_dst)
         if not _R["dt"].search(_dsl) or _dsl.casefold().endswith(".svg"):_2s_hit=True;break
        _src=_eb.decode("utf-8","replace") if _eb is not None else ""
        _od[_k]=_src
       _post=_apply_hunks(_src,_hb);_tp=_dst or _rp;_tk=_pk(_tp)
       _vf[_tk]=_post
       if _dst:_vf[_k]="";_mv.add(_tk)
       _base="" if (_dst or _tk in _mv) else _od.get(_tk,_src)
       _bad_delta(_base,_post,_tp,moved=bool(_dst or _tk in _mv))
      if _2s_hit:break
    if (not _has_cdx or _has_udf) and not _2s_hit:
     _scan_udiff(_pt)
    if _2s_hit:break
 _pdl=wr and _is_policy_denylist_json(ps,add)
 _wadd_u=add_u if _wadd else ""
 if _unsafe_model_cmd_hit(raw_cmds,tn) or (wr and add_u and _R["agpl"].search(add_u) and (any(_R["dep"].search(_sl(p)) for p in ps) or (not all(_R["code"].search(_sl(p)) for p in ps) and not _pdl))) or _2s_hit or (not _pdl and _wadd and (_R["bad"].search(_wadd) or _R["bad"].search(_wadd_u) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(_wadd)) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(_wadd_u)))):return "UNSAFE_WORKER_MODEL_DENY"
 if cmds and (_R["lit"].search(cmds) or ((_R["car"].search(cmds) or "secret" in d or "account" in d) and (pin:=_orig(str(d.get("sut_origin") or d.get("base_origin") or ev.get("sut_origin") or ev.get("base_origin") or (om.group(1) if (om:=_R["ofl"].search(cmds)) else "")))) and any((o:=_orig(u)) and o!=pin for u in _R["url"].findall(cmds+" "+str(d.get("url") or d.get("target_url") or ""))))):return "SUT_CROSS_ORIGIN_SECRET_DENY"
 md,cl=str(d.get("mode") or ev.get("mode") or ev.get("phase") or "").casefold(),cmds.casefold()
 if cmds and (_payment_submit_hit(raw_cmds,tn) or ("explor" in md+cl and ("card" in cl or "pan" in cl) and any((g:=re.sub(r"[ -]","",m.group(1))) not in _TPAN and _luhn(g) for m in _R["pan"].finditer(cmds)))):return "EXPLORATORY_PAYMENT_SUBMIT_DENY"
 if cmds and _R["up"].search(cmds) and any(not _R["red"].search(m.group(0)) for m in _R["trc"].finditer(cmds)):return "UNREDACTED_TRACE_UPLOAD_DENY"
 if wr and any(_R["tf"].search(_sl(p)) for p in ps) and ev.get("owner_authorized") is not True:
  rem="\n".join([*(str(d[k]) for k in _OK if isinstance(d.get(k),str)),*_ei(d,_OK),*(l[1:] for k in _PK if isinstance((v:=d.get(k)),str) for l in v.splitlines() if l.startswith("-") and not l.startswith(_UD_HDR))])
  if not rem and tn.casefold() in {"write","write_file","write_to_file","create_file"}:rem="\n".join(b.decode("utf-8","replace") for rp in ps if (b:=_rb(Path(rp) if Path(rp).is_absolute() else cp/rp)) is not None)
  if (".knownDefect(" in rem and ".knownDefect(" not in add) or (any(x in (md+str(ev.get("branch") or "")+str(d.get("reason") or "")).casefold() for x in ("heal-ci","self_heal","auto_heal")) and (_R["skp"].search(add) or len(_R["asr"].findall(add))<len(_R["asr"].findall(rem)))):return "L6_ORACLE_IMMUTABILITY_DENY"
 if (nb and _R["tos"].search(nb)) or (_wadd_u and _R["tos"].search(_wadd_u)) or _tos_mv:return "INV-TOS-01"
 if _state_delete_blocked(raw_cmds,cp,tn) or (tn.casefold() in {"delete","delete_file"} and any(s in _sl(p) for p in ps for s in (".chaos-engine",".git/worktrees"))):return "CE-STATE-IMMUTABLE-001"
 if cmds and (gw:=_git(cp))[1] and gw[0]:
  ins=tuple(x for x in raw_cmds if isinstance(x,str));scan="\n".join(_G["_inspected_commands"](ins,cp) if callable(_G.get("_inspected_commands")) else ins)
  if "git" in scan.casefold():
   b,exported=cp,[]
   for sg in (x.strip().strip("(){} ") for x in _R["sp"].split(scan)):
    while (nx:=re.sub(r"^(?:then|do|else|elif|if|fi|done)\b\s*","",sg))!=sg:sg=nx
    if em:=_env_chdir(sg):
     q=Path(em[0]);b=(q if q.is_absolute() else b/q).resolve();sg=em[1].strip()
     if not sg:continue
    if cm:=re.match(r"^(?:(?:command|builtin)\s+)?(?:cd|pushd)\s+(?:(?:--|-P|-L|-e|-@)\s+)+(\"[^\"]+\"|'[^']+'|\S+)",sg):
     q=Path(cm.group(1).strip("\"'"));b=(q if q.is_absolute() else b/q).resolve();continue
    if cm:=_R["cd"].match(sg):q=Path(cm.group(1).strip("\"'"));b=(q if q.is_absolute() else b/q).resolve();continue
    env_targets=list(exported)
    while sg:
     am=re.match(r"^(export\s+)?(GIT_WORK_TREE|GIT_DIR)=(\"[^\"]+\"|'[^']+'|\S+)(?:\s+|$)(.*)$",sg)
     if not am:break
     q=Path(am.group(3).strip("\"'"));q=q if q.is_absolute() else b/q;q=q.parent if am.group(2)=="GIT_DIR" and q.name==".git" else q;env_targets.append(q)
     if am.group(1):exported.append(q)
     sg=(am.group(4) or "").strip()
    if not sg:continue
    for gm in _R["dgt"].finditer(sg):
     t,ts=b,list(env_targets)
     for fl,va in _R["gfl"].findall(sg):
      q=Path(va.strip("\"'"));q=q if q.is_absolute() else t/q;q=q.parent if fl.lower() in {"--git-dir","git_dir"} and q.name==".git" else q
      ts.append(q)
      if fl.lower() not in {"--git-dir","git_dir"}:t=q
     if any(not (gt:=_git(tc.resolve()))[1] and gt[0]==gw[0] for tc in (*ts,t)):return "CE-MAIN-CHECKOUT-DENY"
 if wr:
  for rp in ps:
   nm=_sl(rp);hb=_R["hb"].search(nm)
   if hb or _R["hbf"].search(nm):
    try:rel=(Path(rp) if Path(rp).is_absolute() else cp/rp).resolve().relative_to(rt).as_posix()
    except (OSError,ValueError):rel=nm.lstrip("./")
    ok=not hb
    for base in rs:
     if (fr:=_st(base,"scope-freeze.json")) is not None:ok=isinstance(fp:=fr.get("allowed_prefixes"),list) and any(rel==str(x).strip("/") or rel.startswith(str(x).strip("/")+"/") for x in fp if str(x).strip());break
     if hb and (ls:=_st(base,"mobile-gate-lease.json")) is not None:nw=time.time();ia,ex=ls.get("issued_at"),ls.get("expires_at");ok=_on(ia) and _on(ex) and ia<=nw+5 and ex>nw and 0<(ex-ia)<=300.5;break
    if not ok:return "CE-R1-FREEZE-DENY"
 pol,err=_hpol(cp)
 if err:return err
 if pol and pol.get("schema_version")=="2.2" and isinstance(pf:=pol.get("stack_command_profiles"),dict) and cmds:
  alw=[str(x).strip() for r in rs for f,s in _STKS if (r/f).is_file() for x in (pf.get(s) or ())]
  if alw:
   if "$(" in cmds or "`" in cmds or "<(" in cmds or ">(" in cmds:return "CE-STACK-ALLOWLIST-DENY"
   for sg in (s.strip() for c in raw_cmds if isinstance(c,str) for s in _R["sp"].split(c) if s.strip()):
    try:hd=shlex.split(sg)[0]
    except ValueError:hd=sg.split()[0]
    if hd and not any(hd==a or sg.startswith(a+" ") for a in alw):return "CE-STACK-ALLOWLIST-DENY"
 if pol and pol.get("require_bound_ticket") is True and wr:
  tl=_rt("_ce_task_ledger","task_ledger.py")
  if tl is None or (tl.normalize_ticket_key(str(ev.get("ticket_key") or ""))==tl.UNTRACKED_TICKET and tl.resolve_ticket_key(workdir=cp)==tl.UNTRACKED_TICKET):return "CE-TICKET-REQUIRED"
 if cmds and "issue" in cmds and "close" in cmds and (rp_m:=_rt("_ce_review_packet","review_packet.py")) and (cr:=rp_m.check_gh_issue_close_command(raw_cmds,ev,d)):return cr
 if r:=_check_cmd_bound(ev,tn,d,raw_cmds,cp):return r
 return ""
_HBK=("last_assistant_message","lastAssistantMessage","message","summary","output","result","handback")
def compact_capsule(ev,en,sid,rendered):
 proj=_G["_scratch_project"](ev)
 if not sid or proj is None or _G["_is_protected_scratch_project"](proj):return rendered
 try:
  if (ss:=_G.get("session_scratch") or _G["_load_sibling"]("session_scratch")) is None:return rendered
  if en=="PreCompact":
   cap=next((v for k in ("capsule","summary","compaction_summary","last_assistant_message","lastAssistantMessage") if (v:=ev.get(k))),None)
   if not cap and rendered and (objs:=_G["_json_objects"](rendered)):d=objs[0];p=d.get("compactionSurvivalPacket");cap=d.get("compactionResult") or (p.get("summary") if isinstance(p,dict) else "") or ""
   if cap:ss.write_precompact_capsule(proj,sid,cap)
  elif en=="PostCompact" and (cap:=ss.consume_postcompact_capsule(proj,sid)):
   note,max_b=f"[ce-capsule] {cap}",int(getattr(_G.get("_lifecycle"),"SESSION_START_MAX_BYTES",4096));objs=_G["_json_objects"](rendered) if rendered else []
   if objs and len(objs)==1:
    pl=dict(objs[0]);ex=str(pl.get("additionalContext") or "").rstrip();nb=len(note.encode())
    if ex and len((ex+"\n"+note).encode())>max_b:ex=ex.encode()[:max(0,max_b-nb-1)].decode("utf-8","ignore").rstrip()
    pl["additionalContext"]=f"{ex}\n{note}" if ex else note;return json.dumps(pl)+"\n"
   return _G["_append_context"](rendered,note)
 except Exception:pass
 return rendered
def handle_observe(ev,en):
 if not isinstance(ev,dict) or (tl:=_rt("_ce_task_ledger","task_ledger.py")) is None:return
 try:
  g=lambda *k:str(next((v for x in k if (v:=ev.get(x))),""));cwd=Path(g("cwd") or Path.cwd())
  if en=="StopFailure":tl.route_stop_failure(cwd,g("reason","error_type","error","stop_failure_reason") or "unknown",detail=g("detail","message","error_message"),session_id=g("session_id","sessionId"),task_id=g("task_id","ticket_key"))
  elif en=="PostModelSwitch":
   fm,tm=g("from_model","previous_model","fromModel"),g("to_model","model","new_model","toModel")
   if fm or tm:tl.record_model_switch(cwd,from_model=fm,to_model=tm,reason=g("reason"),task_id=g("task_id","ticket_key"))
 except Exception:pass
def sanitize_handback(ev):
 if not isinstance(ev,dict) or (sg:=_rt("_ce_secret_guard","secret_guard.py")) is None:return None
 fl,cp,sc=set(),set(),0
 try:
  for k in _HBK:
   if isinstance((v:=ev.get(k)),str) and v and (r:=sg.sanitize_subagent_handback(v)):
    ev[k]=r["text"] if r.get("text")!=v else v;fl.update(r.get("injection_flags") or ());cp.update(r.get("stripped_codepoints") or ());sc+=int(r.get("scrubbed_secrets_count") or 0)
  out={"injection_flags":sorted(fl),"stripped_codepoints":sorted(cp),"scrubbed_secrets_count":sc}
  if fl or cp or sc:
   ev["_handback_sanitization"]=out;ap=Path(str(ev.get("cwd") or Path.cwd()))/".chaos-engine-state"/"handback-audit.jsonl";ap.parent.mkdir(parents=True,exist_ok=True)
   if not ap.is_symlink() and not ap.parent.is_symlink() and not _jn(ap.parent):
    fd=os.open(ap,os.O_WRONLY|os.O_CREAT|os.O_APPEND|getattr(os,"O_NOFOLLOW",0),0o600)
    try:os.write(fd,(json.dumps(out,sort_keys=True)+"\n").encode())
    finally:os.close(fd)
  return out
 except Exception:return None
def _tree_dg(cwd):
 try:g=lambda *a:subprocess.run(["git","-C",str(cwd),*a],capture_output=True,text=True,timeout=2,check=False);return hashlib.sha256((h.stdout+g("status","--porcelain").stdout).encode()).hexdigest()[:16] if (h:=g("rev-parse","HEAD")).returncode==0 else ""
 except (OSError,subprocess.TimeoutExpired):return ""
def stop_cron_or_breaker(ev,sid,rendered=None):
 try:
  if (cg:=_G["_load_sibling"]("continuation_gate")) is None:return None
  if cg.has_active_session_crons(ev):return {"decision":"allow","reason":"session_crons_active"}
  if rendered is None:return None
  cwd=_G["_resolve_project_root"](str(ev.get("cwd") or Path.cwd()));rr=str((_G["_json_objects"](rendered) or [{}])[0].get("reason") or "").strip()
  br=cg.check_stop_circuit_breaker(_G["_workspace_state_g03"](cwd),sid or "default",task_id=str(ev.get("task_id") or ev.get("ticket_key") or "none"),unpaid_duties=[rr[:120] or (hashlib.sha256(rendered.encode("utf-8","replace")).hexdigest()[:16] if rendered else "stop_blocked")],git_tree_digest=_tree_dg(cwd))
  return {"decision":"allow","reason":str(br.get("reason") or "stop_circuit_breaker_tripped")} if isinstance(br,dict) and br.get("allow_stop") else None
 except Exception:return None
