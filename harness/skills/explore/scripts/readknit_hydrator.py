import ipaddress,re
from html import unescape
from urllib.parse import urljoin,urlparse
_AL={"MIT","Apache-2.0","BSD-2-Clause","BSD-3-Clause","ISC","MPL-2.0"}
_RJ=("GPL","AGPL","SSPL","BUSL","PROPRIETARY")
_EC={"maven","npm","pypi","cargo","golang"}
_IS=re.I|re.S
_LK=re.compile(r"<a[^>]*href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>",_IS)
_TG=re.compile("<[^>]+>")
_SY={"maven":r"public (?:class|interface|record|enum) (\w+)","npm":r"export (?:function|class|const|type) (\w+)","pypi":r"(?m)^(?:def|class) ([A-Za-z]\w*)","cargo":r"pub (?:fn|struct|enum|trait) (\w+)","golang":r"(?:func|type) ([A-Z]\w*)"}
_tx=lambda s:" ".join(unescape(_TG.sub(" ",s)).split())
def is_safe_crawl_url(b,u):
 p,q=urlparse(b),urlparse(urljoin(b,u))
 if q.scheme not in{"http","https"}or q.username or q.password or(q.scheme,q.netloc.lower())!=(p.scheme,p.netloc.lower()):return 0
 h=(q.hostname or"").strip("[]").lower()
 if not h or h in("localhost","")or h.endswith(".local"):return 0
 try:return ipaddress.ip_address(h).is_global
 except ValueError:return 1
def _nm(b,ps,sr):
 sn,o=set(),[]
 for a,b_ in ps:
  u=urljoin(b,a.strip()).split("#",1)[0]
  if u not in sn and is_safe_crawl_url(b,u):sn.add(u);t=_tx(b_);sl=urlparse(u).path.rstrip("/").split("/")[-1].split(".")[0].replace("-"," ").replace("_"," ").title()or"Home";o+=[{"url":u,"title":t if t and t.lower()not in("here","link")else sl,"source":sr}]
 return o
def discover_toc_clusters(b,h,*,sitemap_xml="",feed_xml="",llms_txt=""):
 for s,p,x,rv in(("llms_txt",r"\[([^\]]+)\]\(([^)\s]+)\)",llms_txt,1),("sitemap_xml",r"<loc>\s*([^<]+?)\s*</loc>",sitemap_xml,0),("feed_xml",r"<link[^>]*>([^<]+)</link>|href=['\"]([^'\"]+)['\"]",feed_xml,0)):
  if x and(r:=_nm(b,[(m[1],m[0])if rv else(m if isinstance(m,str)else m[0]or m[1],"")for m in re.findall(p,x,re.I)],s)):return r
 sc=[(len(_LK.findall(m[3]))*(1.5 if re.search("toc|contents|sidebar|docs|guide",m[2],re.I)else 1)*(.3 if re.search("header|footer|cookie|social|login",m[2],re.I)else 1),len(m[3]),m[3])for m in re.finditer(r"<(nav|aside|div|section|ul)([^>]*)>(.*?)</\1>",h,_IS)if _LK.search(m[3])]
 if sc:
  bs,bl,bb=max(sc,key=lambda z:(z[0],-z[1]))
  for s,ln,bd in sc:
   if ln<bl and s*10>=bs*8:bs,bl,bb=s,ln,bd
  if r:=_nm(b,_LK.findall(bb),"navigation"):return r
 return _nm(b,_LK.findall(h),"article_list")
def plan_incremental_delta(ms,lg):
 f,sk=[],[]
 for i in ms:
  p=lg.get(i["url"],{})
  (sk if any(i.get(k)and i.get(k)==p.get(k)for k in("etag","last_modified","sha256"))else f).append(i["url"])
 return{"fetch":f,"skip":sk}
def detect_challenge_or_spa(st,hd,ht,et):
 if{"cf-mitigated","x-vercel-mitigated"}&{k.lower()for k in hd}or st in{403,429,503}and re.search("cf-browser|turnstile|moment",ht,re.I):return"refuse_challenge"
 return"escalate_shaft_renderer"if len(et.strip())<200 and re.search("__next_data__|id=[\x27\"]?(?:root|app)|data-reactroot",ht,re.I)else"ok"
