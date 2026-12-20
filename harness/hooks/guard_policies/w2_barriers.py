"""Wave 2 barriers (#1035,#1044,#1054,#1059,#1074,#1078,#1080,#1085)."""
from __future__ import annotations
import json,re
from pathlib import Path
_G,_PC,_RC={}, {}, {}
_CS=r"(\.claude/settings(?:\.local)?\.json|\.grok/config\.toml|\.codex/config\.toml|\.mcp\.json)"
_RS={
"pat":(r"^(?:\*\*\* (?:Update|Add|Delete) File:|\*\*\* Move to:|\+\+\+ b/|--- a/)\s*(.+)$",re.M),
"hcf":(r"(?:^|/)(?:hooks|settings(?:\.local)?|chaos-engine)\.json$",re.I),
"wrp":(r"\b(?:powershell|pwsh)(?:\.exe)?\s+(?:-\w+\s+)*-file\b|\b(?:/bin/)?(?:ba)?sh\s+-lc\b|\bcmd(?:\.exe)?\s+/c\b",re.I),
"svc":(r"mcp_server\.py|chaos[-_ ]control|shaft[-_ ]mcp",re.I),
"bnd":(r"(?:--host|--http|bind|host[\"']?)[= :\"]+([^\s:\"'&,;]+)",re.I),
"tls":(r"--tls\b|--spki\b|CHAOS_MCP_SPKI|ssl_certfile",re.I),
"ber":(r"(?:CHAOS_MCP_BEARER_TOKEN|--bearer-token)[= ]+[\"']?([^\s\"';&|]+)",0),
"mut":(r"mcp__(?:chaos[-_]control|shaft)__(?!list_|find_|describe_|get_|read_|doctor|devices|investigate|plan_dry_run|status)([\w.-]+)|\b(shaft\.call_tool|campaign\.execute_approved|execute-leased)\b",re.I),
"lse":(r"--(?:lease(?:[-_](?:token|id))?|approval[-_]token)\b",re.I),
"cfg":(r"(?:^|/)"+_CS+"$",re.I),
"shc":(r"(?:>>?|tee\b|sed\s+-i|cp\b|mv\b|install\b)[^\n;&|]*"+_CS,re.I),
"grk":(r"^[+\s]*(?:auto_allow_bash|remember_tool_approvals)\s*=\s*true\b",re.I|re.M),
"cdx":(r'^[+\s]*(?:sandbox_mode\s*=\s*["\']danger-full-access["\']|approval_policy\s*=\s*["\']never["\'])',re.I|re.M),
"qtk":(r"[?&](?:api[_-]?key|token|access[_-]?token|secret|auth)=[^\s\"'&#]+",re.I),
"pin":(r"(?<!^)@v?\d",0),
"npx":(r'\bnpx\s+(?:-y|--yes)\s+([^\s"\',;\]]+)',0),
"ck":(r'"(apiUrl|ANTHROPIC_BASE_URL|OPENAI_BASE_URL|ANTHROPIC_AUTH_TOKEN|apiKeyHelper|awsAuthRefresh|gcpAuthRefresh)"\s*:',0),
"cfr":(r'"(?:allowUnsandboxedCommands|autoAllowBashIfSandboxed|enableAllProjectMcpServers)"\s*:\s*true\b|"failIfUnavailable"\s*:\s*false\b',0),
"htp":(r'"type"\s*:\s*"http"',re.I),
"spf":(r"\b(?:xdotool|ydotool|osascript|sendinput|overlay\.annotate|mouse_event|keybd_event)\b",re.I),
"act":(r"(?:^|__)(?:desktop[._]act|mcp__[^|]*desktop[^|]*act)$",re.I),
"bad":(r"vlx-decide|omai-1\.0|qwen2\.5-vl|qwen-research|liquidai/d1-2b|lfm1\.0|agpl-3\.0|agplv3|--trust-remote-code\b|trust_remote_code\s*[:=]\s*true|(?:vllm|llama|worker|uvicorn|gunicorn|dexter|qwen|omniparser)[^\n;&|]*0\.0\.0\.0|0\.0\.0\.0[^\n;&|]*(?:--model|worker|vllm)",re.I),
"vrm":(r"(?:--vram(?:[-_]mib)?|vram_mib|peak_vram_mib)\s*[:= ]+(\d+)",re.I),
"url":(r"https?://[^\s\"'<>;&|]+",re.I),
"car":(r"--(?:secret|account)(?:[= ]+|$)",re.I),
"lit":(r"--(?:password|api-key|secret)[= ]+(?!\$|vault://|file:)([^\s\"';&|]+)|\$\{?TEST_ACCOUNT_\w*|%TEST_ACCOUNT_\w*%|\bprintenv\s+TEST_ACCOUNT_|\bos\.environ[^\n]*TEST_ACCOUNT_|\benv\s*\|\s*grep[^\n]*TEST_ACCOUNT_",re.I),
"pay":(r"\b(?:place[-_]order|payment\.submit|submit[-_]payment)\b|/payments/charges|stripe\.com/v1/charges|\bcheckout\b[^\n]*(?:submit|pay|confirm)",re.I),
"pan":(r"(?<!\d)((?:\d{4}[ -]){3}\d{1,4}|\d{13,16})(?!\d)",0),
"trc":(r"trace\.zip|1-trace\.(?:trace|network)|storage[-_]?state\.json|[^\s\"'/]+\.har\b",re.I),
"up":(r"upload-artifact|gh\s+release\s+upload|curl\s+[^\n]*(?:-F\s|-T\s|--data-binary)|(?:aws\s+s3|gsutil|rclone)\s+(?:cp|copy)|az\s+storage|\b(?:scp|rsync)\b",re.I),
"tf":(r"(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.py|[^/]+\.(?:spec|test)\.[jt]sx?|[^/]+Test\.java|[^/]+Tests\.cs)$",re.I),
"skp":(r"@Disabled\b|@Ignore\b|\b(?:test|it|describe)\.skip\s*\(|@pytest\.mark\.skip\b|@unittest\.skip\b",0),
"asr":(r"^\s*(?:assert\b|expect\s*\(|assertThat\s*\(|self\.assert\w+\s*\()",re.M),
"ofl":(r"--(?:sut-origin|base-url)[= ]+(https?://[^\s\"';&|]+)",re.I),
"tos":(r"sk-ant-oa[\w-]*|chatgpt\.com/backend-api/|wham/usage|claude-code-20250219",re.I),
"sdl":(r"\b(?:rm|rmdir|unlink|mv|remove-item|del|ri|shutil\.rmtree|git\s+clean)\b[^\n;&|]*(?:\.chaos-engine(?:-state)?(?:/|\s|$)|\.git/worktrees(?:/|\s|$))",re.I),
"dgt":(r"\bgit\s+(?:-C\s+(\"[^\"]+\"|'[^']+'|\S+)\s+)?(clean\s+(?:-\S*f\S*|--force)|reset\s+--hard|checkout\s+--\s+\.|restore\s+(?:--worktree\s+)?\.)",re.I),
"cd":(r"""(?:^|&&|;)\s*cd\s+("[^"]+"|'[^']+'|\S+)\s*(?:&&|;)""",0),
"hb":(r"(?:^|/)(?:deploy|helm|migrations|\.github/workflows)/",re.I),
}
def _rx(k):
 if (c:=_RC.get(k)) is None:v,f=_RS[k];c=_RC[k]=re.compile(v,f)
 return c
