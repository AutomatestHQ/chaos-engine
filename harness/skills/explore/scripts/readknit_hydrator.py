import ipaddress,posixpath,re,socket
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin,urlparse
_AL={"MIT","Apache-2.0","BSD-2-Clause","BSD-3-Clause","ISC","MPL-2.0"}
_RJ=re.compile(r"\b(?:A?GPL|SSPL|BUSL|PROPRIETARY)\b",re.I)
_EC={"maven","npm","pypi","cargo","golang"}
_MAX_HTML=262144
_NUM_IP=re.compile(r"(?:0x[0-9a-f]+|0[0-7]+|\d+)(?:\.(?:0x[0-9a-f]+|0[0-7]+|\d+)){0,3}",re.I)
_BAD_SCHEME=re.compile(r"^\s*(?:javascript|vbscript|data)\s*:",re.I)
_SEG_PLAIN=re.compile(r"^[A-Za-z0-9@._+-]+$")
_SEG_MAVEN=re.compile(r"^[A-Za-z0-9._:+-]+$")
_SKIP_TAGS=frozenset({"script","style","nav","footer","header","aside"})
_CONT_TAGS=frozenset({"nav","aside","div","section","ul"})
_BODY_TAGS=frozenset({"article","main","section","div"})
_SY={"maven":r"public (?:class|interface|record|enum) (\w+)","npm":r"export (?:function|class|const|type) (\w+)","pypi":r"(?m)^(?:def|class) ([A-Za-z]\w*)","cargo":r"pub (?:fn|struct|enum|trait) (\w+)","golang":r"(?:func|type) ([A-Z]\w*)"}
def _clean_href(raw):
 s="".join(ch for ch in (raw or "") if ord(ch)>=32).strip()
 return "" if not s or _BAD_SCHEME.match(s) else s
_NAT64=ipaddress.IPv6Network("64:ff9b::/96")
def _safe_seg(val,*,allow_slash=False,allow_colon=False):
 s=str(val or "").strip()
 if not s or "\x00" in s or "\\" in s or s.startswith("/") or s.endswith("/") or "//" in s or (not allow_colon and re.match(r"^[A-Za-z]:",s)):raise ValueError(f"unsafe path segment: {val!r}")
 if not allow_slash and "/" in s:raise ValueError(f"slash disallowed: {val!r}")
 pat=_SEG_MAVEN if allow_colon else _SEG_PLAIN
 for part in (s.split("/") if allow_slash else [s]):
  if part in ("",".","..") or not pat.fullmatch(part) or part.startswith(":") or part.endswith(":"):raise ValueError(f"invalid segment: {val!r}")
 return s
def is_safe_crawl_url(b,u):
 p,q=urlparse(b),urlparse(urljoin(b,u))
 if q.scheme not in {"http","https"} or "@" in q.netloc or (q.scheme,q.netloc.lower())!=(p.scheme,p.netloc.lower()):return False
 h=(q.hostname or "").strip("[]").lower().rstrip(".")
 if not h or h=="localhost" or h.endswith((".localhost",".local",".internal",".arpa")):return False
 try:
  ip=ipaddress.ip_address(h)
  if isinstance(ip,ipaddress.IPv6Address):
   if ip.ipv4_mapped is not None:ip=ip.ipv4_mapped
   elif ip in _NAT64:ip=ipaddress.IPv4Address(int(ip)&0xFFFFFFFF)
  return bool(ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_unspecified)
 except ValueError:pass
 if _NUM_IP.fullmatch(h):return False
 try:socket.inet_aton(h);return False
 except OSError:return True
class _TocParser(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True)
  self.all_links=[];self.containers=[];self._cstack=[];self._a=None;self._tlen=0
 def handle_starttag(self,tag,attrs):
  t=tag.lower();ad=dict(attrs)
  if t in _CONT_TAGS:self._cstack.append((" ".join(f"{k}={v}" for k,v in attrs if v),len(self.all_links),self._tlen))
  if t=="a":self._a=[ad.get("href") or "",[]]
 def handle_endtag(self,tag):
  t=tag.lower()
  if t=="a" and self._a is not None:
   href,txt=self._a;self._a=None
   if href:self.all_links.append((href," ".join("".join(txt).split())))
  elif t in _CONT_TAGS and self._cstack:
   attr,ls,ts=self._cstack.pop()
   self.containers.append((attr,ls,len(self.all_links),self._tlen-ts))
 def handle_data(self,data):
  self._tlen+=len(data)
  if self._a is not None:self._a[1].append(data)
