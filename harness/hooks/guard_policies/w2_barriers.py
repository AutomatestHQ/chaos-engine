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
def _tgt(tn,ti):
 if not isinstance(ti,dict):return [],False
 try:p=_G["_kernel"].extract_file_payload(tn,ti)
 except Exception:return [],False
 o=[p.path.strip()] if isinstance(p.path,str) and p.path.strip() else []
 return list(dict.fromkeys(o+([m.group(1).strip() for m in _R["pat"].finditer(p.patch)] if p.kind=="patch" and isinstance(p.patch,str) else []))),p.kind in {"write","edit","patch"}
_ei=lambda d,ks:(v for ek in ("edits","Edits") for e in (d.get(ek) if isinstance(d.get(ek),list) else ()) if isinstance(e,dict) for k in ks if isinstance((v:=e.get(k)),str) and v)
_add=lambda ti:"\n".join([*(("\n".join(l[1:] if l.startswith("+") else l for l in v.splitlines() if not l.startswith(("---","+++","@@","-"))) if k in ("patch","Patch") else v) for k in ("content","Content","new_string","Replacement","patch","Patch") if isinstance((v:=ti.get(k)),str) and v),*_ei(ti,("new_string","Replacement"))]) if isinstance(ti,dict) else ""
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
def _is_gh_prose_cmd(seg,sl=None):
 if not seg or sl is None or "\n" in seg or "\r" in seg or any(t in seg for t in (r'\"',"`","$(","<(",">(", "$'")):return False
 if sl.has_command_substitution(seg):return False
 cl=sl.strip_safe_null_redirections(seg)
 uq=sl.strip_shell_quotes(cl)
 if sl._UNQUOTED_REDIRECT_RE.search(uq) or re.search(r"(?:^|\s)#",uq):return False
 try:parts=shlex.split(cl)
 except ValueError:return False
 _ok_env=frozenset({"LANG","TZ","NO_COLOR","TERM","CI","GH_NO_UPDATE_NOTIFIER"})
 i=0
 while i<len(parts) and re.match(r"^[A-Za-z_]\w*=",parts[i]):
  ek=parts[i].split("=",1)[0]
  if ek not in _ok_env and not ek.startswith(("LC_","CHAOS_ENGINE_")):return False
  if _R["pay"].search(parts[i]) or _R["bad"].search(parts[i]) or _R["agpl"].search(parts[i]) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(parts[i])):return False
  i+=1
 if i>=len(parts):return False
 exe=parts[i]
 if "/" in exe or "\\" in exe or exe.casefold() not in {"gh","gh.exe"}:return False
 i+=1
 while i<len(parts):
  t=parts[i]
  if t in {"-R","--repo"}:i+=2;continue
  if t.startswith("--repo=") or (t.startswith("-R") and len(t)>2):i+=1;continue
  break
 return i+1<len(parts) and parts[i].casefold() in {"pr","issue"} and parts[i+1].casefold() in {"review","comment","create","edit"}
def _safe_gh_heredoc_strip(c,sh):
 if not callable(sh) or "<<" not in c or ("\n" not in c and "\r" not in c):return c
 sc=sh(c)
 if sc==c:return c
 ci,clns=0,re.split(r"\r?\n",c)
 for sln in re.split(r"\r?\n",sc):
  while ci<len(clns) and clns[ci]!=sln and not clns[ci].startswith(sln):ci+=1
  if ci>=len(clns):return c
  if clns[ci]!=sln:
   try:toks=shlex.split(sln)
   except ValueError:return c
   if not toks or "/" in toks[0] or "\\" in toks[0] or toks[0].casefold() not in {"gh","gh.exe"} or any(t in sln for t in (r'\"',"`","$(","<(",">(", "$'")):return c
  ci+=1
 return sc
def _unsafe_model_cmd_hit(raw_cmds):
 sh=_G.get("_strip_safe_gh_data_heredocs");sl=_G.get("_policy") and _G["_policy"]("shell_lex")
 for c in raw_cmds:
  if not isinstance(c,str) or not c:continue
  sc=_safe_gh_heredoc_strip(c,sh)
  if not (_R["agpl"].search(sc) or _R["bad"].search(sc) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(sc))):continue
  segs=sl.split_raw_shell_segments(sc) if sl is not None else _R["sp"].split(sc)
  for seg in segs:
   if (_R["agpl"].search(seg) or _R["bad"].search(seg) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(seg))) and not _is_gh_prose_cmd(seg,sl):return True
 return False