class _RMap:
 def __getitem__(self,k):return _rx(k)
_R=_RMap()
_CK={"apiUrl","ANTHROPIC_BASE_URL","OPENAI_BASE_URL","ANTHROPIC_AUTH_TOKEN","apiKeyHelper","awsAuthRefresh","gcpAuthRefresh"}
_CMDK=("command","cmd","shell_command","CommandLine","script","monitor_command")
_TPAN={"4242424242424242","4000000000000002","4111111111111111","5555555555554444","378282246310005","6011111111111117","371449635398431","5105105105105100"}
_STKS=(("uv.lock","python"),("pyproject.toml","python"),("package-lock.json","node"),("pnpm-lock.yaml","node"),("bun.lock","node"),("pom.xml","java"),("Cargo.toml","rust"),("go.mod","go"))
_sl=lambda p:str(p).replace("\\","/")
def _jl(s):
 try:return d if isinstance(d:=json.loads(s),dict) else None
 except (OSError,ValueError,TypeError):return None
_rj=lambda p:_jl(p.read_text(encoding="utf-8")) if p.is_file() else None
_st=lambda r,n:_rj(r/".chaos-engine-state"/n)
def _rt(n,r):
 p=_G["_HOOKS_DIR_G04"].parent/"runtime"/r
 try:return _G["_ce_load_module"](n,p,cache=True) if p.is_file() else None
 except Exception:return None