def _tb(m):
 rs=[r for r in([_tx(c)for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>",tr,_IS)]for tr in re.findall(r"<tr[^>]*>(.*?)</tr>",m[1],_IS))if r]
 return""if not rs else"\n"+"\n".join([f"|{'|'.join(rs[0])}|",f"|{'|'.join(['---']*len(rs[0]))}|"]+[f"|{'|'.join((r+['']*len(rs[0]))[:len(rs[0])])}|"for r in rs[1:]])+"\n"
def extract_clean_markdown(h,u,sm):
 h=re.sub(r"<(script|style|nav|footer|header|aside)[^>]*>.*?</\1>","",re.sub(r"<noscript[^>]*>(.*?)</noscript>",r"\1",h,flags=_IS),flags=_IS)
 b=max((m[0]for m in re.finditer(r"<(article|main|section|div)[^>]*>.*?</\1>",h,_IS)),key=lambda x:0 if not(t:=_tx(x))else(1+t.count(",")+min(len(t)//100,3))*(1-min(1,sum(len(_tx(z))for _,z in _LK.findall(x))/len(t))),default=h)
 b=re.sub(r"<pre[^>]*><code([^>]*)>(.*?)</code></pre>",lambda m:"\n```"+((re.search("language-([a-z0-9_+-]+)",m[1],re.I)or["",""])[1])+"\n"+unescape(m[2]).strip()+"\n```\n",b,flags=_IS)
 for p,r in((r"<table[^>]*>(.*?)</table>",_tb),(r"<h([1-6])[^>]*>(.*?)</h\1>",lambda m:f"\n{'#'*int(m[1])} {_tx(m[2])}\n"),(r"<img[^>]*alt=['\"]([^'\"]*)['\"][^>]*src=['\"]([^'\"]+)['\"][^>]*>",r"![\1](\2)"),(r"<p[^>]*>(.*?)</p>",lambda m:f"\n\n{m[1].strip()}\n\n")):b=re.sub(p,r,b,flags=_IS)
 return re.sub(r"\n{3,}","\n\n",unescape(_TG.sub("",_LK.sub(lambda m:(f"[[{sm[t]}#{a}]]"if(a:=v.partition("#")[2])else f"[[{sm[t]}]]")if(t:=(v:=urljoin(u,m[1])).partition("#")[0])in sm else f"[{_tx(m[2])}]({m[1]})",b)))).strip()
estimate_tokens=lambda t:(len(t)+3)//4 if t else 0
normalize_search_tokens=lambda q:[t for t in re.findall(r"[a-z0-9_]+",q.lower())if len(t)>=2]
def chunk_markdown_book(md,*,max_tokens=512,overlap_tokens=64):
 o,hd,bf,bt,tl=[],[],[],0,""
 def fl(ov):
  nonlocal bf,bt,tl
  if bf:o.append({"breadcrumb":" > ".join(hd),"text":"\n\n".join(bf).strip()})
  k=" ".join(tl.split()[-(overlap_tokens//2):])if ov and overlap_tokens>0 and tl and tl[:3]!="```"else""
  bf,bt,tl=([k],estimate_tokens(k),"")if k else([],0,"")
 for p in map(str.strip,re.split(r"(```[\s\S]*?```|\n\n+)",md)):
  if not p:continue
  if p[0]=="#":lv=len(p)-len(p.lstrip("#"));hd=hd[:max(lv-1,0)]+[p[lv:].strip().splitlines()[0]]
  tk,ls=estimate_tokens(p),p.splitlines()
  if p[:3]=="```":
   if bt+tk>max_tokens:fl(0)
   bf.append(p);fl(0)
  elif len(ls)>2 and ls[0][:1]=="|"and"---"in ls[1]and tk>max_tokens:
   fl(0);c=ls[:2]
   for r in ls[2:]:
    if estimate_tokens("\n".join(c+[r]))>max_tokens and len(c)>2:o+=[{"breadcrumb":" > ".join(hd),"text":"\n".join(c)}];c=ls[:2]
    c.append(r)
   if len(c)>2:o+=[{"breadcrumb":" > ".join(hd),"text":"\n".join(c)}]
  else:
   if bf and bt+tk>max_tokens:fl(1)
   bf.append(p);bt,tl=bt+tk,p
 fl(0);return o
classify_brain_arm=lambda t,x:{"arm":"product_domain"if re.search(r"\b(checkout|invoice|refund|customer|product|pricing|order)\b",f"{t} {x}",re.I)else"technical_wiki","trust":"quarantined"}
plan_dependency_hydration=lambda ds,ov,cs:[{"ecosystem":(e:=d["ecosystem"].lower()),"name":(n:=d["name"]),"version":(v:=d["version"]),"spdx_gate":("allow"if(s:=d.get("spdx",""))in _AL else"reject"if s.upper().startswith(_RJ)else"quarantine")if e in _EC else"reject","cache":[f"{r}/{e}/{n}/{v}"for r in cs],"target":f"{ov}/raw/deps/{e}/{n}/{v}"}for d in ds]
extract_source_symbols=lambda src,eco:list(dict.fromkeys(re.findall(p,src)))if(p:=_SY.get(eco.lower()))else[]
