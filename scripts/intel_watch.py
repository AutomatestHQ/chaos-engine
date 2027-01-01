#!/usr/bin/env python3
"""Bi-weekly upstream AI-agent & GEO spec watcher (stdlib only).
Exit codes: 0 clean/init ok, 2 confirmed drift, 1 error.
"""
from __future__ import annotations
import argparse, hashlib, http.client, ipaddress, json, math, os, re, secrets, socket, ssl, sys, time, unicodedata, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
DEFAULT_TIMEOUT, MAX_BYTES, MAX_REDIRECTS = 15.0, 2 * 1024 * 1024, 5
USER_AGENT = "chaos-engine-intel-watch/1.0 (+https://github.com/AutomatestHQ/chaos-engine)"
_LABEL_RE = re.compile(r"\A[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_ID_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\Z")
_VALID_FORMATS = frozenset({"atom", "html", "json"})
_VALID_CADENCES = frozenset({"always", "weekly", "monthly"})
_CADENCE_SECONDS = {"always": 0, "weekly": 6 * 86400, "monthly": 28 * 86400}
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_WS_RE, _CTRL_RE = re.compile(r"\s+"), re.compile(r"[\x00-\x1f\x7f]")
_ISO_TS_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?\b")
_TIME_RE, _HEX_RE = re.compile(r"\b\d{2}:\d{2}:\d{2}\b"), re.compile(r"\b[0-9a-fA-F]{16,64}\b")
_DAMPEN_DATE_RE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b", re.IGNORECASE)
_DAMPEN_REL_RE = re.compile(r"\b\d+\s+(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s+ago\b", re.IGNORECASE)
_DAMPEN_COUNT_RE = re.compile(r"\b(?:page\s+\d+\s+of\s+\d+|\d+\s+(?:documents?|drafts?|results?|items?))\b", re.IGNORECASE)
_OS_SYMLINK_ROOTS = frozenset({"/tmp", "/var", "/etc"})
_V4_DENY = tuple(ipaddress.IPv4Network(n) for n in ("100.64.0.0/10", "192.0.0.0/24", "192.0.2.0/24", "192.88.99.0/24", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24"))
_V6_DENY = tuple(ipaddress.IPv6Network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "100::/64", "2001::/32", "2001:20::/28", "2002::/16", "::ffff:0:0/96", "::ffff:0:0:0/96"))
_TRANS = str.maketrans({"`": "", "<": "", ">": "", "|": "-", "[": "(", "]": ")"})
class IntelWatchError(Exception): pass
class SSRFError(IntelWatchError): pass
class UnsafePathError(IntelWatchError): pass
class FetchError(IntelWatchError): pass
def is_public_ip(raw_ip: str) -> bool:
 try:
  ip = ipaddress.ip_address(raw_ip.split("%", 1)[0])
 except ValueError:
  return False
 if not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
  return False
 if isinstance(ip, ipaddress.IPv6Address):
  return not (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.is_site_local or any(ip in n for n in _V6_DENY))
 return not any(ip in n for n in _V4_DENY)
def validate_safe_https_url(url: str) -> tuple[str, int]:
 if not isinstance(url, str) or not url or not url.isascii() or _CTRL_RE.search(url) or any(c.isspace() for c in url) or unicodedata.normalize("NFKC", url) != url:
  raise SSRFError("invalid or non-NFKC URL")
 p = urllib.parse.urlsplit(url)
 if p.scheme.lower() != "https":
  raise SSRFError(f"non-HTTPS scheme: {p.scheme!r}")
 if p.username is not None or p.password is not None or "@" in p.netloc or "[" in p.netloc or "]" in p.netloc:
  raise SSRFError("userinfo or bracketed host rejected")
 host = (p.hostname or "").lower()
 if not host or len(host) > 253 or not host.isascii() or host.startswith(".") or host.endswith(".") or ".." in host or "." not in host:
  raise SSRFError(f"invalid host: {host!r}")
 if host == "localhost" or host.endswith((".arpa", ".local", ".localhost", ".internal", ".goog")):
  raise SSRFError(f"blocked domain: {host!r}")
 try:
  ipaddress.ip_address(host)
 except ValueError:
  pass
 else:
  raise SSRFError(f"IP literal rejected: {host!r}")
 try:
  socket.inet_aton(host)
 except OSError:
  pass
 else:
  raise SSRFError(f"numeric IPv4 literal rejected: {host!r}")
 labels = host.split(".")
 if labels[-1].isdigit() or not all(_LABEL_RE.match(lbl) for lbl in labels):
  raise SSRFError(f"invalid DNS label: {host!r}")
 try:
  port = 443 if p.port is None else p.port
 except ValueError as exc:
  raise SSRFError(f"invalid port: {exc}") from exc
 if not (1 <= port <= 65535):
  raise SSRFError(f"port out of range: {port}")
 return host, port
def resolve_public_addrs(host: str, port: int) -> list[tuple[int, str]]:
 try:
  infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
 except OSError as exc:
  raise FetchError(f"DNS failed for {host}: {exc}") from exc
 addrs, seen = [], set()
 for fam, _st, _pr, _cn, sa in infos:
  if fam not in (socket.AF_INET, socket.AF_INET6):
   continue
  ip_str = str(sa[0])
  if not is_public_ip(ip_str):
   raise SSRFError(f"non-public IP blocked for {host}: {ip_str}")
  if (fam, ip_str) not in seen:
   seen.add((fam, ip_str))
   addrs.append((fam, ip_str))
 if not addrs:
  raise SSRFError(f"no public addresses for {host}")
 return addrs
class _PinnedHTTPSConnection(http.client.HTTPSConnection):
 def __init__(self, host: str, port: int | None = None, *, pinned: list[tuple[int, str]], sni: str, context: ssl.SSLContext, timeout: float = DEFAULT_TIMEOUT) -> None:
  super().__init__(host, port=port, timeout=timeout, context=context)
  self._pinned, self._sni = pinned, sni
 def connect(self) -> None:
  last: OSError | None = None
  for fam, ip_str in self._pinned:
   sock = socket.socket(fam, socket.SOCK_STREAM)
   sock.settimeout(self.timeout)
   try:
    sock.connect((ip_str, self.port))
    self.sock = self._context.wrap_socket(sock, server_hostname=self._sni)
    return
   except OSError as exc:
    sock.close()
    last = exc
  raise last or OSError(f"connect failed: {self.host}")
def _validate_bound(name: str, value: float, *, low: float, high: float, inclusive_low: bool) -> float:
 if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
  raise IntelWatchError(f"invalid {name}: {value!r}")
 if (value < low if inclusive_low else value <= low) or value > high:
  raise IntelWatchError(f"{name} out of range: {value}")
 return float(value)
def _open_pinned(host: str, port: int, addrs: list[tuple[int, str]], ctx: ssl.SSLContext, timeout: float) -> _PinnedHTTPSConnection:
 return _PinnedHTTPSConnection(host, port=port, pinned=addrs, sni=host, context=ctx, timeout=timeout)
def fetch_url(url: str, *, timeout: float = DEFAULT_TIMEOUT, max_bytes: int = MAX_BYTES) -> tuple[bytes, str, str]:
 timeout = _validate_bound("timeout", timeout, low=0.0, high=300.0, inclusive_low=False)
 cur_url = url
 visited = {cur_url}
 ctx = ssl.create_default_context()
 headers = {"User-Agent": USER_AGENT, "Accept": "application/atom+xml,application/xml,text/html,application/json;q=0.9,*/*;q=0.5", "Accept-Encoding": "identity", "Connection": "close"}
 for hops in range(MAX_REDIRECTS + 1):
  host, port = validate_safe_https_url(cur_url)
  addrs = resolve_public_addrs(host, port)
  parsed = urllib.parse.urlsplit(cur_url)
  target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
  conn = _open_pinned(host, port, addrs, ctx, timeout)
  try:
   conn.request("GET", target, headers=headers)
   resp = conn.getresponse()
   if resp.status in _REDIRECT_CODES:
    loc = resp.getheader("Location")
    resp.close()
    if not loc or not loc.isascii() or _CTRL_RE.search(loc) or any(c.isspace() for c in loc) or unicodedata.normalize("NFKC", loc) != loc:
     raise SSRFError("invalid redirect Location")
    next_url = urllib.parse.urljoin(cur_url, loc)
    validate_safe_https_url(next_url)
    if hops >= MAX_REDIRECTS:
     raise FetchError(f"too many redirects (>{MAX_REDIRECTS})")
    if next_url in visited:
     raise FetchError(f"redirect loop detected: {next_url}")
    visited.add(next_url)
    cur_url = next_url
    continue
   if resp.status != 200:
    resp.close()
    raise FetchError(f"HTTP {resp.status} for {cur_url}")
   resp_len = getattr(resp, "length", None)
   if isinstance(resp_len, int) and not isinstance(resp_len, bool) and resp_len > max_bytes:
    resp.close()
    raise FetchError(f"Content-Length {resp_len} exceeds {max_bytes} byte cap")
   cl_raw = resp.getheader("Content-Length")
   if cl_raw is not None:
    for part in str(cl_raw).split(","):
     try:
      cl_val = int(part.strip())
     except ValueError:
      continue
     if cl_val > max_bytes:
      resp.close()
      raise FetchError(f"Content-Length {cl_val} exceeds {max_bytes} byte cap")
   chunks, total = [], 0
   while chunk := resp.read(65536):
    total += len(chunk)
    if total > max_bytes:
     resp.close()
     raise FetchError(f"response exceeds {max_bytes} byte cap")
    chunks.append(chunk)
   return b"".join(chunks), str(resp.getheader("Content-Type") or ""), cur_url
  except IntelWatchError:
   raise
  except (OSError, http.client.HTTPException) as exc:
   raise FetchError(f"network error for {cur_url}: {exc}") from exc
  finally:
   conn.close()
 raise FetchError(f"too many redirects (>{MAX_REDIRECTS})")
class _HtmlText(HTMLParser):
 _SKIP = frozenset({"script", "style", "noscript", "template", "svg", "iframe"})
 def __init__(self) -> None:
  super().__init__(convert_charrefs=True)
  self._skip, self._in_title, self.title, self.text = 0, False, [], []
 def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
  t = tag.lower()
  if t in self._SKIP:
   self._skip += 1
  elif t == "title" and self._skip == 0:
   self._in_title = True
 def handle_endtag(self, tag: str) -> None:
  t = tag.lower()
  if t in self._SKIP and self._skip > 0:
   self._skip -= 1
  elif t == "title":
   self._in_title = False
 def handle_data(self, data: str) -> None:
  if self._skip == 0:
   (self.title if self._in_title else self.text).append(data)
   if self._in_title:
    self.text.append(data)
def _norm(text: str, *, noise_dampen: bool = False) -> str:
 out = _HEX_RE.sub("<HEX>", _TIME_RE.sub("<TIME>", _ISO_TS_RE.sub("<TS>", _WS_RE.sub(" ", text).strip())))
 if noise_dampen:
  out = _DAMPEN_COUNT_RE.sub("<COUNT>", _DAMPEN_REL_RE.sub("<REL>", _DAMPEN_DATE_RE.sub("<DATE>", out)))
 return out
def _safe_summary(text: str, *, limit: int = 120) -> str:
 return _WS_RE.sub(" ", _CTRL_RE.sub(" ", text).translate(_TRANS)).strip()[:limit]
def fingerprint_payload(payload: bytes, fmt: str, content_type: str = "", *, noise_dampen: bool = False) -> tuple[str, str]:
 kind, ct = fmt.lower().strip(), content_type.lower()
 if kind == "atom" or "atom" in ct or "xml" in ct:
  try:
   root = ET.fromstring(payload)
  except ET.ParseError as exc:
   raise FetchError(f"invalid XML: {exc}") from exc
  entries, latest = [], ""
  for el in root.iter():
   if el.tag.rsplit("}", 1)[-1].lower() in ("entry", "item"):
    eid = title = upd = ""
    for ch in el:
     t, v = ch.tag.rsplit("}", 1)[-1].lower(), _WS_RE.sub(" ", (ch.text or "")).strip()
     if t in ("id", "guid") and not eid: eid = v
     elif t == "title" and not title: title = v
     elif t in ("updated", "pubdate", "published") and not upd: upd = v
    entries.append(f"{eid}|{title}|{upd}")
    latest = latest or title
    if len(entries) >= 25:
     break
  canon = "\n".join(entries) if entries else _norm(payload.decode("utf-8", errors="replace"))
  return hashlib.sha256(canon.encode("utf-8")).hexdigest(), _safe_summary(latest or f"{len(entries)} entries")
 if kind == "json" or "application/json" in ct:
  try:
   canon = json.dumps(json.loads(payload.decode("utf-8")), sort_keys=True, separators=(",", ":"))
  except (UnicodeDecodeError, json.JSONDecodeError) as exc:
   raise FetchError(f"invalid JSON: {exc}") from exc
  return hashlib.sha256(canon.encode("utf-8")).hexdigest(), "json"
 p = _HtmlText()
 p.feed(payload.decode("utf-8", errors="replace"))
 p.close()
 title = _WS_RE.sub(" ", "".join(p.title)).strip()
 return hashlib.sha256(f"title:{title}\nbody:{_norm(' '.join(p.text), noise_dampen=noise_dampen)}".encode("utf-8")).hexdigest(), _safe_summary(title or "html")
def reject_symlinks(path: Path, *, stop: Path | None = None) -> None:
 cur = Path(os.path.abspath(path))
 stop_abs = Path(os.path.abspath(stop)) if stop is not None else None
 while True:
  if cur.is_symlink() and str(cur) not in _OS_SYMLINK_ROOTS:
   raise UnsafePathError(f"symlink rejected: {cur}")
  if (stop_abs is not None and cur == stop_abs) or cur.parent == cur:
   break
  cur = cur.parent
def _check_distinct_paths(state_path: Path, report_path: Path) -> None:
 if os.path.abspath(state_path) == os.path.abspath(report_path) or os.path.realpath(state_path) == os.path.realpath(report_path):
  raise UnsafePathError("state and report paths must be distinct")
def read_private_json(path: Path) -> dict[str, Any]:
 reject_symlinks(path)
 try:
  fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
 except OSError as exc:
  raise UnsafePathError(f"cannot open state safely: {exc}") from exc
 try:
  with os.fdopen(fd, "r", encoding="utf-8") as fh:
   data = json.load(fh)
 except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
  raise IntelWatchError(f"invalid state {path}: {exc}") from exc
 if not isinstance(data, dict):
  raise IntelWatchError("state root must be JSON object")
 return data
def atomic_write_private(path: Path, content: str, *, stop: Path | None = None) -> None:
 target = Path(os.path.abspath(path))
 reject_symlinks(target, stop=stop)
 target.parent.mkdir(parents=True, exist_ok=True)
 reject_symlinks(target, stop=stop)
 tmp = target.parent / f".{target.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
 fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
 try:
  with os.fdopen(fd, "w", encoding="utf-8") as fh:
   if hasattr(os, "fchmod"):
    os.fchmod(fh.fileno(), 0o600)
   fh.write(content)
   fh.flush()
   os.fsync(fh.fileno())
  if target.is_symlink():
   raise UnsafePathError(f"symlink at target: {target}")
  os.replace(tmp, target)
 except BaseException:
  try: os.unlink(tmp)
  except OSError: pass
  raise
def load_registry(path: Path) -> list[dict[str, Any]]:
 reject_symlinks(path)
 try:
  data = json.loads(path.read_text(encoding="utf-8"))
 except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
  raise IntelWatchError(f"invalid registry {path}: {exc}") from exc
 sources = data.get("sources") if isinstance(data, dict) else None
 if not isinstance(sources, list) or not sources:
  raise IntelWatchError(f"empty registry: {path}")
 out, seen_ids = [], set()
 for s in sources:
  if not isinstance(s, dict):
   raise IntelWatchError(f"bad source entry: {s!r}")
  sid = str(s.get("id") or "")
  if not _ID_RE.match(sid) or sid in seen_ids:
   raise IntelWatchError(f"invalid or duplicate source id: {sid!r}")
  fmt = str(s.get("format") or "html").lower()
  if fmt not in _VALID_FORMATS:
   raise IntelWatchError(f"invalid format for {sid}: {fmt!r}")
  url = str(s.get("url") or "")
  validate_safe_https_url(url)
  cadence = str(s.get("cadence") or "always").lower().strip()
  if cadence not in _VALID_CADENCES:
   raise IntelWatchError(f"invalid cadence for {sid}: {cadence!r}")
  raw_nd = s.get("noise_dampen", False)
  if not isinstance(raw_nd, bool):
   raise IntelWatchError(f"invalid noise_dampen for {sid}: {raw_nd!r}")
  seen_ids.add(sid)
  out.append({"id": sid, "name": str(s.get("name") or sid), "url": url, "format": fmt, "category": str(s.get("category") or "spec"), "cadence": cadence, "noise_dampen": raw_nd})
 return out
def _cadence_deferred(src: dict[str, Any], prev_entry: dict[str, Any] | None, now_dt: datetime) -> bool:
 cadence = str(src.get("cadence") or "always").lower()
 min_age = _CADENCE_SECONDS.get(cadence, 0)
 if min_age <= 0 or not isinstance(prev_entry, dict) or not prev_entry.get("fingerprint"):
  return False
 raw_ts = str(prev_entry.get("checked_at") or prev_entry.get("updated_at") or "").strip()
 if not raw_ts:
  return False
 try:
  prev_dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
  if prev_dt.tzinfo is None:
   prev_dt = prev_dt.replace(tzinfo=timezone.utc)
 except ValueError:
  return False
 return (now_dt - prev_dt).total_seconds() < min_age
def _probe(src: dict[str, Any], *, timeout: float) -> dict[str, str]:
 body, ct, final_url = fetch_url(src["url"], timeout=timeout)
 fp, summary = fingerprint_payload(body, src["format"], ct, noise_dampen=bool(src.get("noise_dampen", False)))
 return {"fingerprint": fp, "summary": summary, "final_url": final_url}
def _report(mode: str, now: str, rows: list[dict[str, str]], drifts: list[dict[str, str]], errors: list[dict[str, str]]) -> str:
 s = _safe_summary
 lines = ["# Upstream AI-Agent & GEO Spec Watch Report", "", f"- Mode: `{s(mode)}` | UTC: `{s(now)}` | Checked: `{len(rows)}` | Drift: `{len(drifts)}` | Errors: `{len(errors)}`", ""]
 if drifts:
  lines += ["## Confirmed Drift", "", "| Source | Category | Previous | Current | Summary | URL |", "| --- | --- | --- | --- | --- | --- |"]
  lines += [f"| `{s(d['id'])}` | `{s(d['category'])}` | `{s(d['previous'][:12])}` | `{s(d['current'][:12])}` | {s(d['summary'])} | {s(d['url'], limit=512)} |" for d in drifts] + [""]
 if errors:
  lines += ["## Errors", ""] + [f"- `{s(e['id'])}` ({s(e['url'], limit=512)}): {s(e['error'])}" for e in errors] + [""]
 lines += ["## Sources", "", "| Source | Fingerprint | Summary |", "| --- | --- | --- |"] + [f"| `{s(r['id'])}` | `{s(r['fingerprint'][:12])}` | {s(r['summary'])} |" for r in rows] + [""]
 return "\n".join(lines)
def run_init(registry: Path, state_path: Path, report_path: Path, *, timeout: float = DEFAULT_TIMEOUT) -> int:
 timeout = _validate_bound("timeout", timeout, low=0.0, high=300.0, inclusive_low=False)
 _check_distinct_paths(state_path, report_path)
 sources, now = load_registry(registry), datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
 saved, rows, errors = {}, [], []
 for s in sources:
  try:
   p = _probe(s, timeout=timeout)
   saved[s["id"]] = {"url": s["url"], "format": s["format"], "fingerprint": p["fingerprint"], "summary": p["summary"], "updated_at": now, "checked_at": now}
   rows.append({"id": s["id"], "fingerprint": p["fingerprint"], "summary": p["summary"]})
  except IntelWatchError as exc:
   errors.append({"id": s["id"], "url": s["url"], "error": str(exc)})
 atomic_write_private(state_path, json.dumps({"schema_version": 1, "updated_at": now, "sources": saved}, indent=2, sort_keys=True) + "\n")
 atomic_write_private(report_path, _report("init", now, rows, [], errors))
 if errors:
  for e in errors: print(f"ERROR {e['id']}: {e['error']}", file=sys.stderr)
  return 1
 print(f"init ok: {len(rows)} sources baselined")
 return 0
def run_check(registry: Path, state_path: Path, report_path: Path, *, confirm_delay: float = 3.0, timeout: float = DEFAULT_TIMEOUT, force: bool = False) -> int:
 confirm_delay = _validate_bound("confirm_delay", confirm_delay, low=0.0, high=300.0, inclusive_low=True)
 timeout = _validate_bound("timeout", timeout, low=0.0, high=300.0, inclusive_low=False)
 _check_distinct_paths(state_path, report_path)
 reject_symlinks(state_path)
 if not state_path.exists():
  print(f"ERROR: state file missing: {state_path}", file=sys.stderr)
  return 1
 prev = read_private_json(state_path).get("sources")
 if not isinstance(prev, dict) or not all(isinstance(v, dict) for v in prev.values()):
  print("ERROR: malformed state", file=sys.stderr)
  return 1
 now_dt = datetime.now(timezone.utc)
 sources, now = load_registry(registry), now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
 first, candidates, errors, drifts = {}, [], [], []
 updated = dict(prev)
 clean_cadence_probed = False
 for s in sources:
  prev_entry = prev.get(s["id"])
  if not force and _cadence_deferred(s, prev_entry, now_dt):
   first[s["id"]] = {"fingerprint": str(prev_entry.get("fingerprint") or ""), "summary": f"{prev_entry.get('summary') or s['id']} (cadence:{s['cadence']}-deferred)"}
   continue
  try:
   p = _probe(s, timeout=timeout)
   first[s["id"]] = p
   if p["fingerprint"] != str((prev_entry or {}).get("fingerprint") or ""):
    candidates.append(s)
   elif isinstance(prev_entry, dict):
    updated[s["id"]] = {**prev_entry, "checked_at": now}
    if s.get("cadence", "always") != "always":
     clean_cadence_probed = True
  except IntelWatchError as exc:
   errors.append({"id": s["id"], "url": s["url"], "error": str(exc)})
 if candidates:
  if confirm_delay > 0:
   time.sleep(confirm_delay)
  for s in candidates:
   sid, prev_fp = s["id"], str((prev.get(s["id"]) or {}).get("fingerprint") or "")
   try:
    p2 = _probe(s, timeout=timeout)
   except IntelWatchError as exc:
    errors.append({"id": sid, "url": s["url"], "error": str(exc)})
    continue
   if p2["fingerprint"] != prev_fp and p2["fingerprint"] == first[sid]["fingerprint"]:
    drifts.append({"id": sid, "category": s["category"], "previous": prev_fp or "none", "current": p2["fingerprint"], "summary": p2["summary"], "url": s["url"]})
    updated[sid] = {"url": s["url"], "format": s["format"], "fingerprint": p2["fingerprint"], "summary": p2["summary"], "updated_at": now, "checked_at": now}
    first[sid] = p2
   else:
    first[sid] = {"fingerprint": prev_fp or p2["fingerprint"], "summary": str((prev.get(sid) or {}).get("summary") or p2["summary"])}
    if isinstance(prev.get(sid), dict):
     updated[sid] = {**prev[sid], "checked_at": now}
     if s.get("cadence", "always") != "always":
      clean_cadence_probed = True
 rows = [{"id": s["id"], "fingerprint": first[s["id"]]["fingerprint"], "summary": first[s["id"]]["summary"]} for s in sources if s["id"] in first]
 atomic_write_private(report_path, _report("check", now, rows, drifts, errors))
 if errors:
  for e in errors: print(f"ERROR {e['id']}: {e['error']}", file=sys.stderr)
  return 1
 if drifts:
  atomic_write_private(state_path, json.dumps({"schema_version": 1, "updated_at": now, "sources": updated}, indent=2, sort_keys=True) + "\n")
  print(f"drift confirmed: {len(drifts)} source(s): {', '.join(d['id'] for d in drifts)}")
  return 2
 if clean_cadence_probed:
  atomic_write_private(state_path, json.dumps({"schema_version": 1, "updated_at": now, "sources": updated}, indent=2, sort_keys=True) + "\n")
 print(f"clean: {len(rows)} sources unchanged")
 return 0
def main(argv: list[str] | None = None) -> int:
 ap = argparse.ArgumentParser(description="Upstream AI-agent & GEO spec watcher")
 ap.add_argument("mode", choices=("init", "check"))
 ap.add_argument("--registry", type=Path, default=Path("scripts/intel-sources.json"))
 ap.add_argument("--state", type=Path, default=Path(".cache/intel-state.json"))
 ap.add_argument("--report", type=Path, default=Path(".cache/intel-report.md"))
 ap.add_argument("--confirm-delay", type=float, default=3.0)
 ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
 ap.add_argument("--force", action="store_true", help="Ignore cadence deferral and probe all sources")
 ns = ap.parse_args(argv)
 try:
  return run_init(ns.registry, ns.state, ns.report, timeout=ns.timeout) if ns.mode == "init" else run_check(ns.registry, ns.state, ns.report, confirm_delay=ns.confirm_delay, timeout=ns.timeout, force=ns.force)
 except IntelWatchError as exc:
  print(f"ERROR: {exc}", file=sys.stderr)
  return 1
if __name__ == "__main__":
 raise SystemExit(main())