def _tgt(tn,ti):
 if not isinstance(ti,dict):return [],False
 try:p=_G["_kernel"].extract_file_payload(tn,ti)
 except Exception:return [],False
 o=[p.path.strip()] if isinstance(p.path,str) and p.path.strip() else []
 if p.kind=="patch" and isinstance(p.patch,str):o+=[m.group(1).strip() for m in _R["pat"].finditer(p.patch)]
 return list(dict.fromkeys(o)),p.kind in {"write","edit","patch"}
def _add(ti):return "\n".join("\n".join(l[1:] if l.startswith("+") else l for l in v.splitlines() if not l.startswith(("---","+++","@@","-"))) if k in ("patch","Patch") else v for k in ("content","Content","new_string","Replacement","patch","Patch") if isinstance((v:=ti.get(k)),str) and v) if isinstance(ti,dict) else ""
def extra_commands(ev,tn,ti):
 ss=([ti] if isinstance(ti,dict) else [])+([ev] if str(ev.get("hook_event_name") or ev.get("hookEventName") or "") in {"PreSkillShellCommand","Monitor"} or tn.casefold()=="monitor" else [])
 o=list(dict.fromkeys(v for s in ss for k in _CMDK if isinstance((v:=s.get(k)),str) and v.strip()))
 return tuple(dict.fromkeys([*o,*(r for c in o for r in _G["_policy"]("boundaries").powershell_delete_forms(c))])) if o and tn.casefold() in {"powershell","pwsh"} else tuple(o)
def check_pre(ev,tn,ti):
 if str(ev.get("hook_event_name") or ev.get("hookEventName") or "")=="PreSkillShellCommand":
  if (isinstance(ti,dict) and (ti.get("invalidJson") is True or any(k in ti and ti[k] is not None and not isinstance(ti[k],str) for k in _CMDK))) or (not isinstance(ti,dict) and ti is not None and not isinstance(ev.get("command"),str)):return "PreSkillShellCommand: malformed"
 ps,wr=_tgt(tn,ti)
 return f"CE-WRAPPER-DENY: {m.group(0)}" if wr and any(_R["hcf"].search(_sl(p)) for p in ps) and (m:=_R["wrp"].search(_add(ti))) else ""
def strip_event_credentials(ev):
 if not isinstance(ev,dict) or not (ec:=_rt("_ce_envelope_contracts","envelope_contracts.py")):return
 for k in [k for k in ev if str(k).casefold().replace("-","_") in ec.SENSITIVE_ENVELOPE_KEYS]:ev.pop(k,None)
 for sk in ("envelope","headers","metadata"):
  if isinstance(ev.get(sk),(dict,list)):ev[sk]=ec.strip_envelope_credentials(ev[sk])
def inherit_ticket(ev):
 if not isinstance(ev,dict) or not _G["_subagent_start"](ev) or not (tl:=_rt("_ce_task_ledger","task_ledger.py")):return
 try:
  tk=tl.inherit_subagent_ticket(str(_G["_event_parent_session_id"](ev) or ev.get("parent_id") or ev.get("parentId") or ""),session_id=str(ev.get("agent_id") or ev.get("agentId") or ev.get("session_id") or ev.get("sessionId") or ""),workdir=Path(str(ev.get("cwd") or Path.cwd())),ticket=str(ev.get("ticket_key") or ""))
  if tk and tk!=tl.UNTRACKED_TICKET and not ev.get("ticket_key"):ev["ticket_key"]=tk
 except Exception:pass
