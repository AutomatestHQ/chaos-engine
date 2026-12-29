#!/usr/bin/env python3
"""Same-model review floor (ShaftHQ/SHAFT_ENGINE#8055, #8048 R2, #8063).
Does not call a model. A missing second CLI stays on the active host and spawns nothing.
"""
from __future__ import annotations
import os
import re
class _LazyPattern:
    """Compile this pattern on first use so other rule groups stay unbuilt."""
    __slots__ = ("_pattern", "_flags", "_compiled")
    def __init__(self, pattern, flags=0):
        self._pattern = pattern
        self._flags = flags
        self._compiled = None
    def _get(self):
        compiled = self._compiled
        if compiled is None:
            compiled = re.compile(self._pattern, self._flags)
            self._compiled = compiled
        return compiled
    def __getattr__(self, name):
        return getattr(self._get(), name)
import stat
import subprocess
from pathlib import Path
from runtime.review_contract import classify_unbound_example
CHECKLIST = (
    "missing tests",
    "hidden scope",
    "unverified claims",
    "reader-cost",
    "safety",
)
SEMANTIC_REVIEW_GATES = (
 "vertical-slice-entrypoint",
 "anti-stub-rpc",
 "cross-boundary-wire-parity",
 "e2e-issue-closure",
 "cloud-deployment-parity",
 "asr-qa-fail-closed",
)
import ast as _ast, io as _io, shlex as _shlex, tokenize as _tokenize
_EXEMPT_LBL = frozenset({"architecture-spec", "deferred-by-owner"})
_SURF_RE = re.compile(r"\b(?:ui|mobile|desktop|streaming|mirror|daemon|compose|kmp|gui|tray|android|ios|vr)\b", re.I)
_CONT_RE = re.compile(r"(?:^|/)(?:[^/]+_(?:contract|guard|spec|tokens|kit)\.py|docs/.*|tests?/.*|test_[^/]+\.py|[^/]+_test\.py|[^/]+\.md)$", re.I)
_ENT_RE = re.compile(r"(?:^|/)(?:MainActivity[^/]*|[^/]+(?:Activity|Service|Screen|View|Launcher|Tray|Window)\.(?:java|kt|py|tsx|jsx|swift)|[^/]*daemon[^/]*\.py|[^/]*(?:main|app|server|relay)\.(?:py|java|kt|ts|tsx|js|go|rs)|res/layout/[^/]+\.xml|[^/]+\.(?:qml|desktop))$", re.I)
_RPC_RE = re.compile(r"^(?:handle_|rpc_|cmd_|dispatch_|mirror_|on_.*command|capture_frame|send_input|stream_)", re.I)
_IO_TOKS = frozenset({"subprocess", "socket", "ctypes", "open", "write", "read", "send", "sendall", "recv", "capture", "grab", "click", "press", "emit", "inject", "ioctl", "xdotool", "ydotool", "libei", "sendinput", "cgevent", "mss", "cv2", "ffmpeg", "av", "imagegrab", "run", "popen", "call", "check_output", "execute", "actuate", "driver", "client", "relay", "pipe", "pump", "dispatch", "invoke", "system", "spawn", "exec", "screenshot", "encode", "decode"})
_META_OS = frozenset({"getpid", "getppid", "getuid", "getcwd", "cpu_count", "path", "environ", "getenv"})
_STUB_OK_RE = re.compile(r"(?:test_only|follow[-_ ]?up\s*[:#]?\s*#?\d+|tracked\s*[:#]?\s*#?\d+)", re.I)
_HC_RE = re.compile(r"(?:^|/)(?:mobile|android|ios|client|web|app|ui)/|Activity\.(?:java|kt)$", re.I)
_HR_RE = re.compile(r"(?:^|/)(?:relay|server|gateway|proxy)|relay[^/]*\.py$", re.I)
_HH_RE = re.compile(r"(?:^|/)(?:desktop|host|daemon|agent)|daemon[^/]*\.py$", re.I)
_TEST_PATH_RE = re.compile(r"(?:^|/)tests?/|test_[^/]+\.py$|_test\.py$|Tests?\.(?:java|kt|cs)$|\.(?:spec|test)\.[cm]?[jt]sx?$", re.I)
_WT_RE = re.compile(r"(?:wire|protocol|cross[_-]?boundary|parity|mirror).*test|test.*(?:wire|protocol|cross[_-]?boundary|parity|mirror)", re.I)
_E2E_RE = re.compile(r"\b(?:e2e|live[- ]surface|decoded\s+frames?|screenshot|actuated|playwright|pytest|bare[- ]repo|verified\s+live|verification\s+receipt|adb\s+|pixel|frame\s+bytes|real\s+backend)\b", re.I)
_E2E_NEG_RE = re.compile(r"\b(?:no|not|without|never|zero|skip(?:ped|ping)?|missing|untested|todo|lack(?:s|ing)?)(?:\s*[:\-–—]\s*|\s+)(?:(?:live|real|any|yet|ran|passing)\s+)*$", re.I)
_SHA_RE = re.compile(r"(?:\b[0-9a-f]{7,40}\b|#\d+|\bmerged\b|\bclosed\s+by\b|\bresolved\s+by\b)", re.I)
_ORD_CLOSE_RE = re.compile(r"\b(?:duplicate|dup\b|typo|docs?|readme|chore|stale|superseded|wontfix|not\s+a\s+bug|moved\s+to|tracked\s+in|no\s+longer\s+repro)\b", re.I)
_CV_RE = re.compile(r"^v?\d+\.\d{8}\.\d+(?:[-+][\w.-]+)?$")
_HEX_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$", re.I)
_QA_CTX_RE = re.compile(r"\b(?:wer|cer|asr|whisper|qa|bgm|tts|voice|audio|transcri|pronunc|synth)\b", re.I)
_AFB_RE = re.compile(r"#\s*allow-fallback\s*:\s*\S+", re.I)
_LOG_METH = frozenset({"warning", "warn", "error", "critical", "exception", "write"})
_SAPPHIRE_RE = re.compile(r"#005596\b", re.I)
_SHAFT_BANNED_RE = re.compile(r"#(?:c4162a|526378)\b", re.I)
_CONCAT_LAUNCHER_RE = re.compile(r"\b(ChaosControl|ChaosTerminal|ChaosVR|ChaosHub|ChaosEngine|ChaosCut)\b")
_LAUNCHER_CONTEXT_RE = re.compile(r"(?:app_name|launcher_name|displayName|productName|short_name|aria-label|<title|android:label|CFBundleDisplayName|CFBundleName|^Name=|\"name\"\s*:)", re.I | re.M)
_MULTILINE_LAUNCHER_RE = re.compile(r"(?:<title[^>]*>|<string\s+[^>]*name\s*=\s*[\"'](?:app_name|launcher_name)[\"'][^>]*>)(.*?)(?:</title>|</string>)", re.I | re.S)
_UI_SURFACE_RE = re.compile(r"(?:\.(?:svg|css|scss|html|htm|tsx|jsx|xml|desktop|plist|kt|swift|qml|json|md)$|(?:^|/)(?:ui|web|app|mobile|android|ios|res|brand|assets)/)", re.I)
_VR_ICON_RAD_RE = re.compile(r"max_allowed_radius_dp[\"']?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", re.I)
_VR_PATH_RE = re.compile(r"(?:^|[/._-])vr(?:[/._-]|$)", re.I)
_ENV_CLUSTER_S_RE = re.compile(r"^-[i0v]*S(.*)$")
_BRAND_GOVERNANCE_EXEMPT = frozenset({"docs/brand/palette.json", "addons/design-qc/brand/palette.json", "harness/references/ui-delivery.md"})
def _strip_dot_slash(raw: str) -> str:
 norm = str(raw or "").replace("\\", "/")
 while norm.startswith("./"):
  norm = norm[2:]
 return norm