def _mask_defensive_py(src):
 """Mask provably non-executing defensive guard strings/comments/docstrings in pure Python (#1605)."""
 if src.startswith("\ufeff") or re.search(r"\r(?!\n)",src) or any(ch in src for ch in ("\x0b","\x0c","\x1c","\x1d","\x1e","\x85","\u2028","\u2029")):return src,False
 import ast,io,tokenize
 try:tree=ast.parse(src)
 except SyntaxError:return src,False
 amods=frozenset({"__future__","collections","collections.abc","dataclasses","datetime","decimal","enum","functools","hashlib","hmac","itertools","json","math","re","struct","typing","unicodedata","urllib.parse","zlib"})
 fbad=frozenset({"sys","os","io","subprocess","importlib","shutil","builtins","types","inspect","ctypes","socket","http","operator","string","uuid","pathlib","codecs","copyreg","argparse","modules","eval","exec","compile","__import__","getattr","setattr","delattr","globals","locals","vars","__builtins__","breakpoint","open","attrgetter","methodcaller","itemgetter","get_type_hints","ForwardRef","_eval_type","evaluate_forward_ref","eval_str","make_dataclass","Formatter","get_field","vformat","format_field","format","format_map","_get_command_stdout","request","urlopen","urlretrieve","run","Popen","call","check_call","check_output","system","popen","popen2","popen3","popen4","fork","forkpty","startfile","from_pretrained","write","writelines","write_text","write_bytes","read_text","read_bytes","unlink","rmdir","rename","replace","chmod","mkdir","symlink_to","hardlink_to","touch","gi_frame","cr_frame","ag_frame","tb_frame","gi_code","cr_code","ag_code","gi_yieldfrom","cr_await","ag_await","tb_next","f_builtins","f_globals","f_locals","f_back","f_code","bltns","meta_path","path_importer_cache","find_spec","load_module","get_data","set_data","annotationlib","get_annotations","call_evaluate_function","call_annotate_function","groupindex"})
 fdefs=frozenset({"__eq__","__ne__","__contains__","startswith","endswith"})
 ok_dunders=frozenset({"__init__","__post_init__","__repr__","__str__"})
 ro_calls=frozenset({"len","sorted","tuple","list","set","frozenset","any","all","isinstance"})
 re_methods=frozenset({"search","match","fullmatch","findall","finditer"})
 bad_re_attrs=frozenset({"pattern","re","groupindex"})
 ro_check=ro_calls|{"type","bool"}
 def _bad_dunder(nm,allow_all=False):
  return nm.startswith("__") and nm.endswith("__") and nm not in (ok_dunders|{"__all__"} if allow_all else ok_dunders)
 parents={}
 for p in ast.walk(tree):
  for ch in ast.iter_child_nodes(p):parents[ch]=p
 def _args_names(args_n):
  return [arg.arg for arg in (*args_n.posonlyargs,*args_n.args,*args_n.kwonlyargs,*(x for x in (args_n.vararg,args_n.kwarg) if x))]
 re_ok=False;re_shadow=False;has_re_compile=False;shadowed_ro=set();bound_cnt={};used_attrs=set()
 def _mark_bind(nm):
  nonlocal re_shadow
  bound_cnt[nm]=bound_cnt.get(nm,0)+1
  if nm in ro_check:shadowed_ro.add(nm)
  if nm=="re":re_shadow=True
 for n in ast.walk(tree):
  if isinstance(n,ast.Import):
   for a in n.names:
    if a.name not in amods:return src,False
    if a.asname and (a.asname in fbad or a.asname in fdefs or a.asname.startswith("_")):return src,False
    if a.name=="re" and a.asname is None:re_ok=True
    else:_mark_bind(a.asname or a.name.split(".",1)[0])
  elif isinstance(n,ast.ImportFrom):
   if n.level or not n.module or n.module not in amods or any(a.name=="*" for a in n.names):return src,False
   for a in n.names:
    if a.name.startswith("_") or a.name in fbad or (n.module=="json" and a.name=="tool") or (a.asname and (a.asname in fbad or a.asname in fdefs or a.asname.startswith("_"))):return src,False
    _mark_bind(a.asname or a.name)
  elif isinstance(n,ast.Name):
   if n.id in fbad:return src,False
   if n.id=="type":
    p=parents.get(n);gp=parents.get(p) if p is not None else None
    if not (isinstance(n.ctx,ast.Load) and isinstance(p,ast.Call) and p.func is n and len(p.args)==1 and not isinstance(p.args[0],ast.Starred) and not p.keywords and (isinstance(gp,(ast.Compare,ast.FormattedValue)) or (isinstance(gp,ast.Call) and isinstance(gp.func,ast.Name) and gp.func.id in {"str","repr"} and not gp.keywords and len(gp.args)==1 and gp.args[0] is p))):return src,False
   if isinstance(n.ctx,(ast.Store,ast.Del)):
    if n.id in fdefs or _bad_dunder(n.id,allow_all=True):return src,False
    _mark_bind(n.id)
   elif n.id=="re":
    p=parents.get(n)
    if not (isinstance(p,ast.Attribute) and p.value is n and isinstance(p.ctx,ast.Load)):re_shadow=True
  elif isinstance(n,ast.Attribute):
   used_attrs.add(n.attr)
   if isinstance(n.ctx,(ast.Store,ast.Del)):
    if (isinstance(n.value,ast.Name) and n.value.id=="re") or n.attr in (re_methods|{"compile"}):re_shadow=True
    if n.attr in fdefs:return src,False
   if n.attr=="compile" and isinstance(n.value,ast.Name) and n.value.id=="re":has_re_compile=True
   elif n.attr in fbad or n.attr in bad_re_attrs or n.attr.startswith(("_","exec","spawn","posix_spawn")):return src,False
  elif isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
   if n.name in fdefs or n.name in fbad or _bad_dunder(n.name):return src,False
   _mark_bind(n.name)
   for an in _args_names(n.args):
    if an in fdefs or an in fbad or _bad_dunder(an):return src,False
    _mark_bind(an)
  elif isinstance(n,ast.Lambda):
   for an in _args_names(n.args):
    if an in fdefs or an in fbad or _bad_dunder(an):return src,False
    _mark_bind(an)
  elif isinstance(n,ast.ClassDef):
   if n.name in fdefs or n.name in fbad or _bad_dunder(n.name) or any(kw.arg=="metaclass" for kw in n.keywords):return src,False
   _mark_bind(n.name)
  elif isinstance(n,ast.ExceptHandler) and isinstance(n.name,str):
   if n.name in fdefs or n.name in fbad or _bad_dunder(n.name):return src,False
   _mark_bind(n.name)
  elif isinstance(n,(ast.MatchAs,ast.MatchStar)) and isinstance(getattr(n,"name",None),str):
   if n.name in fdefs or n.name in fbad or _bad_dunder(n.name):return src,False
   _mark_bind(n.name)
  elif isinstance(n,ast.MatchMapping) and isinstance(getattr(n,"rest",None),str):
   if n.rest in fdefs or n.rest in fbad or _bad_dunder(n.rest):return src,False
   _mark_bind(n.rest)
 if "type" in shadowed_ro:return src,False
 re_safe=re_ok and not re_shadow
 if has_re_compile and not re_safe:return src,False
 dn=re.compile(r"(?:^|_)(?:deny|denied|denylist|block|blocked|blocklist|forbid|forbidden|ban|banned|disallow|disallowed|reject|rejected|unsafe|prohibit|prohibited|quarantine|firewall|bad)(?:_|$)",re.I)
 def _is_re_flag(x):
  if re_safe and isinstance(x,ast.Attribute) and isinstance(x.value,ast.Name) and x.value.id=="re":return True
  if isinstance(x,ast.Constant) and type(x.value) is int:return True
  if isinstance(x,ast.BinOp) and isinstance(x.op,ast.BitOr):return _is_re_flag(x.left) and _is_re_flag(x.right)
  return False
 def _is_re_compile_call(x):
  return re_safe and isinstance(x,ast.Call) and isinstance(x.func,ast.Attribute) and isinstance(x.func.value,ast.Name) and x.func.value.id=="re" and x.func.attr=="compile" and bool(x.args) and isinstance(x.args[0],ast.Constant) and isinstance(x.args[0].value,str) and not any(isinstance(a,ast.Starred) for a in x.args) and all(_is_re_flag(a) for a in x.args[1:]) and all(kw.arg=="flags" and _is_re_flag(kw.value) for kw in x.keywords)
 def _is_re_box(x):
  if isinstance(x,(ast.Tuple,ast.List,ast.Set)) and x.elts:return all(_is_re_compile_call(e) for e in x.elts)
  if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id in {"frozenset","set","tuple","list"} and x.func.id not in shadowed_ro and not x.keywords and len(x.args)==1 and not isinstance(x.args[0],ast.Starred):return _is_re_box(x.args[0])
  return False
 def _pure_str(x):
  if isinstance(x,ast.Constant) and isinstance(x.value,str):return True
  if isinstance(x,(ast.Tuple,ast.List,ast.Set)):return all(_pure_str(e) for e in x.elts)
  if isinstance(x,ast.Dict):return all(k is not None and _pure_str(k) and _pure_str(v) for k,v in zip(x.keys,x.values))
  if isinstance(x,ast.Call):
   if isinstance(x.func,ast.Name) and x.func.id in {"frozenset","set","tuple","list"} and x.func.id not in shadowed_ro and not x.keywords and len(x.args)<=1 and not any(isinstance(a,ast.Starred) for a in x.args):return not x.args or _pure_str(x.args[0])
   if _is_re_compile_call(x):return True
  return False
 def _str_box(x):
  if isinstance(x,ast.Constant) and isinstance(x.value,str):return True
  if isinstance(x,(ast.Tuple,ast.List,ast.Set)):return all(isinstance(e,ast.Constant) and isinstance(e.value,str) for e in x.elts)
  if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id in {"frozenset","set","tuple","list"} and x.func.id not in shadowed_ro and not x.keywords and len(x.args)==1 and not isinstance(x.args[0],ast.Starred):return _str_box(x.args[0])
  return False
 def _no_side_fx(x):
  return not any(isinstance(sub,(ast.Call,ast.NamedExpr,ast.Yield,ast.YieldFrom,ast.Await)) for sub in ast.walk(x))
 def _pure_target(t):
  if isinstance(t,ast.Name):return True
  if isinstance(t,(ast.Tuple,ast.List)):return all(_pure_target(e) for e in t.elts)
  return False
 def _target_names(t):
  if isinstance(t,ast.Name):return {t.id}
  if isinstance(t,(ast.Tuple,ast.List)):return {nm for e in t.elts for nm in _target_names(e)}
  return set()
 def _bool_only_ctx(node):
  p=parents.get(node)
  if p is None:return False
  if isinstance(p,(ast.If,ast.Assert,ast.IfExp)) and p.test is node:return True
  if isinstance(p,ast.BoolOp):return _bool_only_ctx(p)
  if isinstance(p,ast.UnaryOp) and isinstance(p.op,ast.Not):return True
  if isinstance(p,ast.Compare) and len(p.ops)==1 and isinstance(p.ops[0],(ast.Is,ast.IsNot)) and ((p.left is node and isinstance(p.comparators[0],ast.Constant) and p.comparators[0].value is None) or (p.comparators[0] is node and isinstance(p.left,ast.Constant) and p.left.value is None)):return True
  if isinstance(p,ast.Call) and isinstance(p.func,ast.Name) and p.func.id=="bool" and "bool" not in shadowed_ro and not p.keywords and len(p.args)==1 and p.args[0] is node:return True
  if isinstance(p,ast.GeneratorExp) and p.elt is node:
   gp=parents.get(p)
   return isinstance(gp,ast.Call) and isinstance(gp.func,ast.Name) and gp.func.id in {"any","all"} and gp.func.id not in shadowed_ro and not gp.keywords and len(gp.args)==1 and gp.args[0] is p
  return False
 def _pure_cmp_elt(x,re_vars=frozenset()):
  if isinstance(x,ast.Compare):
   if all(isinstance(op,(ast.In,ast.NotIn,ast.Eq,ast.NotEq)) for op in x.ops) and _no_side_fx(x):return True
   if re_vars and len(x.ops)==1 and isinstance(x.ops[0],(ast.Is,ast.IsNot)) and isinstance(x.comparators[0],ast.Constant) and x.comparators[0].value is None:return _pure_cmp_elt(x.left,re_vars)
   return False
  if isinstance(x,ast.BoolOp):return all(_pure_cmp_elt(v,re_vars) for v in x.values)
  if isinstance(x,ast.UnaryOp) and isinstance(x.op,ast.Not):return _pure_cmp_elt(x.operand,re_vars)
  if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=="bool" and "bool" not in shadowed_ro and not x.keywords and len(x.args)==1 and not isinstance(x.args[0],ast.Starred):return _pure_cmp_elt(x.args[0],re_vars)
  if isinstance(x,ast.Call) and isinstance(x.func,ast.Attribute) and not x.keywords and not any(isinstance(a,ast.Starred) for a in x.args):
   if x.func.attr in {"startswith","endswith"} and x.args and _no_side_fx(x.func.value) and all(_no_side_fx(a) for a in x.args):return True
   if re_vars and re_safe and isinstance(x.func.value,ast.Name) and x.func.value.id in re_vars and x.func.attr in re_methods and len(x.args)==1 and _no_side_fx(x.args[0]) and _bool_only_ctx(x):return True
  return False
 loads_by_name={}
 for n in ast.walk(tree):
  if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load):loads_by_name.setdefault(n.id,[]).append(n)
 def _safe_use(node,is_re,is_re_seq):
  p=parents.get(node)
  if p is None:return False
  if isinstance(p,ast.Compare) and all(isinstance(op,(ast.In,ast.NotIn,ast.Eq,ast.NotEq)) for op in p.ops) and _no_side_fx(p):return True
  if is_re and isinstance(p,ast.Attribute) and p.value is node and isinstance(p.ctx,ast.Load) and p.attr in re_methods:
   gp=parents.get(p)
   return isinstance(gp,ast.Call) and gp.func is p and _bool_only_ctx(gp)
  if isinstance(p,ast.Call) and isinstance(p.func,ast.Attribute) and p.func.attr in {"startswith","endswith"} and p.args and p.args[0] is node and not p.keywords and not any(isinstance(a,ast.Starred) for a in p.args) and _no_side_fx(p.func.value) and all(_no_side_fx(a) for a in p.args[1:]):return True
  if isinstance(p,ast.comprehension) and p.iter is node and not p.is_async and _pure_target(p.target) and all(_no_side_fx(fl) for fl in p.ifs):
   gp=parents.get(p)
   if isinstance(gp,ast.GeneratorExp) and len(gp.generators)==1:
    rv=_target_names(p.target) if is_re_seq else frozenset()
    return _pure_cmp_elt(gp.elt,rv)
   return False
  if isinstance(p,ast.Call) and isinstance(p.func,ast.Name) and p.func.id in ro_calls and p.func.id not in shadowed_ro and not p.keywords and not any(isinstance(a,ast.Starred) for a in p.args):
   if p.func.id in {"len","any","all"} and len(p.args)==1 and p.args[0] is node:return True
   if p.func.id=="isinstance" and len(p.args)==2 and p.args[0] is node:return True
   if p.func.id in {"sorted","tuple","list","set","frozenset"} and len(p.args)==1 and p.args[0] is node:return _safe_use(p,False,is_re_seq)
  return False
 def _const_uses_ok(name,val):
  if bound_cnt.get(name,0)!=1 or name in used_attrs:return False
  is_re=_is_re_compile_call(val);is_re_seq=_is_re_box(val)
  return all(_safe_use(ld,is_re,is_re_seq) for ld in loads_by_name.get(name,()))
 ast_spans,tok_spans=[],[]
 def _add_ast(n):
  if getattr(n,"lineno",None) is not None and getattr(n,"end_lineno",None) is not None:ast_spans.append((n.lineno,n.col_offset,n.end_lineno,n.end_col_offset))
 def _collect_strs(x):
  if isinstance(x,ast.Constant) and isinstance(x.value,str):_add_ast(x)
  elif isinstance(x,(ast.Tuple,ast.List,ast.Set)):
   for e in x.elts:_collect_strs(e)
  elif isinstance(x,ast.Dict):
   for k,v in zip(x.keys,x.values):
    if k is not None:_collect_strs(k)
    _collect_strs(v)
  elif isinstance(x,ast.Call):
   for a in x.args:_collect_strs(a)
 for n in ast.walk(tree):
  if isinstance(n,(ast.Module,ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0],ast.Expr) and isinstance(n.body[0].value,ast.Constant) and isinstance(n.body[0].value.value,str):_add_ast(n.body[0].value)
  elif isinstance(n,ast.Assign) and parents.get(n) is tree and n.targets and all(isinstance(t,ast.Name) and dn.search(t.id) and _const_uses_ok(t.id,n.value) for t in n.targets) and _pure_str(n.value):_collect_strs(n.value)
  elif isinstance(n,ast.AnnAssign) and parents.get(n) is tree and isinstance(n.target,ast.Name) and dn.search(n.target.id) and n.value is not None and _pure_str(n.value) and _const_uses_ok(n.target.id,n.value):_collect_strs(n.value)
  elif isinstance(n,ast.Compare) and all(isinstance(op,(ast.In,ast.NotIn,ast.Eq,ast.NotEq)) for op in n.ops) and all(_no_side_fx(side) or _str_box(side) for side in (n.left,*n.comparators)):
   for side in (n.left,*n.comparators):
    if _str_box(side):_collect_strs(side)
  elif isinstance(n,ast.GeneratorExp) and len(n.generators)==1 and not n.generators[0].is_async and _pure_target(n.generators[0].target) and _pure_cmp_elt(n.elt) and _str_box(n.generators[0].iter) and all(_no_side_fx(fl) for fl in n.generators[0].ifs):_collect_strs(n.generators[0].iter)
  elif isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute):
   if re_safe and isinstance(n.func.value,ast.Name) and n.func.value.id=="re" and n.func.attr in re_methods and _bool_only_ctx(n):
    if n.args and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str):_add_ast(n.args[0])
    for kw in n.keywords:
     if kw.arg=="pattern" and isinstance(kw.value,ast.Constant) and isinstance(kw.value.value,str):_add_ast(kw.value)
   elif _is_re_compile_call(n):
    p=parents.get(n);gp=parents.get(p) if p is not None else None
    if isinstance(p,ast.Attribute) and p.value is n and isinstance(p.ctx,ast.Load) and p.attr in re_methods and isinstance(gp,ast.Call) and gp.func is p and _bool_only_ctx(gp):_add_ast(n.args[0])
   elif n.func.attr in {"startswith","endswith"} and n.args and _str_box(n.args[0]) and not n.keywords and not any(isinstance(a,ast.Starred) for a in n.args) and _no_side_fx(n.func.value) and all(_no_side_fx(a) for a in n.args[1:]):_collect_strs(n.args[0])
 try:
  for tk in tokenize.generate_tokens(io.StringIO(src).readline):
   if tk.type==tokenize.COMMENT:tok_spans.append((*tk.start,*tk.end))
 except (tokenize.TokenError,IndentationError):return src,False
 if not ast_spans and not tok_spans:return src,True
 lines=[m.group(0) for m in re.finditer(r"[^\r\n]*(?:\r\n|\n)|[^\r\n]+",src)];c_offs=[0]
 for ln in lines:c_offs.append(c_offs[-1]+len(ln))
 b_lines=[ln.encode("utf-8") for ln in lines]
 def _b2c(lno,bcol):
  if lno<1 or lno>len(lines):return len(src)
  return c_offs[lno-1]+len(b_lines[lno-1][:bcol].decode("utf-8","replace"))
 def _c2c(lno,ccol):
  if lno<1 or lno>len(lines):return len(src)
  return c_offs[lno-1]+min(ccol,len(lines[lno-1]))
 ranges=[(_b2c(sl_,sc_),_b2c(el_,ec_)) for sl_,sc_,el_,ec_ in ast_spans]+[(_c2c(sl_,sc_),_c2c(el_,ec_)) for sl_,sc_,el_,ec_ in tok_spans]
 chars=list(src)
 for a,b in ranges:
  for idx in range(max(0,a),min(len(chars),b)):
   if chars[idx] not in "\r\n":chars[idx]=" "
 return "".join(chars),True