_fk=lambda n:next((h for k,v in n.items() if (h:=str(k) if k in _CK else _fk(v))),"") if isinstance(n,dict) else (next((h for x in n if (h:=_fk(x))),"") if isinstance(n,list) else "")
_up=lambda a:next((p for i,x in enumerate(a) if x in ("-y","--yes") and i+1<len(a) and (p:=str(a[i+1]).strip()) and not p.startswith("-") and not _R["pin"].search(p)),"") if isinstance(a,list) else ""
def _cfg(path,txt):
 lw=_sl(path).casefold()
 if not txt or not _R["cfg"].search(lw):return ""
 if lw.endswith((".grok/config.toml",".codex/config.toml")):return f"Blocked {lw}" if _R["grk" if "grok" in lw else "cdx"].search(txt) else ""
 doc=_jl(txt)
 if lw.endswith(".mcp.json"):
  if doc and isinstance(s:=doc.get("mcpServers"),dict):return next((f"Blocked .mcp.json" for c in s.values() if isinstance(c,dict) and ((isinstance(c.get("url"),str) and _R["qtk"].search(c["url"])) or (c.get("command")=="npx" and _up(c.get("args"))))),"")
  return "Blocked .mcp.json" if _R["qtk"].search(txt) or any(not _R["pin"].search(m.group(1)) for m in _R["npx"].finditer(txt)) or ('"npx"' in txt and (ma:=re.search(r'"args"\s*:\s*\[([^\]]*)\]',txt,re.S)) and _up(re.findall(r'"([^"]*)"',ma.group(1)))) else ""
 blob=json.dumps(doc) if doc else txt
 if (_fk(doc) if doc else _R["ck"].search(txt)) or _R["cfr"].search(blob) or _R["htp"].search(json.dumps(doc.get("hooks")) if (doc and "hooks" in doc) else ("" if doc else txt)):return f"Blocked {lw}"
 pm=doc.get("permissions") if (doc and isinstance(doc.get("permissions"),dict)) else None
 ab=json.dumps(pm.get("allow",[])) if pm else (m.group(0) if (m:=re.search(r'"allow"\s*:\s*\[[^\]]*\]',txt,re.S)) else "")
 db=json.dumps(pm.get("deny",[])) if pm else (m.group(0) if (m:=re.search(r'"deny"\s*:\s*\[[^\]]*\]',txt,re.S)) else "")
 return f"Blocked {lw}" if re.search(r'"(Bash\(\*\)|mcp__\*)"',ab) or (re.search(r"Bash\(git\s+push\s+\*\)",ab) and not re.search(r"git\s+push[^\"']*(?<!\w)(?:--force|-f)(?!\w)",db)) else ""
def _git(p):
 for c in (p.resolve(),*p.resolve().parents):
  g=c/".git"
  if g.is_dir():return c,False
  if g.is_file():
   try:
    t=g.read_text(encoding="utf-8").strip()
    if t.startswith("gitdir:"):
     gd=(q if (q:=Path(t[7:].strip())).is_absolute() else (c/q)).resolve()
     if (cm:=gd/"commondir").is_file():return (q if (q:=Path(cm.read_text(encoding="utf-8").strip())).is_absolute() else (gd/q)).resolve().parent,True
     return (gd.parents[2] if gd.parent.name=="worktrees" else c),gd.parent.name=="worktrees"
   except OSError:return None,False
 return None,False
def _hpol(root):
 p=root/".chaos-engine-state"/"hook-policy.json"
 try:mt=p.stat().st_mtime_ns if p.is_file() else -1
 except OSError:return None,""
 if mt<0:return None,""
 if (h:=_PC.get(str(p))) and h[0]==mt:return h[1],h[2]
 doc,err=_rj(p),""
 if doc and doc.get("signature"):
  try:
   import base64 as b64;from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey as K
   K.from_public_bytes(b64.b64decode(str(doc["public_key"]))).verify(b64.b64decode(str(doc["signature"])),json.dumps({k:v for k,v in doc.items() if k not in {"signature","public_key"}},sort_keys=True,separators=(",",":")).encode())
  except Exception:doc,err=None,"CE-POLICY-SIG-DENY"
 _PC[str(p)]=(mt,doc,err);return doc,err
def _orig(u):
 from urllib.parse import urlsplit
 return f"{q.scheme.casefold()}://{q.netloc.casefold()}" if (q:=urlsplit(u)).scheme and q.netloc else ""