def check_vertical_slice_entrypoint(title: str, labels=(), changed_files=()) -> dict:
 lbls = {str(x).strip().casefold() for x in (labels or ()) if str(x).strip()}
 if lbls & _EXEMPT_LBL: return {"ok": True, "code": "EXEMPT", "reason": "exempt label"}
 if not (_SURF_RE.search(str(title or "")) or any(_SURF_RE.search(l) for l in lbls)): return {"ok": True, "code": "NOT_APPLICABLE", "reason": "non-surface"}
 fs = [_strip_dot_slash(f) for f in (changed_files or ()) if str(f).strip()]
 if fs and any(_ENT_RE.search(f) and not _CONT_RE.search(f) for f in fs) and not all(_CONT_RE.search(f) for f in fs):
  return {"ok": True, "code": "OK", "reason": "runtime entrypoint modified"}
 return {"ok": False, "code": "CE-CONTRACT-THEATER-001", "reason": f"contract-only diff ({len(fs)} files, 0 entrypoints) cannot close {title!r}"}
def _ok_true(n, ok_vars: set[str] | None = None) -> bool:
 if isinstance(n, _ast.Name) and ok_vars and n.id in ok_vars: return True
 if isinstance(n, _ast.Dict): return any(isinstance(k, _ast.Constant) and k.value == "ok" and isinstance(v, _ast.Constant) and v.value is True for k, v in zip(n.keys, n.values))
 if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Name) and n.func.id == "dict":
  return any(kw.arg == "ok" and isinstance(kw.value, _ast.Constant) and kw.value.value is True for kw in n.keywords)
 return False
def _is_io_call(call: _ast.Call) -> bool:
 u = _ast.unparse(call.func)
 parts = [p.casefold() for p in re.split(r"[._]+", u) if p]
 if not parts: return False
 if parts[0] == "os" and len(parts) >= 2 and parts[1] in _META_OS: return False
 return any(p in _IO_TOKS for p in parts)
def _walk_reachable(stmts) -> list[_ast.AST]:
 out: list[_ast.AST] = []
 def _rec(node):
  if isinstance(node, _ast.If) and isinstance(node.test, _ast.Constant):
   for s in (node.body if node.test.value else node.orelse): _rec(s)
   return
  out.append(node)
  for c in _ast.iter_child_nodes(node): _rec(c)
 for s in stmts: _rec(s)
 return out
def check_anti_stub_rpc_ast(source: str, path: str = "") -> dict:
 try: tree = _ast.parse(source or "")
 except SyntaxError as exc: return {"ok": False, "code": "CE-ANTI-STUB-001", "hits": [{"line": exc.lineno or 1, "detail": exc.msg}]}
 lines, hits = (source or "").splitlines(), []
 for n in _ast.walk(tree):
  if not isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef)) or not _RPC_RE.search(n.name): continue
  hdr_end = n.body[0].end_lineno if (n.body and isinstance(n.body[0], _ast.Expr) and isinstance(n.body[0].value, _ast.Constant) and isinstance(n.body[0].value.value, str)) else n.lineno
  hdr = "\n".join(lines[max(0, n.lineno - 2) : hdr_end])
  if _STUB_OK_RE.search(hdr): continue
  reach = _walk_reachable(n.body)
  ok_vars = {t.id for s in reach if isinstance(s, _ast.Assign) and _ok_true(s.value) for t in s.targets if isinstance(t, _ast.Name)}
  ok_vars |= {s.target.id for s in reach if isinstance(s, _ast.AnnAssign) and s.value is not None and _ok_true(s.value) and isinstance(s.target, _ast.Name)}
  has_ok = any(_ok_true(s.value, ok_vars) for s in reach if isinstance(s, _ast.Return) and s.value is not None)
  has_io = any(isinstance(s, _ast.Await) or (isinstance(s, _ast.Call) and _is_io_call(s)) for s in reach)
  if has_ok and not has_io: hits.append({"line": n.lineno, "function": n.name, "path": path, "detail": f"stubbed `{n.name}` returns ok:True without backend call"})
 return {"ok": not hits, "code": "OK" if not hits else "CE-ANTI-STUB-001", "hits": hits}
def check_wire_schema_parity(changed_files=(), *, test_files=(), test_sources=None) -> dict:
 fs = [_strip_dot_slash(f) for f in (changed_files or ()) if str(f).strip() and not _TEST_PATH_RE.search(str(f).replace("\\", "/"))]
 hops = {h for f in fs for h, r in (("client", _HC_RE), ("relay", _HR_RE), ("host", _HH_RE)) if r.search(f)}
 if len(hops) < 2: return {"ok": True, "code": "NOT_APPLICABLE", "hops": sorted(hops)}
 hop_toks = {"client": ("client", "mobile", "android", "stream.start", "stream.input"), "relay": ("relay", "gateway", "server"), "host": ("daemon", "host", "verify", "validator")}
 if test_sources is not None:
  for tf, b in test_sources.items():
   lo = b.casefold()
   if all(any(t in lo for t in hop_toks[h]) for h in hops): return {"ok": True, "code": "OK", "hops": sorted(hops), "test": tf}
 elif any(_WT_RE.search(str(f).replace("\\", "/")) for f in (test_files or ())): return {"ok": True, "code": "OK", "hops": sorted(hops)}
 return {"ok": False, "code": "CE-WIRE-PARITY-001", "hops": sorted(hops), "reason": f"multi-hop ({','.join(sorted(hops))}) missing {'->'.join(sorted(hops))} parity test"}
def _has_positive_e2e_evidence(body: str) -> bool:
 return any(not _E2E_NEG_RE.search(body[:m.start()]) for m in _E2E_RE.finditer(body))
def check_issue_close_evidence(comment: str, *, labels=(), title: str = "", reason: str = "") -> dict:
 if str(reason or "").strip().casefold() == "not planned": return {"ok": True, "code": "EXEMPT", "reason": "not planned"}
 lbls = {str(x).strip().casefold() for x in (labels or ()) if str(x).strip()}
 if lbls & _EXEMPT_LBL: return {"ok": True, "code": "EXEMPT", "reason": "exempt label"}
 body = str(comment or "").strip()
 if _has_positive_e2e_evidence(body): return {"ok": True, "code": "OK", "reason": "e2e evidence"}
 is_surf = bool(_SURF_RE.search(str(title or "")) or any(_SURF_RE.search(l) for l in lbls))
 if not body:
  return {"ok": False, "code": "CE-E2E-CLOSURE-001", "reason": "missing E2E receipt"} if is_surf else {"ok": True, "code": "OK", "reason": "non-surface"}
 if not is_surf and _ORD_CLOSE_RE.search(body): return {"ok": True, "code": "OK", "reason": "non-surface rationale"}
 if is_surf or _SHA_RE.search(body):
  return {"ok": False, "code": "CE-E2E-CLOSURE-001", "reason": "SHA/PR ref without live E2E receipt" if _SHA_RE.search(body) else "missing E2E/live-surface receipt"}
 return {"ok": True, "code": "OK", "reason": "ordinary non-surface close"}
