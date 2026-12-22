"""ECR/DeskDive/WAT."""
import math,re
from urllib.parse import urlsplit
SEV={"blocker":4,"high":3,"medium":2,"low":1};_OK={"MIT","Apache-2.0"};_COM={"payment","transfer","purchase","commit","checkout_pay"}
_HDR=re.compile(r"(?i)(?:(?:proxy-)?authorization\s*[:=]\s*(?:bearer|basic)\s+\S+|(?:set-)?cookie\s*:\s*\S+)")
_ORA=re.compile(r"(?i)(?:^|/)(?:l6|oracle|oracles|golden|expected)(?:[/._-]|$)|\.knownDefect\(")
_a=lambda o,r:{"allow":o,"reason":r};_g=lambda d,k,v="":str(d.get(k)or v);_sv=lambda v:s if(s:=str(v or"low").lower())in SEV else"low";_ls=lambda x:x if isinstance(x,(list,tuple))else()
def gate_witness_replay(cs):
 ok,q=[],[]
 for c in cs:
  if not isinstance(c,dict):q+=[{"quarantine_reason":"bad"}];continue
  d=dict(c);v=d.get("witness_replayed")is True and d.get("witness_confirmed")is True
  (d.update(severity=_sv(d.get("severity")))or ok.append(d))if v else(d.update(quarantine_reason="unverified")or q.append(d))
 return ok,q
def merge_persona_findings(reps,traces=()):
 miss,rts,cs,m=[],set(),[],{}
 for i,r in enumerate(_ls(reps)):
  if not isinstance(r,dict):miss+=[f"p-{i}"];continue
  nm,rv,cd=_g(r,"persona",f"p-{i}"),r.get("routes_visited"),r.get("candidates")
  if not("persona"in r and type(rv)is list and type(cd)is list):miss+=[nm];continue
  rts|={str(x)for x in rv if x};cs+=[{**c,"persona":c.get("persona",nm)}if isinstance(c,dict)else c for c in cd]
 ver,unver=gate_witness_replay(cs)
 for it in ver:
  rt,fp,sv,p=_g(it,"route","/"),_g(it,"fingerprint"),_sv(it.get("severity")),str(it["persona"])
  rts|={rt};e=m.setdefault((rt,fp),{"defect_id":_g(it,"defect_id",f"{rt}:{fp}"),"route":rt,"fingerprint":fp,"severity":sv,"personas":[]})
  e["severity"]=max(e["severity"],sv,key=SEV.get);e["personas"]=sorted({*e["personas"],p})
 vt=[t for t in _ls(traces)if isinstance(t,dict)and t.get("schema")=="shaft.ecr.trace/v1"]
 tr,td,ta={str(t["route"])for t in vt if t.get("route")},{str(t["defect_id"])for t in vt if t.get("defect_id")},{(str(t["route"]),str(f))for t in vt if t.get("route")and(f:=t.get("fingerprint")or t.get("anchor"))}
 rows=sorted(m.values(),key=lambda d:(-SEV[d["severity"]],d["route"],d["fingerprint"]))
 for x in rows:x["locked_by_trace"]=x["defect_id"]in td or(x["route"],x["fingerprint"])in ta
 cov=sorted(rts&tr);lk=[x["defect_id"]for x in rows if x["locked_by_trace"]];ul=[x["defect_id"]for x in rows if not x["locked_by_trace"]]
 return{"verified_findings":rows,"unverified_observations":unver,"missing_handback":miss,"locked_defects":lk,"unlocked_defects":ul,"route_coverage":{"total_routes":len(rts),"covered_routes":cov,"uncovered_routes":sorted(rts-tr),"coverage_pct":round(len(cov)/len(rts)*100,2)if rts else 0.0}}
def check_scene_revision(e,o):
 ok=type(e)is not bool and type(o)is not bool and e==o
 return{"ok":ok,"action":"ack"if ok else"nack","reason":"match"if ok else"stale_scene_revision"}
def check_reviewing_action(st,*,synthetic=False,llmhf_filtered=False):
 rv=str(st).upper()=="REVIEWING";ok=not(rv and(synthetic or llmhf_filtered))and not llmhf_filtered
 return _a(ok,"ok"if ok else"reviewing_no_synthetic_bypass"if rv else"blind_llmhf_filter")
def check_mic_mode(r,*,offline_strict=True,cloud_fallback=False):
 bc=offline_strict and cloud_fallback;ok=not bc and type(r)is not bool and isinstance(r,(int,float))and math.isfinite(r)and r>0
 return _a(ok,"ok"if ok else"offline_strict_no_cloud"if bc else"silent_mic_input")
def select_cu_worker(cs,*,max_vram_mib=4740,gpu_temp_c=0.0,gpu_busy=False):
 t=gpu_temp_c
 if not(type(t)in(int,float)and math.isfinite(t))or t>=95:return{"selected":None,"reason":"thermal_abort","rejected":[]}
 ok,rej,pz,vm=[],[],t>=90,lambda d:d.get("vram_mib",0)
 for c in cs:
  if not isinstance(c,dict):rej+=[{"name":"","reason":"bad"}];continue
  sp,vr=_g(c,"spdx"),vm(c)
  w="trust_remote_code"if c.get("trust_remote_code")else f"spdx:{sp}"if sp not in _OK else"bad_vram"if type(vr)is not int or vr<0 else"vram_cap"if vr>max_vram_mib else("thermal_pause"if pz else"gpu_mutex_busy")if vr and(gpu_busy or pz)else""
  rej+=[{"name":_g(c,"name"),"reason":w}]if w else ok.append(c)or[]
 if not ok:return{"selected":None,"reason":"none","rejected":rej}
 b=min(ok,key=lambda x:(vm(x),_g(x,"name")));return{"selected":_g(b,"name"),"vram_mib":vm(b),"reason":"ok","rejected":rej}
def check_oracle_mutation(t,*,actor_tier="explorer",approved=False):
 ok=not(_ORA.search(str(t or""))and(not approved or str(actor_tier).lower()=="explorer"));return _a(ok,"ok"if ok else"l6_oracle_mutation_refused")
def check_navigation_action(orig,url,*,action="navigate",has_secret=False,user_confirmed=False):
 o=lambda u:(p:=urlsplit(str(u or"")),s:=p.scheme.lower(),(s,(p.hostname or"").lower(),p.port or(443 if s=="https"else 80 if s=="http"else 0)))[2]
 try:o1,o2=o(orig),o(url)
 except ValueError:return _a(False,"invalid_url")
 if has_secret and o1!=o2:return _a(False,"cross_origin_secret_deny")
 ok=user_confirmed or str(action or"").lower()not in _COM;return _a(ok,"ok"if ok else"payment_confirm_required")
def check_trace_upload(t,*,path="trace.json"):
 from runtime import secret_guard,self_modify
 s=str(t or"");rs=set(secret_guard.findings(path,s.encode(),set(),[]))
 if _HDR.search(s):rs|={"hdr"}
 if self_modify.scrub_witness_text(s)!=s:rs|={"tok"}
 return{"allow":not rs,"reasons":sorted(rs)}