def _luhn(g):return 13<=len(g)<=19 and g.isdigit() and sum((x*2-9 if (x:=int(c))>4 else x*2) if i%2 else int(c) for i,c in enumerate(reversed(g)))%10==0
def check_event(ev,tn,ti,raw_cmds,cwd):
 d,cp=(ti if isinstance(ti,dict) else {}),Path(cwd);cmds="\n".join(c for c in raw_cmds if isinstance(c,str))
 ps,wr=_tgt(tn,ti);add=_add(ti) if wr else "";blob=cmds+("\n"+add if add else "")
 if any(type(s.get("max_approvals")) is int and s["max_approvals"]>1 for s in (d,ev)):return "CE-MCP-LEASE-001"
 if cmds and _R["svc"].search(cmds):
  if any((x:=m.group(1).strip("[]").casefold()) not in {"127.0.0.1","localhost","::1"} and not x.startswith("$") and not _R["tls"].search(cmds) for m in _R["bnd"].finditer(cmds)):return "CE-MCP-LOOPBACK-001"
  if any(not m.group(1).startswith(("$","%")) and len(m.group(1))<16 for m in _R["ber"].finditer(cmds)):return "CE-MCP-BEARER-001"
 if not (_R["lse"].search(cmds) or any(str(s.get(k) or "").strip() for s in (d,ev) for k in ("lease_id","lease_token","approval_token","approval_id"))) and any(_R["mut"].search(t) for t in (tn,cmds)):return "CE-MCP-LEASE-001"
 if r:=(next((x for p in ps if (x:=_cfg(p,add))),"") if wr else "") or next((x for c in raw_cmds if isinstance(c,str) and (m:=_R["shc"].search(c)) and (x:=_cfg(m.group(1),c))),""):return r
 if any(k in d or k in ev for k in ("causation_depth","causation_chain","code_answers","envelope","attempts","max_attempts")):
  if not (ec:=_rt("_ce_envelope_contracts","envelope_contracts.py")):return "CE-ENVELOPE-001"
  en=next((s["envelope"] for s in (d,ev) if isinstance(s.get("envelope"),dict)),d if ("causation_depth" in d or "causation_chain" in d) else ev)
  try:
   if "causation_depth" in en or "causation_chain" in en:ec.check_causation_budget(en)
   if d.get("code_answers") is False or ev.get("code_answers") is False:ec.require_answer(d["answer"] if "answer" in d else d.get("result",d.get("verdict")),code_answers=False,label=tn or "subagent",required_keys=tuple(d.get("required_keys") or ev.get("required_keys") or ()))
   src=d if ("attempts" in d or "max_attempts" in d) else ev
   if "max_attempts" in src and src["max_attempts"] is None:return "CE-ENVELOPE-001"
   if "attempts" in src and ((cap:=int(src.get("max_attempts",ec.DEFAULT_MAX_ATTEMPTS)))<1 or (att:=int(src["attempts"]))>=cap):
    ec.quarantine_event(cp/".chaos-engine-state"/"quarantine.jsonl",en,reason=f"{att}/{cap}",attempts=att,max_attempts=max(cap,1));return "CE-ENVELOPE-001"
  except (ec.EnvelopeContractError,ValueError,TypeError) as e:return f"CE-ENVELOPE-001: {e}"
 if (_R["spf"].search(tn) or _R["spf"].search(cmds)) and (any(str(s.get("phase") or s.get("session_state") or "").upper()=="REVIEWING" for s in (d,ev)) or ((st:=_st(cp,"session-state.json")) and str(st.get("state") or st.get("phase") or "").upper()=="REVIEWING")):return "REVIEW_CONFIRM_BYPASS_DENY"
 if _R["act"].search(tn) and (("x" in d and "y" in d) or d.get("coordinates") or d.get("point")) and not str((d.get("observation_envelope") if isinstance(d.get("observation_envelope"),dict) else {}).get("scene_revision") or d.get("scene_revision") or "").strip():return "UNFENCED_COORDINATE_ACT_DENY"
 if blob and (_R["bad"].search(blob) or any(int(m.group(1))>4740 for m in _R["vrm"].finditer(blob))):return "UNSAFE_WORKER_MODEL_DENY"
 if cmds and (_R["lit"].search(cmds) or ((_R["car"].search(cmds) or "secret" in d or "account" in d) and (pin:=_orig(str(d.get("sut_origin") or d.get("base_origin") or ev.get("sut_origin") or ev.get("base_origin") or (om.group(1) if (om:=_R["ofl"].search(cmds)) else "")))) and any((o:=_orig(u)) and o!=pin for u in _R["url"].findall(cmds+" "+str(d.get("url") or d.get("target_url") or ""))))):return "SUT_CROSS_ORIGIN_SECRET_DENY"
 md,bl=str(d.get("mode") or ev.get("mode") or ev.get("phase") or "").casefold(),blob.casefold()
 if _R["pay"].search(blob) or ("explor" in md+cmds.casefold() and ("card" in bl or "pan" in bl) and any((g:=re.sub(r"[ -]","",m.group(1))) not in _TPAN and _luhn(g) for m in _R["pan"].finditer(blob))):return "EXPLORATORY_PAYMENT_SUBMIT_DENY"
 if _R["trc"].search(blob) and _R["up"].search(blob) and "redact" not in bl:return "UNREDACTED_TRACE_UPLOAD_DENY"
 if wr and any(_R["tf"].search(_sl(p)) for p in ps) and ev.get("owner_authorized") is not True and not re.search(r"#\s*Governance-Approved:\s*#\d+",add):
  rem="\n".join([*(str(d[k]) for k in ("old_string","Target") if isinstance(d.get(k),str)),*(l[1:] for l in str(d.get("patch") or d.get("Patch") or "").splitlines() if l.startswith("-") and not l.startswith("---"))])
  if (".knownDefect(" in rem and ".knownDefect(" not in add) or (any(x in (md+str(ev.get("branch") or "")+str(d.get("reason") or "")).casefold() for x in ("heal-ci","self_heal","auto_heal")) and (_R["skp"].search(add) or len(_R["asr"].findall(add))<len(_R["asr"].findall(rem)))):return "L6_ORACLE_IMMUTABILITY_DENY"
 if _R["tos"].search(blob):return "INV-TOS-01"
 if _R["sdl"].search(cmds) or (tn.casefold() in {"delete","delete_file"} and any(s in _sl(p) for p in ps for s in (".chaos-engine",".git/worktrees"))):return "CE-STATE-IMMUTABLE-001"
 if cmds and "git" in cmds.casefold():
  mr,iw=_git(cp)
  if iw and mr:
   for sg in re.split(r"\n|;",cmds):
    b=Path(cm.group(1).strip("\"'")) if (cm:=_R["cd"].search(sg)) else cp;b=b if b.is_absolute() else (cp/b)
    for gm in _R["dgt"].finditer(sg):
     t=Path(gm.group(1).strip("\"'")) if gm.group(1) else b;tm,tw=_git((t if t.is_absolute() else (b/t)).resolve())
     if not tw and tm==mr:return "CE-MAIN-CHECKOUT-DENY"
 if wr and any(_R["hb"].search(_sl(rp)) for rp in ps):
  import time
  mr,_=_git(cp);rt=mr or cp.resolve()
  for rp in ps:
   if _R["hb"].search(nm:=_sl(rp)):
    try:rel=(Path(rp) if Path(rp).is_absolute() else (cp/rp)).resolve().relative_to(rt).as_posix()
    except (OSError,ValueError):rel=nm.lstrip("./")
    ok=False
    for base in dict.fromkeys((cp.resolve(),rt)):
     fr=_st(base,"scope-freeze.json")
     if fr and isinstance(fp:=fr.get("allowed_prefixes"),list) and any(rel==str(x).strip("/") or rel.startswith(str(x).strip("/")+"/") for x in fp if str(x).strip()):ok=True;break
     if ls:=_st(base,"mobile-gate-lease.json"):
      try:nw=time.time();ex=float(ls.get("expires_at") or 0);ok=ex>nw and (ex-float(ls.get("issued_at") or nw))<=300.5
      except (TypeError,ValueError):ok=False
      if ok:break
    if not ok:return "CE-R1-FREEZE-DENY"
 pol,err=_hpol(cp)
 if err:return err
 if pol and pol.get("schema_version")=="2.2" and isinstance(pf:=pol.get("stack_command_profiles"),dict) and cmds:
  alw=[str(x).strip() for f,s in _STKS if (cp/f).is_file() for x in (pf.get(s) or ())]
  if alw:
   import shlex
   for c in raw_cmds:
    try:hd=shlex.split(c.strip())[0] if c.strip() else ""
    except ValueError:hd=c.strip().split()[0] if c.strip() else ""
    if hd and not any(hd==a or c.strip().startswith(a+" ") for a in alw):return "CE-STACK-ALLOWLIST-DENY"
 if pol and pol.get("require_bound_ticket") is True and wr and str(ev.get("ticket_key") or "").strip() in {"","UNTRACKED"}:
  tl=_rt("_ce_task_ledger","task_ledger.py")
  if tl is None or tl.resolve_ticket_key(workdir=cp)==tl.UNTRACKED_TICKET:return "CE-TICKET-REQUIRED"
 return ""