class _MdParser(HTMLParser):
 def __init__(self,base_url,slug_map):
  super().__init__(convert_charrefs=True)
  self.u=base_url;self.sm=slug_map;self.skip=0;self.out=[];self.in_pre=False;self.code_lang="";self.code_buf=[]
  self.in_table=False;self.rows=[];self.row=None;self.cell=None;self.in_h=0;self.h_buf=[];self.a_href=None;self.a_buf=[]
 def _emit(self,s):
  if self.a_href is not None:self.a_buf.append(s)
  elif self.cell is not None:self.cell.append(s)
  elif self.in_h:self.h_buf.append(s)
  else:self.out.append(s)
 def handle_starttag(self,tag,attrs):
  t=tag.lower();ad=dict(attrs)
  if t in _SKIP_TAGS:self.skip+=1;return
  if self.skip:return
  if t=="pre":self.in_pre=True;self.code_lang="";self.code_buf=[]
  elif t=="code" and self.in_pre:
   m=re.search(r"language-([a-z0-9_+-]+)",ad.get("class") or "",re.I)
   if m:self.code_lang=m.group(1)
  elif t=="table":self.in_table=True;self.rows=[]
  elif t=="tr" and self.in_table:self.row=[]
  elif t in ("th","td") and self.row is not None:self.cell=[]
  elif len(t)==2 and t[0]=="h" and t[1] in "123456":self.in_h=int(t[1]);self.h_buf=[]
  elif t=="p":self._emit("\n\n")
  elif t=="a":self.a_href=_clean_href(ad.get("href"));self.a_buf=[]
  elif t=="img":
   src=_clean_href(ad.get("src"))
   if src:self._emit(f"![{(ad.get('alt') or '').strip()}]({src})")
 def handle_endtag(self,tag):
  t=tag.lower()
  if t in _SKIP_TAGS:self.skip=max(0,self.skip-1);return
  if self.skip:return
  if t=="pre" and self.in_pre:
   self.in_pre=False;self.out.append(f"\n```{self.code_lang}\n{''.join(self.code_buf).strip()}\n```\n")
  elif t in ("th","td") and self.cell is not None and self.row is not None:
   self.row.append(" ".join("".join(self.cell).split()));self.cell=None
  elif t=="tr" and self.row is not None:
   if self.row:self.rows.append(self.row)
   self.row=None
  elif t=="table" and self.in_table:
   self.in_table=False
   if self.rows:
    w=len(self.rows[0])
    lines=[f"|{'|'.join(self.rows[0])}|",f"|{'|'.join(['---']*w)}|"]+[f"|{'|'.join((r+['']*w)[:w])}|" for r in self.rows[1:]]
    self.out.append("\n"+"\n".join(lines)+"\n")
  elif len(t)==2 and t[0]=="h" and t[1] in "123456" and self.in_h:
   lv=self.in_h;self.in_h=0;self.out.append(f"\n{'#'*lv} {' '.join(''.join(self.h_buf).split())}\n")
  elif t=="p":self._emit("\n\n")
  elif t=="a" and self.a_href is not None:
   href=self.a_href;txt=" ".join("".join(self.a_buf).split());self.a_href=None
   if href:
    v=urljoin(self.u,href);base,_,anc=v.partition("#")
    if base in self.sm:self._emit(f"[[{self.sm[base]}#{anc}]]" if anc else f"[[{self.sm[base]}]]")
    else:self._emit(f"[{txt}]({href})")
   elif txt:self._emit(txt)
 def handle_data(self,data):
  if self.skip:return
  if self.in_pre:self.code_buf.append(data)
  else:self._emit(data)
def _nm(b,ps,sr):
 sn,o=set(),[]
 for a,b_ in ps:
  u=urljoin(b,a.strip()).split("#",1)[0]
  if u not in sn and is_safe_crawl_url(b,u):
   sn.add(u);t=" ".join(unescape(b_).split())
   sl=urlparse(u).path.rstrip("/").split("/")[-1].split(".")[0].replace("-"," ").replace("_"," ").title() or "Home"
   o.append({"url":u,"title":t if t and t.lower() not in ("here","link") else sl,"source":sr})
 return o
def discover_toc_clusters(b,h,*,sitemap_xml="",feed_xml="",llms_txt=""):
 for s,p,x,rv in (("llms_txt",r"\[([^\]]+)\]\(([^)\s]+)\)",llms_txt,1),("sitemap_xml",r"<loc>\s*([^<]+?)\s*</loc>",sitemap_xml,0),("feed_xml",r"<link[^>]*>([^<]+)</link>|href=['\"]([^'\"]+)['\"]",feed_xml,0)):
  if x and (r:=_nm(b,[(m[1],m[0]) if rv else (m if isinstance(m,str) else m[0] or m[1],"") for m in re.findall(p,x[:_MAX_HTML],re.I)],s)):return r
 tp=_TocParser();tp.feed((h or "")[:_MAX_HTML]);tp.close()
 sc=[((le-ls)*(1.5 if re.search("toc|contents|sidebar|docs|guide",attr,re.I) else 1)*(.3 if re.search("header|footer|cookie|social|login",attr,re.I) else 1),ln,ls,le) for attr,ls,le,ln in tp.containers if le>ls]
 if sc:
  bs,bl,bls,ble=max(sc,key=lambda z:(z[0],-z[1]))
  for s,ln,ls,le in sc:
   if ln<bl and s*10>=bs*8:bs,bl,bls,ble=s,ln,ls,le
  if r:=_nm(b,tp.all_links[bls:ble],"navigation"):return r
 return _nm(b,tp.all_links,"article_list")
