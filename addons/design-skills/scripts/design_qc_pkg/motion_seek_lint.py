"""Static HTML/GSAP/WAAPI cold-seek linter (GSAP has separate commercial license)."""
from __future__ import annotations
import re
from pathlib import Path
from typing import Any
_ALLOW = re.compile(r"/\*\s*seek-lint:\s*allow\s*\*/|<!--\s*seek-lint:\s*allow\s*-->", re.I)
_SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script>", re.I | re.S)
_STYLE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.I | re.S)
_REL = re.compile(r"\b(?:tl|timeline|gsap)\s*\.\s*(to|from)\s*\(")
_FT = re.compile(r"\b(?:tl|timeline|gsap)\s*\.\s*fromTo\s*\(\s*(['\"])([^'\"]+)\1")
_INF = re.compile(r"\brepeat\s*:\s*-1\b")
_CAP = re.compile(r"data-duration\s*=|timelineCap|endTime\s*[:=]", re.I)
_ASYNC = re.compile(r"\bfetch\s*\(|\basync\b|\.then\s*\(|\bsetTimeout\s*\(|\bsetInterval\s*\(|addEventListener\s*\(\s*['\"]load['\"]")
_TL = re.compile(r"\b(?:gsap\.timeline|fromTo|registerTimeline|window\.__timeline)\b")
_MED = re.compile(r"\b(?:video|audio|vid|aud|\w+Video|\w+Audio)\s*(?:\.\s*play\s*\(|\.\s*currentTime\s*=)")
_CLK = re.compile(r"\b(?:Math\.random|Date\.now|performance\.now|requestAnimationFrame)\s*\(")
_REV = re.compile(r"\b(?:opacity|autoAlpha)\s*:\s*(?!0(?:\.0+)?\b)(?:0?\.\d+|[1-9]\d*(?:\.\d+)?)")
_HID = re.compile(r"\b(?:opacity|autoAlpha)\s*:\s*0(?:\.0+)?\b")
_XF = re.compile(r"\b(?:x|y|scale|width|height|top|left|transform)\s*:")
def _call(t: str, i: int) -> str:
 d = 0
 for j in range(i, len(t)):
  d += (t[j] == "(") - (t[j] == ")")
  if d == 0: return t[i:j+1]
 return t[i:]
def lint_motion_html(html: str, *, source: str = "<input>") -> dict[str, Any]:
 hits: list[dict[str, Any]] = []
 lines = html.splitlines()
 ln_of = lambda off: html.count("\n", 0, off) + 1
 ok_ln = lambda ln: 1 <= ln <= len(lines) and bool(_ALLOW.search(lines[ln-1]))
 add = lambda r, m, ln=1: hits.append({"rule": r, "file": source, "line": ln, "message": m})
 css = "\n".join(_STYLE.findall(html))
 hidden = {s.strip() for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css) if re.search(r"opacity\s*:\s*0(?:\.0+)?\b|visibility\s*:\s*hidden\b", m.group(2), re.I) for s in m.group(1).split(",") if s.strip()}
 vsels = {"video"} | {f"#{v}" if k.lower()=="id" else f".{c}" for tag in re.findall(r"<video\b[^>]*>", html, re.I) for k, v in re.findall(r"""\b(id|class)\s*=\s*["']([^"']+)["']""", tag, re.I) for c in (v.split() if k.lower()=="class" else [v.strip()])}
 has_cap, seen = bool(_CAP.search(html)), {}
 def _strip_js_comments(s: str) -> str:
  return re.sub(r"//[^\n]*|/\*.*?\*/", lambda m: "".join("\n" if c == "\n" else " " for c in m.group(0)), s, flags=re.S)
 for sm in _SCRIPT.finditer(html):
  body, base = _strip_js_comments(sm.group(1)), sm.start(1)
  for pat, rid, msg in ((_REL,"MS-01","relative tween banned; use .fromTo()"),(_MED,"MS-06","direct media mutation"),(_CLK,"MS-07","non-deterministic clock/RAF")):
   for m in pat.finditer(body):
    if not ok_ln(ln:=ln_of(base+m.start())): add(rid, f"{msg}: {m.group(0).strip()}", ln)
  for m in _FT.finditer(body):
   if ok_ln(ln:=ln_of(base+m.start())): continue
   sel, call = m.group(2).strip(), _call(body, body.find("(", m.start()))
   seen[sel] = seen.get(sel, 0) + 1
   if seen[sel] >= 2 and not re.search(r"\bimmediateRender\s*:\s*false\b", call): add("MS-02", f"tween #{seen[sel]} on '{sel}' needs immediateRender:false", ln)
   parts = call.split("{")
   if (sel in hidden or _HID.search(parts[1] if len(parts)>1 else "")) and not _REV.search(parts[2] if len(parts)>2 else call): add("MS-03", f"hidden '{sel}' lacks opacity/autoAlpha reveal", ln)
   if (sel in vsels or sel.startswith("video")) and _XF.search(call): add("MS-08", f"animate wrapper div, not <video> '{sel}'", ln)
  for m in _INF.finditer(body):
   if not has_cap and not ok_ln(ln:=ln_of(base+m.start())): add("MS-04", "repeat:-1 without finite cap", ln)
  if _TL.search(body) and (am := _ASYNC.search(body)) and not ok_ln(ln:=ln_of(base+am.start())): add("MS-05", f"async timeline reg ({am.group(0).strip()})", ln)
 for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
  if any(s.strip() in vsels for s in m.group(1).split(",")) and re.search(r"\b(?:animation|transform)\s*:", m.group(2), re.I): add("MS-08", f"CSS transform on <video> ({m.group(1).strip()})", 1)
 if re.search(r"@font-face\b", html, re.I) and not re.search(r"\bdocument\.fonts\.(?:load|ready)\b", html): add("MS-09", "@font-face without document.fonts.load()/ready", 1)
 return {"status": "fail" if hits else "pass", "file": source, "hits": hits, "rules": sorted({h["rule"] for h in hits})}
def lint_motion_paths(paths: list[str]) -> dict[str, Any]:
 hits = [h for raw in paths for h in lint_motion_html(Path(raw).read_text(encoding="utf-8"), source=raw)["hits"]]
 return {"status": "fail" if hits else "pass", "files": len(paths), "hits": hits, "rules": sorted({h["rule"] for h in hits})}