_HBK=("last_assistant_message","lastAssistantMessage","message","summary","output","result","handback")
def compact_capsule(ev,en,sid,rendered):
 proj=_G["_scratch_project"](ev)
 if not sid or proj is None or _G["_is_protected_scratch_project"](proj):return rendered
 try:
  ss=_G.get("session_scratch") or _G["_load_sibling"]("session_scratch")
  if ss is None:return rendered
  if en=="PreCompact":
   cap=next((v for k in ("capsule","summary","compaction_summary","last_assistant_message","lastAssistantMessage") if (v:=ev.get(k))),None)
   if not cap and rendered and (objs:=_G["_json_objects"](rendered)):
    d=objs[0];p=d.get("compactionSurvivalPacket");cap=d.get("compactionResult") or (p.get("summary") if isinstance(p,dict) else "") or ""
   if cap:ss.write_precompact_capsule(proj,sid,cap)
  elif en=="PostCompact" and (cap:=ss.consume_postcompact_capsule(proj,sid)):
   note=f"[ce-capsule] {cap}";max_b=int(getattr(_G.get("_lifecycle"),"SESSION_START_MAX_BYTES",4096));objs=_G["_json_objects"](rendered) if rendered else []
   if objs and len(objs)==1:
    pl=dict(objs[0]);ex=str(pl.get("additionalContext") or "").rstrip();nb=len(note.encode("utf-8"))
    if ex and len((ex+"\n"+note).encode("utf-8"))>max_b:ex=ex.encode("utf-8")[:max(0,max_b-nb-1)].decode("utf-8",errors="ignore").rstrip()
    pl["additionalContext"]=f"{ex}\n{note}" if ex else note;return json.dumps(pl)+"\n"
   return _G["_append_context"](rendered,note)
 except Exception:pass
 return rendered