def plan_incremental_delta(ms,lg):
 f,sk=[],[]
 for i in ms:
  p=lg.get(i["url"],{})
  (sk if any(i.get(k) and i.get(k)==p.get(k) for k in ("etag","last_modified","sha256")) else f).append(i["url"])
 return {"fetch":f,"skip":sk}
def detect_challenge_or_spa(st,hd,ht,et):
 h=(ht or "")[:_MAX_HTML]
 if {"cf-mitigated","x-vercel-mitigated"}&{k.lower() for k in hd} or st in {403,429,503} and re.search("cf-browser|turnstile|moment",h,re.I):return "refuse_challenge"
 return "escalate_shaft_renderer" if len(et.strip())<200 and re.search("__next_data__|id=[\x27\"]?(?:root|app)|data-reactroot",h,re.I) else "ok"
def extract_clean_markdown(h,u,sm):
 p=_MdParser(u,sm);p.feed((h or "")[:_MAX_HTML]);p.close()
 return re.sub(r"\n{3,}","\n\n","".join(p.out)).strip()
estimate_tokens=lambda t:(len(t)+3)//4 if t else 0
normalize_search_tokens=lambda q:[t for t in re.findall(r"[a-z0-9_]+",q.lower()) if len(t)>=2]
def chunk_markdown_book(md,*,max_tokens=512,overlap_tokens=64):
 o,hd,bf,bt,tl=[],[],[],0,""
 n_ov=max(0,overlap_tokens//2)
 def fl(ov):
  nonlocal bf,bt,tl
  if bf:o.append({"breadcrumb":" > ".join(hd),"text":"\n\n".join(bf).strip()})
  k=" ".join(tl.split()[-n_ov:]) if ov and n_ov>0 and tl and tl[:3]!="```" else ""
  bf,bt,tl=([k],estimate_tokens(k),"") if k else ([],0,"")
 for p in map(str.strip,re.split(r"(```[\s\S]*?```|\n\n+)",md)):
  if not p:continue
  if p[0]=="#":
   lv=len(p)-len(p.lstrip("#"));title=(p[lv:].strip().splitlines() or [""])[0]
   if title:hd=hd[:max(lv-1,0)]+[title]
  tk,ls=estimate_tokens(p),p.splitlines()
  if p[:3]=="```":
   if bt+tk>max_tokens:fl(0)
   bf.append(p);fl(0)
  elif len(ls)>2 and ls[0][:1]=="|" and "---" in ls[1] and tk>max_tokens:
   fl(0);c=ls[:2]
   for r in ls[2:]:
    if estimate_tokens("\n".join(c+[r]))>max_tokens and len(c)>2:o+=[{"breadcrumb":" > ".join(hd),"text":"\n".join(c)}];c=ls[:2]
    c.append(r)
   if len(c)>2:o+=[{"breadcrumb":" > ".join(hd),"text":"\n".join(c)}]
  else:
   if bf and bt+tk>max_tokens:fl(1)
   bf.append(p);bt,tl=bt+tk,p
 fl(0);return o
classify_brain_arm=lambda t,x:{"arm":"product_domain" if re.search(r"\b(checkout|invoice|refund|customer|product|pricing|order)\b",f"{t} {x}",re.I) else "technical_wiki","trust":"quarantined"}
def plan_dependency_hydration(ds,ov,cs):
 if "\x00" in str(ov):raise ValueError("invalid overlay")
 ov_s=str(ov).rstrip("/")
 out=[]
 for d in ds:
  e=_safe_seg(str(d.get("ecosystem") or "").lower())
  n=_safe_seg(d.get("name"),allow_slash=(e in ("npm","golang")),allow_colon=(e=="maven"))
  v=_safe_seg(d.get("version"))
  s=str(d.get("spdx") or "").strip()
  gate="reject" if (e not in _EC or _RJ.search(s)) else ("allow" if s in _AL else "quarantine")
  base=posixpath.normpath(f"{ov_s}/raw/deps/{e}")
  target=posixpath.normpath(f"{base}/{n}/{v}")
  if not target.startswith(base+"/"):raise ValueError(f"path escape: {target}")
  caches=[]
  for r in cs:
   if "\x00" in str(r):raise ValueError("invalid cache root")
   cb=posixpath.normpath(f"{str(r).rstrip('/')}/{e}")
   ct=posixpath.normpath(f"{cb}/{n}/{v}")
   if not ct.startswith(cb+"/"):raise ValueError(f"cache escape: {ct}")
   caches.append(ct)
  out.append({"ecosystem":e,"name":n,"version":v,"spdx_gate":gate,"cache":caches,"target":target})
 return out
extract_source_symbols=lambda src,eco:list(dict.fromkeys(re.findall(p,src))) if (p:=_SY.get(eco.lower())) else []