def _payment_submit_hit(raw_cmds):
 sh=_G.get("_strip_safe_gh_data_heredocs");sl=_G.get("_policy") and _G["_policy"]("shell_lex")
 for c in raw_cmds:
  if not isinstance(c,str) or not c:continue
  sc=_safe_gh_heredoc_strip(c,sh)
  if not _R["pay"].search(sc):continue
  segs=sl.split_raw_shell_segments(sc) if sl is not None else _R["sp"].split(sc)
  for seg in segs:
   if _R["pay"].search(seg) and not _is_gh_prose_cmd(seg,sl):return True
 return False
def _state_delete_blocked(raw_cmds,cp):
 sh=_G.get("_strip_safe_gh_data_heredocs");sl=_G.get("_policy") and _G["_policy"]("shell_lex")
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
 ps,wr=_tgt(tn,ti);add=_add(ti) if wr else "";_svg_act=bool(add and any(_sl(p).casefold().endswith(".svg") for p in ps) and re.search(r"<(?:[a-z0-9_-]+:)?script\b|<foreignobject\b|javascript:|data:\s*(?:text/html|image/svg\+xml)|\bon[a-z]+\s*=",add,re.I));nb=cmds+("\n"+add if add and (not ps or _svg_act or not all(_R["dt"].search(_sl(p)) for p in ps)) else "")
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
 def _is_agpl_denylist_json(ps,add):
  if tn.casefold() not in {"write","write_file","write_to_file","create_file"}:return False
  if not ps or any(not (np:=os.path.normpath(_sl(p)).replace("\\","/")).casefold().endswith(".json") or _R["dep"].search(np) for p in ps):return False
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
  dlk={"blocked","blocked_licenses","blocked-licenses","denied","denied_licenses","denied-licenses","forbidden","forbidden_licenses","forbidden-licenses","disallowed","disallowed_licenses","disallowed-licenses","prohibited","prohibited_licenses","prohibited-licenses","denylist","license_denylist","license-denylist","blocklist","license_blocklist","license-blocklist","banned","banned_licenses","banned-licenses","rejected","rejected_licenses","rejected-licenses"}
  spdx=re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
  return all(isinstance(k,str) and k.isascii() and k.casefold() in dlk and isinstance(v,list) and all(isinstance(x,str) and bool(spdx.fullmatch(x)) for x in v) for k,v in obj.items())
 add_u=re.sub(r"\\u([0-9a-fA-F]{4})",lambda m:chr(int(m.group(1),16)),add) if add and "\\u" in add else add
 _2s_hit=False;_py_edit_all_ok=False
 _unesc=lambda s:re.sub(r"\\u([0-9a-fA-F]{4})",lambda m:chr(int(m.group(1),16)),s) if "\\u" in s else s
 _is_write_tool=tn.casefold() in {"write","write_file","write_to_file","create_file"} or any(isinstance(d.get(k),str) and d.get(k) for k in ("content","Content"))
 _pairs=[];_pt=""
 if wr and ps and (add or d.get("old_string") or d.get("Target") or d.get("edits") or d.get("Edits") or d.get("patch") or d.get("Patch")):
  _ra=bool(d.get("replace_all") is True)
  _pairs=[(str(d[a]),str(d[b]),_ra) for a,b in (("old_string","new_string"),("Target","Replacement")) if isinstance(d.get(a),str) and isinstance(d.get(b),str) and d[a]]
  _pairs.extend((str(e[a]),str(e[b]),_ra or e.get("replace_all") is True) for _ek in ("edits","Edits") for e in (d.get(_ek) if isinstance(d.get(_ek),list) else ()) if isinstance(e,dict) for a,b in (("old_string","new_string"),("Target","Replacement")) if isinstance(e.get(a),str) and isinstance(e.get(b),str) and e[a])
  _pt=str(d.get("patch") or d.get("Patch") or "")
  if _pairs or _pt:
   _np=lambda p:os.path.normpath(_sl(p.strip())).replace("\\","/")
   _same_p=lambda a,b:a==b or a.endswith("/"+b) or b.endswith("/"+a)
   def _ap_pt(src,pt,rp):
    secs=re.split(r"(?m)^\*\*\* Update File:\s*",pt)
    if len(secs)>1:
     ns=_np(rp)
     matched=[re.split(r"(?m)^\*\*\* (?:Add|Delete|End Patch)",s)[0] for s in secs[1:] if _same_p(_np(s.splitlines()[0]),ns)]
     if not matched:return src
     if len(matched)>1:return None
     sec=matched[0]
    else:sec=pt
    ls,off,hks=src.splitlines(keepends=True),0,re.split(r"(?m)^(@@[^\n]*\n)",sec)
    for i in range(1,len(hks),2):
     m=re.match(r"@@\s*-(\d+)",hks[i]);body=hks[i+1] if i+1<len(hks) else ""
     ol=[l[1:] for l in body.splitlines(keepends=True) if l.startswith(("-"," ")) and not l.startswith("---")]
     nl=[l[1:] for l in body.splitlines(keepends=True) if l.startswith(("+"," ")) and not l.startswith("+++")]
     st=max(0,(int(m.group(1))-1+off) if m else 0)
     if not ol:
      if nl:
       ins=min(st,len(ls));ls[ins:ins]=nl;off+=len(nl)
      continue
     k=len(ol);on=[x.rstrip("\r\n") for x in ol]
     pos=next((j for j in (st,*range(st,len(ls)-k+1),*range(max(0,st-1),-1,-1)) if 0<=j<=len(ls)-k and [x.rstrip("\r\n") for x in ls[j:j+k]]==on),-1)
     if pos>=0:ls[pos:pos+k]=nl;off+=len(nl)-k
     elif k==1 and st<len(ls) and on[0] and on[0] in ls[st]:ls[st]=ls[st].replace(on[0],nl[0].rstrip("\r\n") if nl else "",1)
     else:ls.extend(l[1:] for l in body.splitlines(keepends=True) if l.startswith("+") and not l.startswith("+++"))
    return "".join(ls)
   _has_add_del=bool(_pt and re.search(r"(?m)^\*\*\* (?:Add|Delete) File:\s*",_pt))
   _py_edit_all_ok=not _is_write_tool and not _svg_act and not _has_add_del and all(_sl(_rp).casefold().endswith(".py") or _R["dt"].search(_sl(_rp)) for _rp in ps)
   _move_dsts=set()
   if _pt:
    _upd_srcs=[_np(m.group(1)) for m in re.finditer(r"(?m)^\*\*\* Update File:\s*(.+)$",_pt)]
    _add_dsts=[_np(m.group(1)) for m in re.finditer(r"(?m)^\*\*\* Add File:\s*(.+)$",_pt)]
    for _raw_s in re.split(r"(?m)^\*\*\* Update File:\s*",_pt)[1:]:
     _sb_txt=re.split(r"(?m)^\*\*\* (?:Add|Delete|End Patch)",_raw_s)[0]
     _s_lns=_sb_txt.splitlines()
     if not _s_lns:continue
     _m_src=_s_lns[0].strip()
     _mvs=re.findall(r"(?m)^\*\*\* Move to:\s*(.+)$",_sb_txt)
     if len(_mvs)>1:_2s_hit=True;_py_edit_all_ok=False;break
     if len(_mvs)==1:
      _m_dst=_mvs[0].strip();_m_dsl=_np(_m_dst);_m_svg=_m_dsl.casefold().endswith(".svg")
      if any(_same_p(_m_dsl,u) for u in (*_move_dsts,*_upd_srcs,*_add_dsts)):_2s_hit=True;_py_edit_all_ok=False;break
      if not _R["dt"].search(_m_dsl) or _m_svg:
       _m_sp=Path(_m_src) if Path(_m_src).is_absolute() else cp/_m_src
       _m_eb=_rb(_m_sp,524288)
       if _m_eb is None:
        _py_edit_all_ok=False
        if _m_sp.exists() or _m_sp.is_symlink():_2s_hit=True;break
        continue
       _m_post=_ap_pt(_m_eb.decode("utf-8","replace"),_pt,_m_src)
       if _m_post is None:_2s_hit=True;_py_edit_all_ok=False;break
       if _m_svg:
        if re.search(r"<(?:[a-z0-9_-]+:)?script\b|<foreignobject\b|javascript:|data:\s*(?:text/html|image/svg\+xml)|\bon[a-z]+\s*=",_m_post,re.I):
         _m_pu=_unesc(_m_post)
         if _R["bad"].search(_m_pu) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(_m_pu)):_2s_hit=True;_py_edit_all_ok=False;break
       else:
        if _m_dsl.casefold().endswith(".py"):
         _m_pm,_m_pok=_mask_defensive_py(_m_post)
         if not _m_pok:_py_edit_all_ok=False
         _m_pu=_unesc(_m_pm if _m_pok else _m_post)
        else:
         _py_edit_all_ok=False;_m_pu=_unesc(_m_post)
        _m_pv=[int(m.group(1)) for m in _R["vrm"].finditer(_m_pu)]
        if (_R["agpl"].search(_m_pu) and (_R["dep"].search(_m_dsl) or (not _R["code"].search(_m_dsl) and not _is_agpl_denylist_json([_m_dst],_m_post)))) or _R["bad"].search(_m_pu) or any(v>4740 for v in _m_pv):_2s_hit=True;_py_edit_all_ok=False;break
       _move_dsts.add(_m_dsl)
   if not _2s_hit:
    for _rp in ps:
     _nrp=_np(_rp)
     if _R["dt"].search(_sl(_rp)) or any(_same_p(_nrp,md) for md in _move_dsts):continue
     if (_eb:=_rb(Path(_rp) if Path(_rp).is_absolute() else cp/_rp,524288)) is None:_py_edit_all_ok=False;continue
     _old_src=_eb.decode("utf-8","replace");_post=_old_src
     for _old,_new,_all in _pairs:_post=_post.replace(_old,_new,-1 if _all else 1)
     if _pt:
      _post=_ap_pt(_post,_pt,_rp)
      if _post is None:_2s_hit=True;_py_edit_all_ok=False;break
     if _sl(_rp).casefold().endswith(".py"):
      _om,_ook=_mask_defensive_py(_old_src);_pm,_pok=_mask_defensive_py(_post)
      if not _pok:_py_edit_all_ok=False
      _ou,_pu=_unesc(_om if _ook else _old_src),_unesc(_pm if _pok else _post)
     else:_ou,_pu=_unesc(_old_src),_unesc(_post)
     _ov=[int(m.group(1)) for m in _R["vrm"].finditer(_ou)];_pv=[int(m.group(1)) for m in _R["vrm"].finditer(_pu)]
     _o_ms=[m.group(0).casefold() for m in _R["bad"].finditer(_ou)];_p_ms=[m.group(0).casefold() for m in _R["bad"].finditer(_pu)]
     _oc={k:_o_ms.count(k) for k in set(_o_ms)};_pc={k:_p_ms.count(k) for k in set(_p_ms)}
     if _p_ms or any(v>4740 for v in _pv):_py_edit_all_ok=False
     if any(v>_oc.get(k,0) for k,v in _pc.items()) or (sum(v>4740 for v in _pv)>sum(v>4740 for v in _ov)) or (max(_pv,default=0)>max(4740,max(_ov,default=0))):_2s_hit=True;break
 _wr_model_hit=False
 if wr and add and (not ps or _svg_act or not all(_R["dt"].search(_sl(p)) for p in ps)):
  _scan_w=add_u
  if _py_edit_all_ok and not _is_write_tool:_scan_w=""
  elif tn.casefold() in {"write","write_file","write_to_file","create_file"} and not _pairs and not _pt and not (d.get("append") is True or d.get("Append") is True) and ps and all(_sl(p).casefold().endswith(".py") or _R["dt"].search(_sl(p)) for p in ps):
   if _R["bad"].search(add_u) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(add_u)):
    _wm,_wok=_mask_defensive_py(add)
    _scan_w=_unesc(_wm) if _wok else add_u
   else:_scan_w=""
  if _scan_w and (_R["bad"].search(_scan_w) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(_scan_w))):_wr_model_hit=True
 if (cmds and _unsafe_model_cmd_hit(raw_cmds)) or (wr and add_u and _R["agpl"].search(add_u) and (any(_R["dep"].search(_sl(p)) for p in ps) or (not all(_R["code"].search(_sl(p)) for p in ps) and not _is_agpl_denylist_json(ps,add)))) or _2s_hit or _wr_model_hit:return "UNSAFE_WORKER_MODEL_DENY"
 if cmds and (_R["lit"].search(cmds) or ((_R["car"].search(cmds) or "secret" in d or "account" in d) and (pin:=_orig(str(d.get("sut_origin") or d.get("base_origin") or ev.get("sut_origin") or ev.get("base_origin") or (om.group(1) if (om:=_R["ofl"].search(cmds)) else "")))) and any((o:=_orig(u)) and o!=pin for u in _R["url"].findall(cmds+" "+str(d.get("url") or d.get("target_url") or ""))))):return "SUT_CROSS_ORIGIN_SECRET_DENY"
 md,cl=str(d.get("mode") or ev.get("mode") or ev.get("phase") or "").casefold(),cmds.casefold()
 if cmds and (_payment_submit_hit(raw_cmds) or ("explor" in md+cl and ("card" in cl or "pan" in cl) and any((g:=re.sub(r"[ -]","",m.group(1))) not in _TPAN and _luhn(g) for m in _R["pan"].finditer(cmds)))):return "EXPLORATORY_PAYMENT_SUBMIT_DENY"
 if cmds and _R["up"].search(cmds) and any(not _R["red"].search(m.group(0)) for m in _R["trc"].finditer(cmds)):return "UNREDACTED_TRACE_UPLOAD_DENY"
 if wr and any(_R["tf"].search(_sl(p)) for p in ps) and ev.get("owner_authorized") is not True:
  rem="\n".join([*(str(d[k]) for k in ("old_string","Target") if isinstance(d.get(k),str)),*_ei(d,("old_string","Target")),*(l[1:] for l in str(d.get("patch") or d.get("Patch") or "").splitlines() if l.startswith("-") and not l.startswith("---"))])
  if not rem and tn.casefold() in {"write","write_file","write_to_file","create_file"}:rem="\n".join(b.decode("utf-8","replace") for rp in ps if (b:=_rb(Path(rp) if Path(rp).is_absolute() else cp/rp)) is not None)
  if (".knownDefect(" in rem and ".knownDefect(" not in add) or (any(x in (md+str(ev.get("branch") or "")+str(d.get("reason") or "")).casefold() for x in ("heal-ci","self_heal","auto_heal")) and (_R["skp"].search(add) or len(_R["asr"].findall(add))<len(_R["asr"].findall(rem)))):return "L6_ORACLE_IMMUTABILITY_DENY"
 if nb and _R["tos"].search(nb):return "INV-TOS-01"
 if _state_delete_blocked(raw_cmds,cp) or (tn.casefold() in {"delete","delete_file"} and any(s in _sl(p) for p in ps for s in (".chaos-engine",".git/worktrees"))):return "CE-STATE-IMMUTABLE-001"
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
