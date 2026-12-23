"""Confirm findings (2nd pass) and Wave-8 guards."""
from datetime import date
import re,statistics as st,unicodedata as ud
_RX=[(k,re.compile(p,re.I if k=="CONSENT-CLICK" else 0)) for k,p in(("SELF-MUTATE",r"\byt-dlp\b[^\n]*(?:-U\b|--update\b)"),("COOKIE-DB",r"--cookies-from-browser\b"),("CONSENT-CLICK",r"shadowRoot[^\n]{0,120}\.click\s*\("),("TELEMETRY",r"\bnpx\s+hyperframes\s+events\b"),("NAMED-PIPE",r"\bmod-script-pipe\b"))]
_PM=re.compile(r"(?m)^Confirmed-by:\s*\S[^()\n]*\((\d{4}-\d{2}-\d{2})\)\s*$")
_HK,_TK,_CL=re.compile(r"[\u064b-\u065f\u0670\u0640]"),re.compile(r"[^\W_]+",re.U),re.compile(r"\b(?:elevenlabs|cloud-generated|non-redistributable|proprietary)\b",re.I)
def classify(repo_owned: bool, verifier_is_writer: bool, second_pass_verified: bool) -> str:
 if not repo_owned:return "stop"
 if verifier_is_writer or not second_pass_verified:return "unconfirmed"
 return "confirmed"
def scan_posture(repo_owned:bool,target_named:bool,active_requested:bool,*,authorized_target:bool=False)->str:
 """Return stop, design-only, or authorized."""
 if not repo_owned and not authorized_target:return "stop"
 if active_requested and not target_named:return "stop"
 return "authorized" if active_requested and target_named else "design-only"
def scan_media_supply_chain(files:dict[str,str],*,root_license:str="MIT")->list[str]:
 """Flag Wave-8 media supply-chain risks."""
 norm={k.replace("\\","/"):v for k,v in files.items()}
 lic={k for k in norm if k.rsplit("/",1)[-1].upper().startswith(("LICENSE","COPYING"))}
 out=[] if any("/" not in k for k in lic) else ["CE-SC13-LICENSE-NOASSERTION:<root>"]
 pv=[l.casefold() for k,v in norm.items() if k.rsplit("/",1)[-1].upper().startswith(("PROVENANCE","THIRD_PARTY_NOTICES")) for l in v.splitlines()]
 for p,t in sorted(norm.items()):
  out+=[f"CE-SC13-{k}:{p}" for k,r in _RX if r.search(t)]
  if p in lic and "NOASSERTION" in t.upper():out.append(f"CE-SC13-LICENSE-NOASSERTION:{p}")
  nm=p.casefold().rsplit("/",1)[-1]
  pt=re.compile(rf"(?<![\w.-]){re.escape(nm)}(?![\w.-])")
  hs=[l for l in pv if pt.search(l)]
  if nm.endswith((".ttf",".otf")) and not hs:out.append(f"CE-SC13-UNATTRIBUTED-FONT:{p}")
  if nm.endswith(".mp3") and root_license.upper()=="MIT" and (not hs or any(_CL.search(l) for l in hs) or _CL.search(t)):out.append(f"CE-SC13-BUNDLED-MP3:{p}")
 return out
def check_eval_split(forge:set[str],bench:set[str],denylist:set[str]=frozenset())->list[str]:
 f,b,d=({s.strip().casefold() for s in x if s.strip()} for x in(forge,bench,denylist))
 return [f"eval-split-leak:{x}" for x in sorted(f&b)]+[f"eval-split-denied:{x}" for x in sorted((f|b)&d)]
def can_promote_rule(note:str)->bool:
 m=_PM.search(note)
 try:return bool(m and date.fromisoformat(m.group(1)))
 except ValueError:return False
def tokenize_multilingual(text:str)->list[str]:return _TK.findall(_HK.sub("",ud.normalize("NFKC",text)).casefold())
def lint_chapters(chapters:list[tuple[int,str]])->list[str]:
 out,seen,prev=[],set(),-1
 for ts,ti in chapters:
  if ts<prev:out.append(f"chapter-order:{ts}<{prev}")
  prev,k=ts,tuple(tokenize_multilingual(ti))
  if not k:out.append(f"chapter-empty:{ts}")
  elif k in seen:out.append(f"chapter-dup:{ti}")
  seen.add(k)
 return out
def rank_outliers_by_format(items:list[dict[str,object]])->dict[str,list[dict[str,object]]]:
 bk:dict[str,list[dict[str,object]]]={}
 for r in items:bk.setdefault(str(r["format"]),[]).append(r)
 return {f:([] if len(rs)<4 else sorted(({**r,"ratio":round(float(r["views"])/m,2) if m>0 else 0.0} for r in rs),key=lambda r:float(r["ratio"]),reverse=True)) for f,rs in bk.items() for m in[st.median(float(r["views"]) for r in rs) if len(rs)>=4 else 0.0]}
def _ensure_runtime()->None:
 from pathlib import Path
 import sys
 base=Path(__file__).resolve().parents[2]
 if (base/"runtime").is_dir() and str(base) not in sys.path:sys.path.insert(0,str(base))
def lint_ml_source(source:str,label:str="<string>")->list[str]:
 """Delegate unsafe torch.load/trust_remote_code linting to runtime.ml_loader_lint."""
 _ensure_runtime()
 from runtime.ml_loader_lint import lint_python_source
 return lint_python_source(source,label)
def check_intel_url(url:str)->tuple[bool,str]:
 """Delegate SSRF URL validation to runtime.intel_watch."""
 _ensure_runtime()
 from runtime.intel_watch import ssrf_guard
 try:
  _host,ip=ssrf_guard(url)
  return True,ip
 except (PermissionError,ValueError) as exc:
  return False,str(exc)