def _split_shell_segs(raw: str) -> list[str]:
 segs, buf, q, i, n = [], [], "", 0, len(raw)
 while i < n:
  ch = raw[i]
  if q:
   if q == '"' and ch == "\\" and i + 1 < n: buf.extend((ch, raw[i + 1])); i += 2; continue
   if ch == q: q = ""
   buf.append(ch); i += 1; continue
  if ch in ("'", '"'): q = ch; buf.append(ch); i += 1; continue
  if raw[i : i + 2] in ("&&", "||"):
   if (s := "".join(buf).strip()): segs.append(s)
   buf = []; i += 2; continue
  if ch in ";|\n":
   if (s := "".join(buf).strip()): segs.append(s)
   buf = []; i += 1; continue
  buf.append(ch); i += 1
 if (s := "".join(buf).strip()): segs.append(s)
 return segs
def _strip_cmd_wrappers(toks: list[str]) -> list[str]:
 i = 0
 while i < len(toks):
  t = toks[i]
  if "=" in t and not t.startswith("-") and re.match(r"^[A-Za-z_]\w*=", t): i += 1; continue
  b = t.replace("\\", "/").rsplit("/", 1)[-1].casefold().removesuffix(".exe")
  if b in {"command", "nohup", "sudo", "nice"}:
   i += 1
   while i < len(toks) and toks[i].startswith("-"):
    i += 2 if toks[i] in {"-n", "-u", "-g"} and i + 1 < len(toks) else 1
   continue
  if b == "env":
   i += 1
   while i < len(toks) and (toks[i].startswith("-") or ("=" in toks[i] and re.match(r"^[A-Za-z_]\w*=", toks[i]))):
    tk = toks[i]
    if tk in {"-S", "--split-string"} and i + 1 < len(toks):
     raw_s = toks[i + 1]
     try: split_toks = _shlex.split(raw_s)
     except ValueError: split_toks = raw_s.split()
     toks = toks[:i] + split_toks + toks[i + 2 :]
     continue
    if tk.startswith("--split-string="):
     raw_s = tk.split("=", 1)[1]
     try: split_toks = _shlex.split(raw_s)
     except ValueError: split_toks = raw_s.split()
     toks = toks[:i] + split_toks + toks[i + 1 :]
     continue
    if tk in {"-u", "-C"} and i + 1 < len(toks):
     i += 2
     continue
    if tk.startswith(("-u", "-C")) and len(tk) > 2:
     i += 1
     continue
    m_cs = _ENV_CLUSTER_S_RE.match(tk) if (tk.startswith("-") and not tk.startswith("--")) else None
    if m_cs is not None:
     tail = m_cs.group(1)
     if tail:
      raw_s, nxt = tail, i + 1
     elif i + 1 < len(toks):
      raw_s, nxt = toks[i + 1], i + 2
     else:
      i += 1
      continue
     try: split_toks = _shlex.split(raw_s)
     except ValueError: split_toks = raw_s.split()
     toks = toks[:i] + split_toks + toks[nxt:]
     continue
    i += 1
   continue
  if b in {"timeout", "gtimeout"}:
   i += 1
   while i < len(toks) and toks[i].startswith("-"):
    i += 2 if toks[i] in {"-s", "-k"} and i + 1 < len(toks) else 1
   if i < len(toks): i += 1  # skip duration
   continue
  break
 return toks[i:]
def _iter_gh_close_rests(raw: str, depth: int = 0) -> list[list[str]]:
 if depth > 3: return []
 found: list[list[str]] = []
 for seg in _split_shell_segs(raw):
  try: toks = _shlex.split(seg)
  except ValueError: toks = seg.split()
  toks = _strip_cmd_wrappers(toks)
  if not toks: continue
  base0 = toks[0].replace("\\", "/").rsplit("/", 1)[-1].casefold().removesuffix(".exe")
  if base0 in {"sh", "bash", "zsh", "dash"}:
   for j, tk in enumerate(toks[1:], 1):
    if (tk == "-c" or (tk.startswith("-") and not tk.startswith("--") and "c" in tk[1:])) and j + 1 < len(toks):
     found.extend(_iter_gh_close_rests(toks[j + 1], depth + 1)); break
   continue
  if base0 == "gh":
   j = 1
   while j < len(toks) and toks[j].startswith("-"):
    j += 2 if toks[j] in {"-R", "--repo"} and j + 1 < len(toks) else 1
   if j + 1 < len(toks) and toks[j] == "issue" and toks[j + 1] == "close": found.append(toks[j + 2 :])
 return found
def check_gh_issue_close_command(raw_cmds, ev=None, d=None) -> str:
 ev_d = ev if isinstance(ev, dict) else {}
 labels, title = list(ev_d.get("issue_labels") or ()), str(ev_d.get("issue_title") or "")
 for raw in raw_cmds or ():
  if not isinstance(raw, str): continue
  low_raw = raw.casefold()
  if "gh" not in low_raw or "issue" not in low_raw or "close" not in low_raw: continue
  for rest in _iter_gh_close_rests(raw):
   comment, reason, i = "", "", 0
   while i < len(rest):
    t = rest[i]
    if t in {"-c", "--comment"} and i + 1 < len(rest): comment = rest[i + 1]; i += 2
    elif t.startswith("--comment="): comment = t.split("=", 1)[1]; i += 1
    elif t.startswith("-c="): comment = t[3:]; i += 1
    elif t.startswith("-c") and len(t) > 2: comment = t[2:]; i += 1
    elif t in {"-r", "--reason"} and i + 1 < len(rest): reason = rest[i + 1]; i += 2
    elif t.startswith("--reason="): reason = t.split("=", 1)[1]; i += 1
    elif t.startswith("-r="): reason = t[3:]; i += 1
    elif t.startswith("-r") and len(t) > 2: reason = t[2:]; i += 1
    else: i += 1
   if comment or title or labels:
    res = check_issue_close_evidence(comment, labels=labels, title=title, reason=reason)
    if not res["ok"]: return f"{res['code']}: {res['reason']}"
 return ""
def check_cloud_deployment_parity(expected_calver: str, expected_sha: str, health_payload, *, required_keys=()) -> dict:
 if not _CV_RE.fullmatch(str(expected_calver or "").strip()): return {"ok": False, "code": "CE-CLOUD-PARITY-001", "reason": "expected_calver not CalVer"}
 doc = health_payload if isinstance(health_payload, dict) else {}
 lv = str(doc.get("calver") or doc.get("relay_version") or doc.get("version") or "").strip()
 ls = str(doc.get("git_sha") or doc.get("commit_sha") or doc.get("commit") or doc.get("sha") or "").strip()
 if not _CV_RE.fullmatch(lv) or lv != expected_calver.strip(): return {"ok": False, "code": "CE-CLOUD-PARITY-001", "reason": f"version {lv!r} != {expected_calver!r}"}
 es = str(expected_sha or "").strip().casefold()
 if es:
  lsc = ls.casefold()
  min_len = min(len(lsc), len(es))
  if not _HEX_SHA_RE.fullmatch(lsc) or min_len < 7 or lsc[:min_len] != es[:min_len]: return {"ok": False, "code": "CE-CLOUD-PARITY-001", "reason": f"sha {ls!r} != {expected_sha!r}"}
 miss = [k for k in (required_keys or ()) if doc.get(k) is None]
 return {"ok": False, "code": "CE-CLOUD-PARITY-001", "reason": f"null keys: {','.join(miss)}"} if miss else {"ok": True, "code": "OK", "version": lv, "sha": ls}