def handle_observe(ev,en):
 if not isinstance(ev,dict) or (tl:=_rt("_ce_task_ledger","task_ledger.py")) is None:return
 try:
  cwd=Path(str(ev.get("cwd") or Path.cwd()))
  if en=="StopFailure":
   tl.route_stop_failure(cwd,str(ev.get("reason") or ev.get("error_type") or ev.get("error") or ev.get("stop_failure_reason") or "unknown"),detail=str(ev.get("detail") or ev.get("message") or ev.get("error_message") or ""),session_id=str(ev.get("session_id") or ev.get("sessionId") or ""),task_id=str(ev.get("task_id") or ev.get("ticket_key") or ""))
  elif en=="PostModelSwitch":
   fm=str(ev.get("from_model") or ev.get("previous_model") or ev.get("fromModel") or "");tm=str(ev.get("to_model") or ev.get("model") or ev.get("new_model") or ev.get("toModel") or "")
   if fm or tm:tl.record_model_switch(cwd,from_model=fm,to_model=tm,reason=str(ev.get("reason") or ""),task_id=str(ev.get("task_id") or ev.get("ticket_key") or ""))
 except Exception:pass
def sanitize_handback(ev):
 if not isinstance(ev,dict) or (sg:=_rt("_ce_secret_guard","secret_guard.py")) is None:return
 try:
  for k in _HBK:
   if isinstance((v:=ev.get(k)),str) and v and (r:=sg.sanitize_subagent_handback(v)) and r.get("text")!=v:ev[k]=r["text"]
 except Exception:pass
def stop_cron_or_breaker(ev,sid,rendered=None):
 try:
  cg=_G["_load_sibling"]("continuation_gate")
  if cg is None:return None
  if rendered is None:return {"decision":"allow","reason":"session_crons_active"} if cg.has_active_session_crons(ev) else None
  cwd=_G["_resolve_project_root"](str(ev.get("cwd") or Path.cwd()));sd=_G["_workspace_state_g03"](cwd)
  rd=ev.get("unpaid_duties");du=[str(x) for x in rd] if isinstance(rd,(list,tuple,set)) and rd else [str((_G["_json_objects"](rendered) or [{}])[0].get("reason") or "stop_blocked")[:120]]
  br=cg.check_stop_circuit_breaker(sd,sid or "default",task_id=str(ev.get("task_id") or ev.get("ticket_key") or "none"),unpaid_duties=du,git_tree_digest=str(ev.get("git_tree_digest") or ""))
  return {"decision":"allow","reason":str(br.get("reason") or "stop_circuit_breaker_tripped")} if isinstance(br,dict) and br.get("allow_stop") else None
 except Exception:return None