def _sent_qa(k: str, v, qa_ctx: bool) -> bool:
 kl = str(k or "").casefold()
 if not isinstance(v, _ast.Constant): return False
 is_num = isinstance(v.value, (int, float)) and not isinstance(v.value, bool)
 if kl in {"wer", "cer", "asr_score", "wer_score", "pronunciation_score"} or (qa_ctx and kl == "score"):
  return is_num and 0.0 <= float(v.value) <= 1.0
 if kl in {"qa_pass", "qa_ok", "bgm_ok", "asr_ok"} or (qa_ctx and kl == "passed"):
  return v.value is True
 return False
def _stmt_exits(stmt: _ast.AST) -> bool:
 if isinstance(stmt, _ast.Raise): return True
 if isinstance(stmt, _ast.Expr) and isinstance(stmt.value, _ast.Call):
  fn = _ast.unparse(stmt.value.func)
  if fn in {"sys.exit", "exit", "os._exit"}:
   return not stmt.value.args or not (isinstance(stmt.value.args[0], _ast.Constant) and stmt.value.args[0].value == 0)
 return False
def _has_real_log_call(handler: _ast.ExceptHandler) -> bool:
 for n in _walk_reachable(handler.body):
  if isinstance(n, _ast.Call):
   u = _ast.unparse(n.func).casefold()
   if u.rsplit(".", 1)[-1] in _LOG_METH and any(x in u for x in ("log", "warn", "stderr")): return True
 return False
def _is_negated_allow_fallback(test: _ast.AST) -> bool:
 def _is_af_ref(expr: _ast.AST) -> bool:
  return (isinstance(expr, _ast.Name) and expr.id == "allow_fallback") or (isinstance(expr, _ast.Attribute) and expr.attr == "allow_fallback")
 if isinstance(test, _ast.UnaryOp) and isinstance(test.op, _ast.Not) and _is_af_ref(test.operand): return True
 if isinstance(test, _ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
  if isinstance(test.ops[0], (_ast.Is, _ast.Eq)) and _is_af_ref(test.left) and isinstance(test.comparators[0], _ast.Constant) and test.comparators[0].value is False: return True
 return False
def _comment_lines_with_allow_fb(source: str) -> set[int]:
 out: set[int] = set()
 try:
  for tok in _tokenize.generate_tokens(_io.StringIO(source or "").readline):
   if tok.type == _tokenize.COMMENT and _AFB_RE.search(tok.string): out.add(tok.start[0])
 except (_tokenize.TokenError, IndentationError): pass
 return out
def _guarded_allow_fallback(handler: _ast.ExceptHandler, af_comment_lines: set[int]) -> bool:
 lo, hi = handler.lineno, getattr(handler, "end_lineno", handler.lineno)
 if not (any(lo <= ln <= hi for ln in af_comment_lines) and _has_real_log_call(handler)): return False
 return any(isinstance(st, _ast.If) and _is_negated_allow_fallback(st.test) and any(_stmt_exits(b) for b in st.body) for st in handler.body)
def check_asr_qa_placeholder_fallback(source: str, path: str = "") -> dict:
 try: tree = _ast.parse(source or "")
 except SyntaxError as exc: return {"ok": False, "code": "CE-SILENT-QA-FALLBACK-001", "hits": [{"line": exc.lineno or 1, "detail": exc.msg}]}
 hits, qa_ctx, af_lines = [], bool(_QA_CTX_RE.search(path or "") or _QA_CTX_RE.search(source or "")), _comment_lines_with_allow_fb(source or "")
 for h in _ast.walk(tree):
  if not isinstance(h, _ast.ExceptHandler): continue
  if any(_stmt_exits(st) for st in h.body): continue
  if _guarded_allow_fallback(h, af_lines): continue
  rs = set()
  for s in _walk_reachable(h.body):
   if isinstance(s, _ast.Assign):
    for t in s.targets:
     if isinstance(t, _ast.Name) and _sent_qa(t.id, s.value, qa_ctx): rs.add(f"sentinel `{t.id}`")
     elif isinstance(t, _ast.Subscript) and isinstance(t.slice, _ast.Constant) and _sent_qa(str(t.slice.value), s.value, qa_ctx): rs.add(f"sentinel `[{t.slice.value!r}]`")
   elif isinstance(s, _ast.Dict):
    for k, v in zip(s.keys, s.values):
     if isinstance(k, _ast.Constant) and _sent_qa(str(k.value), v, qa_ctx): rs.add(f"sentinel `{k.value}`")
   elif isinstance(s, _ast.Call):
    if isinstance(s.func, _ast.Name) and s.func.id == "dict":
     for kw in s.keywords:
      if kw.arg and _sent_qa(kw.arg, kw.value, qa_ctx): rs.add(f"sentinel dict({kw.arg})")
    if len(s.args) == 1 and _ast.unparse(s.func).endswith("median") and isinstance(s.args[0], (_ast.List, _ast.Tuple)) and len(s.args[0].elts) == 1:
     rs.add("single-element median")
  if rs: hits.append({"line": h.lineno, "path": path, "detail": "; ".join(sorted(rs))})
 return {"ok": not hits, "code": "OK" if not hits else "CE-SILENT-QA-FALLBACK-001", "hits": hits}
def _has_symlink_component(root: Path, rel: str) -> bool:
 rp = Path(rel)
 if not rel or rp.is_absolute() or ".." in rp.parts or "\x00" in rel:
  return False
 cur = root / rp
 while cur != root and cur != cur.parent:
  if cur.is_symlink():
   return True
  cur = cur.parent
 return False
def _safe_contained_file(root: Path, rel: str) -> Path | None:
 """Return Path inside root only when relative, traversal-free, and symlink-free on leaf & ancestors."""
 rp = Path(rel)
 if not rel or rp.is_absolute() or ".." in rp.parts or "\x00" in rel:
  return None
 cand = root / rp
 cur = cand
 while cur != root and cur != cur.parent:
  if cur.is_symlink():
   return None
  cur = cur.parent
 try:
  if not cand.resolve(strict=False).is_relative_to(root):
   return None
  return cand if cand.is_file() else None
 except OSError:
  return None
def check_ui_brand_governance(
 project_root: Path | None = None,
 *,
 changed_files=(),
 sources=None,
 require_brand_audit: bool = False,
 run_audit_script: bool = True,
) -> dict:
 """Caliber v2.1 UI/brand governance gate (#1431): color partition, Space-Separated Title Case, VR icon parity, audit scripts."""
 from collections.abc import Mapping as _Mapping
 findings: list[str] = []
 root = Path(project_root).resolve() if project_root else None
 file_map: dict[str, str] = {}
 if isinstance(sources, _Mapping):
  for k, v in sources.items():
   file_map[_strip_dot_slash(str(k))] = str(v or "")
 for raw_f in changed_files or ():
  rel = _strip_dot_slash(str(raw_f))
  if not rel or rel in file_map:
   continue
  if root is not None:
   if Path(rel).is_absolute() or ".." in Path(rel).parts:
    findings.append(f"CE-CALIBER-V21-PATH-001: unsafe changed_files path rejected: {rel}")
    continue
   if _has_symlink_component(root, rel):
    findings.append(f"CE-CALIBER-V21-PATH-001: symlink changed_files path rejected: {rel}")
    continue
   cand = _safe_contained_file(root, rel)
   if cand is not None and _UI_SURFACE_RE.search(rel):
    try:
     if cand.stat().st_size <= 512_000:
      file_map[rel] = cand.read_text(encoding="utf-8", errors="replace")
    except OSError:
     pass
 if root is not None and not file_map and not changed_files:
  _skip_dirs = frozenset({".git", "node_modules", ".venv", "__pycache__"})
  for cand in sorted(root.rglob("*")):
   if not cand.is_file() or cand.is_symlink() or any(p in _skip_dirs for p in cand.relative_to(root).parts):
    continue
   rel = cand.relative_to(root).as_posix()
   if _safe_contained_file(root, rel) is not None and _UI_SURFACE_RE.search(rel):
    try:
     if cand.stat().st_size <= 512_000:
      file_map[rel] = cand.read_text(encoding="utf-8", errors="replace")
    except OSError:
     continue
 for rel, body in sorted(file_map.items()):
  low_rel = rel.casefold()
  low_body = body.casefold()
  if low_rel in _BRAND_GOVERNANCE_EXEMPT:
   continue
  is_shaft = low_rel.startswith("docs/brand/shaft/") or "/shaft/" in f"/{low_rel}" or ("shaft" in low_rel and "chaos" not in low_rel)
  is_chaos = (not is_shaft) and ("chaos" in low_rel or "chaos" in low_body)
  if is_shaft and _SHAFT_BANNED_RE.search(body):
   findings.append(f"CE-CALIBER-V21-COLOR-001: {rel} uses Chaos*-only token (#C4162A/#526378) in SHAFT surface")
  elif is_chaos and _SAPPHIRE_RE.search(body):
   findings.append(f"CE-CALIBER-V21-COLOR-001: {rel} uses banned SHAFT-only #005596 Krypton Sapphire in Chaos* surface")
  seen_name_hits: set[tuple[int, str]] = set()
  is_launcher_file = low_rel.endswith(("strings.xml", "androidmanifest.xml", ".desktop", "info.plist", "manifest.json"))
  for lineno, line in enumerate(body.splitlines(), 1):
   if is_launcher_file or _LAUNCHER_CONTEXT_RE.search(line):
    for m_ln in _CONCAT_LAUNCHER_RE.finditer(line):
     tok = m_ln.group(1)
     if (lineno, tok) not in seen_name_hits:
      seen_name_hits.add((lineno, tok))
      findings.append(f"CE-CALIBER-V21-NAME-001: {rel}:{lineno} uses non-spaced launcher/display name `{tok}`; use Space-Separated Title Case")
  for mm in _MULTILINE_LAUNCHER_RE.finditer(body):
   inner = mm.group(1)
   for m_tok in _CONCAT_LAUNCHER_RE.finditer(inner):
    ln_no = body.count("\n", 0, mm.start(1) + m_tok.start()) + 1
    if (ln_no, m_tok.group(1)) not in seen_name_hits:
     seen_name_hits.add((ln_no, m_tok.group(1)))
     findings.append(f"CE-CALIBER-V21-NAME-001: {rel}:{ln_no} uses non-spaced launcher/display name `{m_tok.group(1)}`; use Space-Separated Title Case")
  if _VR_PATH_RE.search(low_rel) or "chaos vr" in low_body:
   for m_rad in _VR_ICON_RAD_RE.finditer(body):
    if float(m_rad.group(1)) > 31.0:
     findings.append(f"CE-CALIBER-V21-ICON-001: {rel} Chaos VR adaptive icon max_allowed_radius_dp={m_rad.group(1)} > 31.0")
 audit_ran = False
 if run_audit_script and root is not None:
  import sys as _sys
  for script_rel in ("scripts/ci/audit_brand_surfaces.py", "scripts/ci/check_caliber_brand.py"):
   sp = _safe_contained_file(root, script_rel)
   if sp is not None:
    audit_ran = True
    try:
     proc = subprocess.run([_sys.executable, str(sp), "--root", str(root)], cwd=root, capture_output=True, text=True, timeout=60, check=False)
     if proc.returncode != 0:
      raw_out = (proc.stderr or proc.stdout or "").strip()
      lines = raw_out.splitlines()
      detail = lines[0][:160] if lines else f"exit {proc.returncode}"
      findings.append(f"CE-CALIBER-V21-AUDIT-001: {script_rel} failed: {detail}")
    except (OSError, subprocess.SubprocessError) as exc:
     findings.append(f"CE-CALIBER-V21-AUDIT-001: {script_rel} error: {exc}")
 if require_brand_audit and not audit_ran:
  findings.append("CE-CALIBER-V21-AUDIT-001: required repo brand audit script (audit_brand_surfaces.py / check_caliber_brand.py) not found")
 return {
  "ok": not findings,
  "code": "OK" if not findings else "CE-CALIBER-V21-001",
  "findings": findings,
  "audit_ran": audit_ran,
  "checked_files": sorted(file_map),
 }
def check_file_fail_closed(path: Path, *, mode: str = "all") -> dict:
 src = Path(path).read_text(encoding="utf-8", errors="replace")
 c = {}
 if mode in ("all", "anti-stub"): c["anti_stub"] = check_anti_stub_rpc_ast(src, str(path))
 if mode in ("all", "asr-qa"): c["asr_qa"] = check_asr_qa_placeholder_fallback(src, str(path))
 return {"ok": all(r.get("ok", True) for r in c.values()), "path": str(path), "checks": c}
def evaluate_semantic_review_gates(*, title: str = "", labels=(), changed_files=(), sources=None, test_files=(), test_sources=None, close_comment: str = "", cloud_check=None) -> dict:
 res = {}
 if title or labels or changed_files: res["vertical_slice"] = check_vertical_slice_entrypoint(title, labels, changed_files)
 if sources:
  sh, qh = [], []
  for fp, src in sources.items():
   if str(fp).endswith(".py"):
    r1, r2 = check_anti_stub_rpc_ast(src, fp), check_asr_qa_placeholder_fallback(src, fp)
    if not r1["ok"]: sh.extend(r1["hits"])
    if not r2["ok"]: qh.extend(r2["hits"])
  res["anti_stub"] = {"ok": not sh, "code": "OK" if not sh else "CE-ANTI-STUB-001", "hits": sh}
  res["asr_qa"] = {"ok": not qh, "code": "OK" if not qh else "CE-SILENT-QA-FALLBACK-001", "hits": qh}
 if changed_files: res["wire_parity"] = check_wire_schema_parity(changed_files, test_files=test_files, test_sources=test_sources)
 if close_comment: res["issue_closure"] = check_issue_close_evidence(close_comment, labels=labels, title=title)
 if isinstance(cloud_check, dict): res["cloud_parity"] = check_cloud_deployment_parity(str(cloud_check.get("expected_calver") or ""), str(cloud_check.get("expected_sha") or ""), cloud_check.get("health_payload") or {}, required_keys=cloud_check.get("required_keys") or ())
 return {"ok": all(r.get("ok", True) for r in res.values()), "gates": res}
_PLAN = _LazyPattern(r"(?m)^##\s+Plan\b")
_REASONING = _LazyPattern(r"(?i)author reasoning|chain of thought|inner monologue|tool transcript")
_DIFF = _LazyPattern(r"(?m)^(diff --git|## Diff\b)")
_BLOCK = ("wrong", "unsafe", "untruthful")
MONEY_PATH_TOKENS = (
    "payment", "payments", "billing", "invoice", "invoices", "checkout",
    "wallet", "refund", "refunds", "payout", "payouts",
)
MONEY_KEYWORDS = ("stripe", "paypal", "braintree", "charge_amount", "purchase_order")
AUTH_PATH_TOKENS = (
    "auth", "oauth", "login", "logins", "signin", "sign-in", "session",
    "sessions", "jwt", "sso", "saml", "password", "passwords",
)
AUTH_KEYWORDS = ("oauth", "openid", "jsonwebtoken")
SECRETS_PATH_TOKENS = (
    "secret", "secrets", "secret-guard", "secret_guard", "vault",
    "credentials", "api-key", "api_key", "apikey",
)
SECRETS_KEYWORDS = ("api_key", "client_secret", "private_key")
SECRETS_SUFFIXES = (".env.local", ".env", ".pem", ".p12", ".key")
_RISK_TABLE = (
    ("money", MONEY_PATH_TOKENS, MONEY_KEYWORDS),
    ("auth", AUTH_PATH_TOKENS, AUTH_KEYWORDS),
    ("secrets", SECRETS_PATH_TOKENS, SECRETS_KEYWORDS),
)
def _path_names(path: str) -> set[str]:
    normalized = str(path or "").replace("\\", "/").strip()
    parts = [part for part in normalized.split("/") if part not in {"", "."}]
    names = {part.casefold() for part in parts}
    if parts:
        filename = parts[-1]
        stem = filename.rsplit(".", 1)[0] if "." in filename else filename
        if stem:
            names.add(stem.casefold())
    return names
def _whole_word(text: str, token: str) -> bool:
    return re.search(
        rf"(?i)(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])",
        text or "",
    ) is not None
def _secrets_suffix(path: str) -> bool:
    normalized = str(path or "").replace("\\", "/")
    filename = normalized.rsplit("/", 1)[-1].casefold()
    return any(filename.endswith(suffix) for suffix in SECRETS_SUFFIXES)
def _secret_guard_path(path: str) -> bool:
    normalized = str(path or "").replace("\\", "/").casefold()
    return "runtime/secret_guard.py" in normalized
def risk_categories(paths: object = None, diff: str = "") -> frozenset[str]:
    """Money, auth, or secrets. Empty when no token hits."""
    if paths is None:
        items: list[str] = []
    elif isinstance(paths, str):
        items = [paths]
    else:
        items = [str(item) for item in paths]
    found: set[str] = set()
    names: set[str] = set()
    for path in items:
        names.update(_path_names(path))
        if _secrets_suffix(path) or _secret_guard_path(path):
            found.add("secrets")
    body = diff or ""
    for category, path_tokens, keywords in _RISK_TABLE:
        if names.intersection(token.casefold() for token in path_tokens):
            found.add(category)
        if any(_whole_word(body, token) for token in keywords):
            found.add(category)
    return frozenset(found)
PROMPT_PARTS = (
    "role",
    "context",
    "instruction",
    "input_data",
    "constraints",
    "output_format",
)
def lint_structured_prompt(packet: dict) -> dict:
    """CT-GenAI structured prompt: six parts plus model, version, and sampling."""
    body = packet if isinstance(packet, dict) else {}
    missing = [name for name in PROMPT_PARTS if not str(body.get(name) or "").strip()]
    sampling = body.get("sampling")
    if sampling in (None, ""):
        sampling = "unrecorded"
    metadata = {
        "model": str(body.get("model") or "").strip() or "unrecorded",
        "version": str(body.get("version") or body.get("model_version") or "").strip() or "unrecorded",
        "sampling": sampling,
    }
    reasons = [f"missing-{name}" for name in missing]
    for key, value in metadata.items():
        if value == "unrecorded":
            reasons.append(f"missing-{key}")
    return {"ok": not reasons, "missing": missing, "metadata": metadata, "reasons": reasons}
def lint_packet(text: str) -> list[str]:
    """Fail a packet that carries a plan section or author reasoning."""
    reasons = []
    body = text or ""
    if _PLAN.search(body):
        reasons.append("packet contains ## Plan")
    if _REASONING.search(body):
        reasons.append("packet contains author reasoning")
    return reasons
def required_reviews(
    *,
    public_contract: bool = False,
    irreversible: bool = False,
    outbound: bool = False,
    paths: object = None,
    diff: str = "",
) -> int:
    """One review for every change. Two for a public contract, irreversible work, outbound, or money, auth, and secrets."""
    sensitive = bool(risk_categories(paths, diff))
    if public_contract or irreversible or outbound or sensitive:
        return 2
    return 1
def review_sequence(rounds: int) -> tuple[str, ...]:
    """Adversarial review 1 starts with the self-accept push, beside CI.
    The two reviewers do not start in one step. A fix cycle sits between them.
    This tuple names develop, test, self-accept, then each review, then
    develop, test, accept, then finalize. CI is not a step here.
    There is no zero-review path.
    """
    count = int(rounds)
    if count < 1:
        raise ValueError("there is no zero-review path")
    steps = ["develop", "test", "self-accept"]
    for index in range(1, count + 1):
        steps.append(f"adversarial-review-{index}")
        steps.extend(("develop", "test", "accept"))
    steps.append("finalize")
    return tuple(steps)
def is_pass(review: dict) -> bool:
    """LGTM without the checklist and a SHA is not a PASS.
    When old_refused, new_allows, and brief_names_example are bools,
    classify_unbound_example runs. A regression fail is appended once to
    unbound_findings and is_pass returns False.
    """
    regression = False
    if isinstance(review, dict):
        keys = ("old_refused", "new_allows", "brief_names_example")
        if all(isinstance(review.get(key), bool) for key in keys):
            classified = classify_unbound_example(
                old_refused=review["old_refused"],
                new_allows=review["new_allows"],
                brief_names_example=review["brief_names_example"],
            )
            if classified.get("heading") == "regression" and classified.get("verdict") == "fail":
                regression = True
                findings = review.get("unbound_findings")
                if not isinstance(findings, list):
                    findings = []
                    review["unbound_findings"] = findings
                if classified not in findings:
                    findings.append(classified)
    if not isinstance(review, dict) or str(review.get("verdict", "")).upper() != "PASS":
        return False
    if len(str(review.get("sha") or "")) < 7:
        return False
    cited = review.get("checklist")
    if not isinstance(cited, list):
        return False
    folded = {str(item).casefold() for item in cited}
    if not all(item in folded for item in CHECKLIST):
        return False
    return not regression
def bounded_round(
    packet: str,
    *,
    elapsed_s: float,
    limit_s: float,
    rounds_used: int = 0,
) -> dict:
    """Diff-scoped and time-bounded. A timeout counts as the round and does not retry."""
    result = {
        "rounds_used": rounds_used + 1,
        "counted": True,
        "retry": False,
        "spawned": False,
    }
    if elapsed_s >= limit_s:
        result.update({
            "fallback": "self-review",
            "verdict": "timeout",
            "problems": [],
            "diff_scoped": False,
        })
        return result
    found = lint_packet(packet)
    result.update({
        "fallback": None,
        "verdict": "lint-fail" if found else "ready",
        "problems": found,
        "diff_scoped": bool(_DIFF.search(packet or "")) and not found,
    })
    return result
def resolve_reviewer(
    name: str | None, *, binary_present: bool, host: str | None = None
) -> dict:
    """Default is the active host. A missing local CLI does not spawn a cloud agent."""
    active = (host or os.environ.get("CHAOS_ENGINE_HOST") or "active-host").strip() or "active-host"
    if name and name != active and not binary_present:
        return {"reviewer": active, "log": "second lens unavailable", "spawned": False}
    reviewer = name if (name and binary_present) else active
    return {"reviewer": reviewer, "log": None, "spawned": False}
def budget(
    files: int,
    lines: int,
    *,
    public_contract: bool = False,
    irreversible: bool = False,
    outbound: bool = False,
    blast: str = "low",
    paths: object = None,
    diff: str = "",
) -> dict:
    """MIN/MAX review rounds. MAX never exceeds two adversarial reviews."""
    minimum = required_reviews(
        public_contract=public_contract,
        irreversible=irreversible,
        outbound=outbound,
        paths=paths,
        diff=diff,
    )
    small = files <= 1 or lines <= 90
    if small and blast != "high":
        maximum = minimum
    else:
        maximum = min(minimum + 1, 2)
    maximum = min(max(maximum, minimum), 2)
    return {
        "min": minimum,
        "max": maximum,
        "inputs": {
            "files": files,
            "lines": lines,
            "publicContract": bool(public_contract),
            "irreversible": bool(irreversible),
            "outbound": bool(outbound),
            "blast": blast,
        },
    }
def normalize_review_record(review: object) -> dict:
    """Carry reviewer_model, same_model_as_writer, and verified. Do not read host logs."""
    body = dict(review) if isinstance(review, dict) else {}
    model = str(body.get("reviewer_model") or "").strip() or "unrecorded"
    same = body.get("same_model_as_writer", "unknown")
    if isinstance(same, str):
        folded = same.strip().casefold()
        if folded == "true":
            same = True
        elif folded == "false":
            same = False
        else:
            same = "unknown"
    elif same is not True and same is not False:
        same = "unknown"
    verified = str(body.get("verified") or "").strip() or "none"
    if verified not in {"app-log", "self-reported", "none"}:
        verified = "none"
    body["reviewer_model"] = model
    body["same_model_as_writer"] = same
    body["verified"] = verified
    return body
def review_model_problems(text: str, review: object) -> list[str]:
    """Fail an unrecorded model, a same-model report without its label, or 'independent' unless the models differ."""
    record = normalize_review_record(review)
    reasons: list[str] = []
    if record["reviewer_model"] == "unrecorded":
        reasons.append("reviewer_model unrecorded")
    if record["same_model_as_writer"] is not False:
        lines = {line.strip().casefold() for line in (text or "").splitlines()}
        if "second lens unavailable" not in lines and "same-model review" not in lines:
            reasons.append('same-model review requires the line "second lens unavailable" or "same-model review"')
        if re.search(r"(?i)(?<![A-Za-z0-9_])independent(?![A-Za-z0-9_])", text or ""):
            reasons.append("independent requires same_model_as_writer false")
    return reasons
def blocks_at_max(finding: str, *, at_max: bool) -> bool:
    """At MAX, only a wrong, unsafe, or untruthful finding still blocks."""
    if not at_max:
        return True
    folded = finding.casefold()
    return any(word in folded for word in _BLOCK)
def latest_verdict_path(project: Path) -> Path:
    return Path(project) / ".chaos-engine-state" / "review-verdict.txt"
def residual_merge_reason(project: Path, verdict: str | None = None) -> str:
    """Deny gh pr merge while a residual is neither filed nor accepted by the owner."""
    if verdict is None:
        try:
            verdict = latest_verdict_path(project).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return ""
    current: dict[str, object] | None = None
    open_text = ""
    for raw in str(verdict or "").splitlines():
        line = raw.strip()
        if line.lower().startswith("residual:"):
            if current is not None and not current.get("ok"):
                open_text = str(current.get("text") or "")
                break
            current = {"text": line.split(":", 1)[1].strip(), "ok": False}
            continue
        if current is None:
            continue
        if line.lower().startswith("filed:"):
            url = line.split(":", 1)[1].strip()
            if url.startswith("https://") or url.startswith("http://"):
                current["ok"] = True
            continue
        if line.lower().startswith("accepted-by-owner:"):
            if line.split(":", 1)[1].strip():
                current["ok"] = True
    if current is not None and not current.get("ok") and not open_text:
        open_text = str(current.get("text") or "residual")
    if not open_text:
        return ""
    return (
        "ChaosEngine refused gh pr merge: residual is neither filed nor "
        f"accepted by the owner: {open_text}"
    )
def reviewer_head(snapshot: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", str(snapshot), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.stdout.strip()
def _readonly(root: Path) -> None:
    for path in sorted(root.rglob("*"), reverse=True):
        path.chmod(path.stat().st_mode & ~stat.S_IWUSR & ~stat.S_IWGRP & ~stat.S_IWOTH)
    root.chmod(root.stat().st_mode & ~stat.S_IWUSR & ~stat.S_IWGRP & ~stat.S_IWOTH)
def pin_reviewer_snapshot(repo: Path, sha: str, dest: Path) -> Path:
    """Detach dest at sha. Writers cannot commit or edit that path."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    added = subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "--detach", str(dest), sha],
        capture_output=True,
        text=True,
        check=False,
    )
    if added.returncode != 0:
        raise RuntimeError(added.stderr.strip() or "git worktree add failed")
    hooks = dest / ".snapshot-hooks"
    hooks.mkdir(exist_ok=True)
    hook = hooks / "pre-commit"
    hook.write_text("#!/bin/sh\necho snapshot is read-only >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o555)
    subprocess.run(
        ["git", "-C", str(repo), "config", "extensions.worktreeConfig", "true"],
        capture_output=True,
        text=True,
        check=False,
    )
    subprocess.run(
        ["git", "-C", str(dest), "config", "--worktree", "core.hooksPath", ".snapshot-hooks"],
        capture_output=True,
        text=True,
        check=False,
    )
    _readonly(dest)
    return dest
FINDING_TIERS = ("important", "nit", "pre_existing")
def compute_finding_class_key(rule_id: str, file_path: str, bug_class: str) -> str:
    """Deterministic fingerprint for suppressing closed findings across re-review rounds (#1019 Slice 3)."""
    import hashlib
    fp = str(file_path or "").replace(chr(92), "/").strip()
    while fp.startswith("./"):
        fp = fp[2:]
    norm = f"{str(rule_id or '').strip().casefold()}|{fp.casefold()}|{str(bug_class or '').strip().casefold()}"
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]
def scope_rereview_round(
    round_index: int,
    findings: list[dict] | tuple[dict, ...],
    *,
    prior_reviewed_head: str = "",
    current_head: str = "",
    closed_keys: set[str] | frozenset[str] = frozenset(),
) -> dict:
    """On round 2+, scope packet to delta range and suppress closed/nit/verified pre_existing blocks (#1019 Slice 3)."""
    delta_range = f"{prior_reviewed_head}..{current_head}" if (round_index >= 2 and prior_reviewed_head and current_head) else ""
    blocking: list[dict] = []
    suppressed: list[dict] = []
    for item in findings:
        tier = str(item.get("tier") or "important").strip().casefold()
        if tier not in FINDING_TIERS:
            tier = "important"
        key = str(item.get("class_key") or compute_finding_class_key(str(item.get("rule_id") or ""), str(item.get("file") or ""), str(item.get("bug_class") or "")))
        enriched = {**item, "tier": tier, "class_key": key}
        if round_index >= 2 and key in closed_keys and item.get("reintroduced") is not True:
            suppressed.append({**enriched, "suppressed_reason": "already_closed"})
        elif round_index >= 2 and tier == "nit":
            suppressed.append({**enriched, "suppressed_reason": "nit_non_blocking"})
        elif round_index >= 2 and tier == "pre_existing" and item.get("verified_untouched") is True:
            suppressed.append({**enriched, "suppressed_reason": "pre_existing_untouched"})
        else:
            blocking.append(enriched)
    return {
        "round_index": int(round_index),
        "delta_range": delta_range,
        "blocking": blocking,
        "suppressed": suppressed,
        "converged": not blocking,
    }
def strong_tier_review_problems(
    *,
    writer_cost_class: str | None,
    reviewer_cost_class: str | None,
    writer_alias: str = "",
    reviewer_alias: str = "",
    owner_opt_in_ref: str = "",
) -> list[str]:
    """Check strong-tier review requirements for free/cheap writes (REQ-15)."""
    problems: list[str] = []
    if writer_cost_class in ("free", "cheap"):
        if reviewer_cost_class != "strong":
            problems.append("strong-tier review required for free/cheap writes")
        if writer_alias and reviewer_alias and writer_alias == reviewer_alias and not owner_opt_in_ref.strip():
            problems.append("same-alias review rejected without owner_opt_in_ref")
    return problems
def filter_and_cap_findings(fs,*,compiler_diagnostics=(),max_important=32)->dict:
 dn=[str(d).casefold() for d in compiler_diagnostics if d];imp,dem,sk,adv=[],[],[],[]
 for it in fs:
  if any(d in f"{it.get('message','')} {it.get('rule_id','')}".casefold() for d in dn):sk+=[it];continue
  if str(it.get("tier","important")).casefold()!="important":adv+=[it];continue
  s=str(it.get("failure_scenario","")).strip()
  bad=not s or s.casefold() in {"n/a","na","none","style","nit","tbd","todo","-"} or len(s)<10 or len(imp)>=max_important
  (dem if bad else imp).append({**it,"tier":"nit"} if bad else it)
 return {"important":imp,"demoted":dem,"skipped_compiler":sk,"advisory":adv}
def check_model_switch_drift(rev,*,writer_models=(),switches=())->dict:
 sn={str(m).casefold() for m in writer_models if m}|{str(s.get(k)).casefold() for s in switches for k in ("from_model","to_model") if s.get(k)}
 return {"same_model_as_writer":str(rev or "").casefold() in sn,"writer_models":sorted(sn)}
_SECRET_SNAPSHOT_RE = re.compile(
    r"(?:^\.env(?:\.|$)|^\.(?:npmrc|pypirc|netrc)$|credentials|^id_(?:rsa|ed25519|ecdsa))",
    re.IGNORECASE,
)
_TIER0_NAMES = frozenset({"pyproject.toml", "package.json", "cargo.toml", "go.mod", "pom.xml", "matchers.json"})
_TIER1_PARTS = frozenset({"auth", "security", "guard", "hook", "hooks", "rpc", "mcp", "api", "routes", "middleware", "server", "vault", "supply_chain", "installer"})
def read_snapshot_file_toctou_safe(path: Path, *, max_bytes: int = 256_000) -> str:
    """Read a regular non-secret UTF-8 snapshot file with pre/post (dev, ino, size, mtime_ns) TOCTOU guard."""
    p = Path(path)
    if p.is_symlink():
        raise ValueError(f"symlink_rejected:{p.name}")
    if _SECRET_SNAPSHOT_RE.search(p.name):
        raise ValueError(f"secret_file_rejected:{p.name}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(p, flags)
    try:
        st_before = os.fstat(fd)
        if not stat.S_ISREG(st_before.st_mode):
            raise ValueError(f"not_regular_file:{p.name}")
        if st_before.st_size > max_bytes:
            raise ValueError(f"file_too_large:{st_before.st_size}>{max_bytes}")
        chunks: list[bytes] = []
        total = 0
        while True:
            blk = os.read(fd, 65536)
            if not blk:
                break
            total += len(blk)
            if total > max_bytes:
                raise ValueError(f"file_too_large:{total}>{max_bytes}")
            chunks.append(blk)
        st_after = os.fstat(fd)
    finally:
        os.close(fd)
    st_path = os.stat(p, follow_symlinks=False)
    sig_b = (st_before.st_dev, st_before.st_ino, st_before.st_size, st_before.st_mtime_ns)
    sig_a = (st_after.st_dev, st_after.st_ino, st_after.st_size, st_after.st_mtime_ns)
    sig_p = (st_path.st_dev, st_path.st_ino, st_path.st_size, st_path.st_mtime_ns)
    if sig_b != sig_a or sig_b != sig_p:
        raise ValueError("toctou_drift")
    raw = b"".join(chunks)
    ctrl = sum(1 for b in raw if (b < 32 and b not in (9, 10, 13)) or b == 127)
    if ctrl > max(3, len(raw) // 100):
        raise ValueError(f"binary_content_rejected:{p.name}")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"invalid_utf8_rejected:{p.name}") from exc
def classify_audit_priority_tier(rel_path: str) -> int:
    """Classify a relative path into security-audit priority tier 0..3."""
    norm = str(rel_path or "").replace("\\", "/").lstrip("./").casefold()
    parts = [p for p in norm.split("/") if p]
    name = parts[-1] if parts else norm
    if any(p in {"tests", "test", "docs", "fixtures"} for p in parts[:-1]) or name.endswith(".md"):
        return 3
    if name in _TIER0_NAMES or "config" in name or norm.startswith((".grok/", ".claude/")):
        return 0
    if any(tok in seg for seg in parts for tok in _TIER1_PARTS):
        return 1
    return 2
def pack_audit_batches(
    segments: list[dict] | tuple[dict, ...],
    *,
    max_chars: int = 32_000,
    max_segments: int = 6,
) -> list[list[dict]]:
    """Sort slices by (tier, rel_path, start_line) and pack into bounded batches."""
    ordered = sorted(
        (dict(s) for s in segments),
        key=lambda s: (
            classify_audit_priority_tier(str(s.get("rel_path") or s.get("path") or "")),
            str(s.get("rel_path") or s.get("path") or ""),
            int(s.get("start_line") or 0),
        ),
    )
    batches: list[list[dict]] = []
    cur: list[dict] = []
    cur_chars = 0
    for seg in ordered:
        text = str(seg.get("content") or seg.get("text") or "")
        size = len(text)
        if cur and (len(cur) >= max_segments or cur_chars + size > max_chars):
            batches.append(cur)
            cur = []
            cur_chars = 0
        cur.append(seg)
        cur_chars += size
    if cur:
        batches.append(cur)
    return batches
from runtime.review_backtest import dispatch_staggered_wave
