"""Fail-closed wrapper option parsing and shared shell option scanner (#1347)."""
from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

# (long_flags, long_values, short_flags, short_values) per wrapper in WRAPPERS.
_WRAPPER_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...], frozenset[str], frozenset[str]]] = {
 "env": (
  (
   "--ignore-environment", "--null", "--debug", "--help", "--version",
   "--list-signal-handling", "--ignore-signal", "--block-signal", "--default-signal",
  ),
  ("--unset", "--chdir", "--split-string", "--argv0"),
  frozenset("i0v"),
  frozenset("uCSa"),
 ),
 "sudo": (
  (
   "--askpass", "--background", "--bell", "--edit", "--group-only", "--help", "--list",
   "--preserve-env", "--set-home", "--login", "--non-interactive",
   "--preserve-groups", "--reset-timestamp", "--remove-timestamp",
   "--shell", "--stdin", "--validate", "--version",
  ),
  (
   "--user", "--group", "--host", "--prompt", "--close-from", "--chdir",
   "--chroot", "--command-timeout", "--role", "--type", "--other-user",
  ),
  frozenset("AbBeEHiklKnPsSvV"),
  frozenset("ughpCDRTtrU"),
 ),
 "nice": (("--help", "--version"), ("--adjustment",), frozenset(), frozenset("n")),
 "timeout": (
  ("--preserve-status", "--foreground", "--verbose", "--help", "--version"),
  ("--signal", "--kill-after"),
  frozenset("v"),
  frozenset("sk"),
 ),
 "exec": ((), (), frozenset("cl"), frozenset("a")),
 "command": ((), (), frozenset("pvV"), frozenset()),
 "nohup": (("--help", "--version"), (), frozenset(), frozenset()),
 "builtin": ((), (), frozenset(), frozenset()),
 "setsid": (("--ctty", "--fork", "--wait", "--help", "--version"), (), frozenset("cfwVh"), frozenset()),
 "chrt": (
  (
   "--all-tasks", "--batch", "--deadline", "--fifo", "--idle", "--other",
   "--rr", "--reset-on-fork", "--max", "--pid", "--verbose", "--help", "--version",
  ),
  ("--sched-runtime", "--sched-deadline", "--sched-period"),
  frozenset("abdfiorRmpvVh"),
  frozenset("TPD"),
 ),
 "ionice": (
  ("--ignore", "--help", "--version"),
  ("--class", "--classdata", "--pid", "--pgid", "--uid"),
  frozenset("tVh"),
  frozenset("cnpPu"),
 ),
 "taskset": (
  ("--all-tasks", "--pid", "--cpu-list", "--help", "--version"),
  (),
  frozenset("apcVh"),
  frozenset(),
 ),
 "caffeinate": ((), (), frozenset("dimsu"), frozenset("tw")),
 "doas": ((), (), frozenset("Lns"), frozenset("aCu")),
 "chroot": ((), (), frozenset(), frozenset()),
}
_CHRT_PRIO_RE = re.compile(r"\A[0-9]+\Z")
_TASKSET_MASK_RE = re.compile(r"\A(?:0[xX][0-9a-fA-F]+|[0-9a-fA-F]+|[0-9]+(?:[-,:][0-9]+)*)\Z")
_SHELL_ARG_OPTIONS = frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
_TIMEOUT_SIMPLE_DUR_RE = re.compile(r"\A(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[smhd]?\Z")
_TIMEOUT_FAIL_DUR_RE = re.compile(r"\A(?:[+-]|inf|nan|0[xX])", re.IGNORECASE)
_NICE_NUMERIC_RE = re.compile(r"\A(?:[-+]|--)[0-9]+\Z")


def _split_env_s(s_val: str) -> list[str] | None:
 """Split simple GNU ``env -S`` payloads; fail closed on escapes, ``$``, ``#``, or mixed quotes."""
 if "$" in s_val or "\\" in s_val or any(ord(c) < 32 or ord(c) == 127 for c in s_val):
  return None
 in_sq = False
 in_dq = False
 for ch in s_val:
  if ch == "'":
   if in_dq:
    return None
   in_sq = not in_sq
  elif ch == '"':
   if not in_sq:
    in_dq = not in_dq
  elif ch == "#" and not in_sq and not in_dq:
   return None
 if in_sq or in_dq:
  return None
 try:
  return shlex.split(s_val)
 except ValueError:
  return None


def _consume_wrapper_options(
 head: str,
 arguments: list[str],
 index: int,
 chdirs: list[str],
 split_depth: int,
) -> tuple[list[str], int, bool, int]:
 """Fail-closed wrapper option consumer; returns ``(args, next_idx, failed, split_depth)``."""
 if head == "chroot":
  return arguments, index, True, split_depth
 long_flags, long_values, short_flags, short_values = _WRAPPER_SPECS.get(
  head, ((), (), frozenset(), frozenset())
 )
 chdir_long = "--chdir" if head in {"env", "sudo"} else ""
 chdir_short = "C" if head == "env" else ("D" if head == "sudo" else "")
 saw_pid = False
 saw_command_query = False
 start_index = index
 index += 1
 while index < len(arguments):
  tok = arguments[index]
  if tok == "--":
   index += 1
   break
  if head == "nice" and _NICE_NUMERIC_RE.fullmatch(tok):
   index += 1
   continue
  if tok.startswith("--"):
   matched = _match_long_option(tok, long_flags, long_values)
   if matched is None:
    return arguments, index, True, split_depth
   name, sep, attached = tok[2:].partition("=")
   opts = (*long_values, *long_flags)
   canon = next((o for o in opts if o == f"--{name}"), None) or next(o for o in opts if o[2:].startswith(name))
   if matched == "flag":
    if head == "env" and canon == "--split-string":
     if not sep:
      return arguments, index, True, split_depth
     s_parts = _split_env_s(attached)
     if s_parts is None or split_depth >= 4:
      return arguments, index, True, split_depth
     arguments = arguments[:index] + s_parts + arguments[index + 1 :]
     split_depth += 1
     continue
    if head == "sudo" and canon == "--chroot":
     return arguments, index, True, split_depth
    if head in {"chrt", "taskset"} and canon == "--pid":
     saw_pid = True
    if chdir_long and canon == chdir_long and sep:
     chdirs.append(attached)
    index += 1
    continue
   if head == "sudo" and canon == "--chroot":
    return arguments, index, True, split_depth
   if index + 1 >= len(arguments):
    if head == "env" and canon == "--split-string":
     return arguments, index, True, split_depth
    return arguments, index + 1, False, split_depth
   val = arguments[index + 1]
   if head == "env" and canon == "--split-string":
    s_parts = _split_env_s(val)
    if s_parts is None or split_depth >= 4:
     return arguments, index, True, split_depth
    arguments = arguments[:index] + s_parts + arguments[index + 2 :]
    split_depth += 1
    continue
   if chdir_long and canon == chdir_long:
    chdirs.append(val)
   index += 2
   continue
  if tok.startswith("-") and len(tok) > 1:
   consumed = False
   for pos, ch in enumerate(tok[1:]):
    if ch in short_values:
     if head == "sudo" and ch == "R":
      return arguments, index, True, split_depth
     rem = tok[pos + 2 :]
     if head == "env" and ch == "S":
      if rem:
       s_val, next_i = rem, index + 1
      elif index + 1 < len(arguments):
       s_val, next_i = arguments[index + 1], index + 2
      else:
       return arguments, index, True, split_depth
      s_parts = _split_env_s(s_val)
      if s_parts is None or split_depth >= 4:
       return arguments, index, True, split_depth
      arguments = arguments[:index] + s_parts + arguments[next_i:]
      split_depth += 1
      consumed = True
      break
     if rem:
      if ch == chdir_short:
       chdirs.append(rem)
      index += 1
     elif index + 1 < len(arguments):
      if ch == chdir_short:
       chdirs.append(arguments[index + 1])
      index += 2
     else:
      index += 1
     consumed = True
     break
    if ch not in short_flags:
     return arguments, index, True, split_depth
    if head in {"chrt", "taskset"} and ch == "p":
     saw_pid = True
    if head == "command" and ch in {"v", "V"}:
     saw_command_query = True
   if not consumed:
    index += 1
   continue
  if head == "env" and tok == "-":
   index += 1
   while index < len(arguments) and ENV_ASSIGNMENT.match(arguments[index]):
    index += 1
   break
  if head in {"env", "sudo"} and ENV_ASSIGNMENT.match(tok):
   index += 1
   continue
  break
 if head == "command" and saw_command_query:
  return arguments, start_index, False, split_depth
 if head == "timeout" and index < len(arguments):
  dur = arguments[index]
  if (
   dur != dur.strip()
   or _TIMEOUT_FAIL_DUR_RE.match(dur)
   or any(ord(c) < 32 or ord(c) >= 127 for c in dur)
  ):
   return arguments, index, True, split_depth
  if _TIMEOUT_SIMPLE_DUR_RE.fullmatch(dur):
   index += 1
 if head == "chrt" and not saw_pid:
  if index >= len(arguments) or _CHRT_PRIO_RE.fullmatch(arguments[index]) is None:
   return arguments, index, True, split_depth
  index += 1
 if head == "taskset" and not saw_pid:
  if index >= len(arguments) or _TASKSET_MASK_RE.fullmatch(arguments[index]) is None:
   return arguments, index, True, split_depth
  index += 1
 return arguments, index, False, split_depth


def _apply_wrapper_chdirs(chdirs: list[str], cwd: Path, cwd_computed: bool) -> tuple[Path, bool]:
 for raw_dir in chdirs:
  if not raw_dir or UNSURE.search(raw_dir):
   cwd_computed = True
   continue
  expanded = Path(os.path.expanduser(raw_dir))
  if cwd_computed:
   if expanded.is_absolute():
    cwd = expanded.resolve()
    cwd_computed = False
   continue
  cwd = (cwd / expanded).resolve()
 return cwd, cwd_computed


def _gh_merge_prefix_unsafe(
 words: list[str], rest: list[str], chdirs: list[str], split_depth: int, overrides: tuple[str, ...]
) -> bool:
 if chdirs or split_depth > 0:
  return True
 prefix_len = max(0, len(words) - len(rest) - 1)
 return any(
  tok.startswith(overrides)
  or tok.startswith("--chr")
  or (tok.startswith("-") and not tok.startswith("--") and any(c in "CDR" for c in tok[1:]))
  for tok in words[:prefix_len]
 )


def _scan_shell_options(arguments: list[str]) -> tuple[int, bool, bool, bool]:
 """Scan shell options before ``--`` or first operand -> ``(idx, saw_c, saw_noexec, saw_rcfile)``."""
 index = 0
 saw_c = False
 saw_noexec = False
 saw_rcfile = False
 while index < len(arguments):
  tok = arguments[index]
  if tok == "--":
   index += 1
   break
  if tok in _SHELL_ARG_OPTIONS:
   if tok in {"-o", "+o"} and index + 1 < len(arguments) and arguments[index + 1] == "noexec":
    saw_noexec = True
   elif tok in {"--rcfile", "--init-file"}:
    saw_rcfile = True
   index += 2
   continue
  if tok.startswith(("--rcfile=", "--init-file=")):
   saw_rcfile = True
   index += 1
   continue
  if tok == "--noexec":
   saw_noexec = True
   index += 1
   continue
  if tok.startswith(("-", "+")) and len(tok) > 1 and not tok.startswith("--"):
   is_minus = tok[0] == "-"
   consumed = False
   for pos, ch in enumerate(tok[1:]):
    if ch in "oO":
     rem = tok[pos + 2 :]
     if rem:
      if ch == "o" and rem == "noexec":
       saw_noexec = True
      index += 1
     elif index + 1 < len(arguments):
      if ch == "o" and arguments[index + 1] == "noexec":
       saw_noexec = True
      index += 2
     else:
      index += 1
     consumed = True
     break
    if is_minus and ch == "c":
     saw_c = True
    elif is_minus and ch == "n":
     saw_noexec = True
   if not consumed:
    index += 1
   continue
  if tok.startswith("--"):
   index += 1
   continue
  break
 return index, saw_c, saw_noexec, saw_rcfile


def _is_strict_noexec_shell_check(arguments: list[str], quote_masks: list[str] | None = None) -> bool:
 """True only for non-executing ``-n`` shell checks on literal, non-expanding operands (#1347)."""
 if quote_masks is not None and len(quote_masks) != len(arguments):
  return False
 saw_noexec, options, operands = False, True, 0
 for idx, token in enumerate(arguments):
  if not token or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in token):
   return False
  mask = quote_masks[idx] if quote_masks is not None else "0" * len(token)
  if len(mask) != len(token) or any(ch in "*?[]{}" and flag == "0" for ch, flag in zip(token, mask)):
   return False
  if (token[0] in "=~" and mask[0] == "0") or any(
   token[i : i + 2] == "=(" and mask[i : i + 2] == "00" for i in range(len(token) - 1)
  ):
   return False
  if options and token == "--":
   options = False
   continue
  if options and token.startswith(("--", "+")):
   return False
  if options and token.startswith("-") and len(token) > 1:
   chars = set(token[1:])
   if not chars <= {"n", "e", "u", "v", "x"}:
    return False
   saw_noexec = saw_noexec or ("n" in chars)
   continue
  options = False
  if token == "-" or UNSURE.search(token):
   return False
  operands += 1
 return saw_noexec and operands > 0


def _shell_options_request_noexec(arguments: list[str]) -> bool:
 """True when shell options before ``--`` or first operand request ``-n`` / ``--noexec``."""
 return _scan_shell_options(arguments)[2]
def _is_abs_temp_root(val: str) -> bool:
 import posixpath
 if not val or "\x00" in val or not val.startswith("/") or ".." in val.split("/"):
  return False
 norm = posixpath.normpath(val)
 if norm == "/":
  return False
 roots = ("/tmp", "/var/tmp", "/private/tmp", "/var/folders", "/dev/shm")
 if not any(norm == r or norm.startswith(r + "/") for r in roots):
  return False
 if os.name != "nt":
  try:
   real = os.path.realpath(norm)
   real_roots = {os.path.realpath(r) for r in roots}
  except (OSError, ValueError):
   return False
  return any(real == r or real.startswith(r + "/") for r in real_roots)
 return True
def _mktemp_dir_status(rhs: str) -> tuple[bool, bool]:
 """Return ``(is_safe, has_explicit_abs_root)`` for ``mktemp -d`` (#1362)."""
 if rhs.startswith("$(") and rhs.endswith(")"):
  inner = rhs[2:-1].strip()
 elif rhs.startswith("`") and rhs.endswith("`"):
  inner = rhs[1:-1].strip()
 else:
  return False, False
 if any(ch in inner for ch in ("$", "`", ";", "&", "|", "\n", "\r", "\0")):
  return False, False
 try:
  toks = shlex.split(inner)
 except ValueError:
  return False, False
 if not toks or toks[0] != "mktemp":
  return False, False
 is_dir = has_t = has_p = False
 pos: list[str] = []
 idx = 1
 while idx < len(toks):
  tok = toks[idx]
  if tok == "--":
   pos.extend(toks[idx + 1 :]); break
  if tok in {"-d", "--directory"}:
   is_dir = True
  elif tok in {"-u", "--dry-run"}:
   return False, False
  elif tok == "-t":
   has_t = True
  elif tok in {"-q", "--quiet"}:
   pass
  elif tok == "-p":
   if idx + 1 >= len(toks) or not _is_abs_temp_root(toks[idx + 1]):
    return False, False
   idx += 1
   has_p = True
  elif tok.startswith(("--tmpdir=", "-p")):
   val = tok.split("=", 1)[1] if tok.startswith("--tmpdir=") else tok[2:]
   if not _is_abs_temp_root(val):
    return False, False
   has_p = True
  elif tok.startswith("--suffix="):
   if "/" in tok.split("=", 1)[1] or ".." in tok:
    return False, False
  elif tok.startswith("-") and tok != "-":
   return False, False
  else:
   pos.append(tok)
  idx += 1
 if not is_dir or len(pos) > 1:
  return False, False
 if pos:
  tmpl = pos[0]
  if tmpl in {".", ".."} or ".." in tmpl.split("/"):
   return False, False
  if "/" in tmpl:
   return _is_abs_temp_root(tmpl), True
  return (has_t or has_p), has_p
 return True, has_p
def _is_safe_mktemp_dir(rhs: str) -> bool:
 """True only for `mktemp -d` staying inside an absolute temp root (#1362)."""
 return _mktemp_dir_status(rhs)[0]

_CLEAN_SCRIPT_SAFE_TOOL_BASENAMES: dict[str, str] = {
 "APKSIGNER": "apksigner",
 "AAPT": "aapt",
 "AAPT2": "aapt2",
 "ZIPALIGN": "zipalign",
 "D8": "d8",
 "BUNDLETOOL": "bundletool",
 "JARSIGNER": "jarsigner",
 "KEYTOOL": "keytool",
 "ADB": "adb",
 "SDKMANAGER": "sdkmanager",
 "JAVAC": "javac",
 "JAVA": "java",
}
_CLEAN_SCRIPT_SAFE_TOOL_VARS = frozenset(_CLEAN_SCRIPT_SAFE_TOOL_BASENAMES)
_CLEAN_SCRIPT_TEXT: contextvars.ContextVar[str] = contextvars.ContextVar("ce_clean_script_text", default="")
_SAFE_SDK_PREFIX_SEG_RE = re.compile(r"^(?:[A-Za-z0-9._+-]+|\$(?:[A-Za-z_][A-Za-z0-9_]*|\{[A-Za-z_][A-Za-z0-9_]*\}))$")


def _tool_base_matches(base: str, expected_base: str) -> bool:
 if not base or any(ch in base for ch in ("$", "`", "\\", "'", '"', ";", "|", "&")) or any(ch.isspace() for ch in base):
  return False
 low = base.casefold()
 for ext in (".exe", ".bat", ".cmd"):
  if low.endswith(ext):
   low = low[: -len(ext)]
   break
 return low == expected_base


def _tool_path_matches_expected(val: str, expected_base: str, *, allow_prefix_vars: bool = False) -> bool:
 if not val or any(ch in val for ch in ("`", "\\", "'", '"', ";", "|", "&", "\n", "\r", "\0")) or any(ch.isspace() for ch in val):
  return False
 parts = val.replace("\\", "/").split("/")
 if ".." in parts:
  return False
 base = parts[-1]
 if not _tool_base_matches(base, expected_base):
  return False
 prefix_parts = parts[:-1]
 if allow_prefix_vars:
  return all(p == "" or _SAFE_SDK_PREFIX_SEG_RE.fullmatch(p) is not None for p in prefix_parts)
 return "$" not in val


def _safe_tool_cmd_sub_atom(atom: str, expected_base: str, script_text: str) -> bool:
 s = atom.strip()
 if not s:
  return False
 if re.fullmatch(rf"command\s+-v\s+(?:--\s+)?{re.escape(expected_base)}(?:\s+2>/dev/null)?", s):
  return True
 m = re.fullmatch(r"""resolve_sdk_bin\s+["']([^"']+)["']""", s)
 if m and _tool_path_matches_expected(m.group(1), expected_base, allow_prefix_vars=True):
  fn_m = re.search(r"(?:^|\n)\s*(?:function\s+)?resolve_sdk_bin\s*(?:\(\s*\))?\s*\{([\s\S]*?)(?:\n\}|\s*\})", script_text)
  if fn_m is None:
   return False
  body = fn_m.group(1)
  return not (DELETE_WORD.search(body) or _EVAL_WORD.search(body))
 return False


def _safe_tool_rhs_in_script(rhs: str, ident: str, expected_base: str, script_text: str) -> bool:
 s = rhs.strip()
 if not s or "\n" in s or "\r" in s or "`" in s:
  return False
 if _tool_path_matches_expected(s, expected_base, allow_prefix_vars=True):
  return True
 if s.startswith("$(") and s.endswith(")"):
  try:
   if _scan_balanced_paren(s, 1) != len(s):
    return False
  except ValueError:
   return False
  inner = s[2:-1].strip()
  return bool(inner) and all(_safe_tool_cmd_sub_atom(part, expected_base, script_text) for part in inner.split("||"))
 for prefix in (f"${{{ident}:-", f"${{{ident}_BIN:-"):
  if s.startswith(prefix) and s.endswith("}"):
   try:
    if _scan_balanced_brace(s, 0, None) != len(s):
     return False
   except ValueError:
    return False
   fb = s[len(prefix) : -1].strip()
   if fb.startswith("$(") and fb.endswith(")"):
    try:
     if _scan_balanced_paren(fb, 1) != len(fb):
      return False
    except ValueError:
     return False
    inner = fb[2:-1].strip()
    return bool(inner) and all(_safe_tool_cmd_sub_atom(part, expected_base, script_text) for part in inner.split("||"))
   return _tool_path_matches_expected(fb.strip("'\""), expected_base, allow_prefix_vars=True)
 return False


def _has_unsafe_printf_v(rest: list[str], watch: set[str]) -> bool:
 for idx, a in enumerate(rest):
  if a == "--":
   break
  if a == "-v":
   if idx + 1 >= len(rest):
    return True
   tgt = rest[idx + 1]
   if tgt in watch or "$" in tgt or "`" in tgt:
    return True
  elif a.startswith("-v") and len(a) > 2:
   tgt = a[2:]
   if tgt in watch or "$" in tgt or "`" in tgt:
    return True
 return False


def _has_unsafe_read(rest: list[str], watch: set[str]) -> bool:
 targets = [a for a in rest if not a.startswith("-")]
 if not targets:
  return True
 return any(re.split(r"[\[\s]", a)[0] in watch or "$" in a or "`" in a for a in targets)


def _has_unsafe_env_builtin(head_tok: str, rest: list[str], watch: set[str]) -> bool:
 if head_tok not in {"export", "readonly", "local", "declare", "typeset"}:
  return False
 if head_tok in {"declare", "typeset", "local"} and any("n" in a[1:] for a in rest if a.startswith("-") and not a.startswith("--")):
  return True
 for a in rest:
  if a.startswith("-"):
   continue
  m = _ASSIGNMENT_WORD.fullmatch(a)
  if m:
   if m.group("name") in watch:
    continue
   continue
  if a in watch or "$" in a or "`" in a:
   return True
 return False


def _outer_env_tool_override_safe(outer: str, ident: str, expected_base: str) -> bool:
 if not outer:
  return True
 watch = {ident, f"{ident}_BIN"}
 try:
  events = _parse_shell(outer)
 except ValueError:
  return False

 def _walk(evs) -> bool:
  for kind, payload in evs:
   if kind != "cmd" or not isinstance(payload, _SimpleCommand):
    continue
   head_tok, _raw, rest, _chdirs, _hf, split_depth = _head_full(payload.words)
   if _hf or split_depth > 0:
    return False
   if head_tok in {"eval", "source", ".", "mapfile", "readarray", "for", "select", "declare", "typeset"}:
    return False
   if head_tok == "printf" and _has_unsafe_printf_v(rest, watch):
    return False
   if head_tok == "read" and _has_unsafe_read(rest, watch):
    return False
   if _has_unsafe_env_builtin(head_tok, rest, watch):
    return False
   for word in payload.words:
    m = _ASSIGNMENT_WORD.fullmatch(word)
    if not m or m.group("name") not in watch:
     continue
    if m.group("append") == "+=":
     return False
    val = m.group("value")
    if any(sub in val for sub in ("$(", "`")) or not _tool_path_matches_expected(val, expected_base, allow_prefix_vars=False):
     return False
   for sub in payload.cmd_subs:
    if any(w in sub for w in watch):
     try:
      if not _walk(_parse_shell(sub)):
       return False
     except ValueError:
      return False
  return True

 return _walk(events)


def _script_tool_assign_safe(script_text: str, ident: str, expected_base: str) -> bool:
 if not script_text:
  return False
 if re.search(r"\$\{![^}]+\}", script_text) or re.search(rf"\b{re.escape(ident)}\s*\[", script_text):
  return False
 if re.search(rf"(?:^|[;\n\s])(?:for|select)\s+{re.escape(ident)}\b", script_text):
  return False
 try:
  events = _parse_shell(script_text)
 except ValueError:
  return False
 watch = {ident}
 saw_assign = False

 def _walk(evs, *, credit: bool) -> bool:
  nonlocal saw_assign
  for kind, payload in evs:
   if kind != "cmd" or not isinstance(payload, _SimpleCommand):
    continue
   head_tok, _raw, rest, _chdirs, _hf, split_depth = _head_full(payload.words)
   if _hf or split_depth > 0:
    return False
   if head_tok in {"eval", "source", ".", "mapfile", "readarray"}:
    return False
   if head_tok in {"for", "select"} and rest and rest[0] == ident:
    return False
   if head_tok == "printf" and _has_unsafe_printf_v(rest, watch):
    return False
   if head_tok == "read" and (ident == "REPLY" or _has_unsafe_read(rest, watch)):
    return False
   if _has_unsafe_env_builtin(head_tok, rest, watch):
    return False
   for word in payload.words:
    m = _ASSIGNMENT_WORD.fullmatch(word)
    if not m or m.group("name") != ident:
     continue
    if m.group("append") == "+=":
     return False
    if not _safe_tool_rhs_in_script(m.group("value"), ident, expected_base, script_text):
     return False
    if credit:
     saw_assign = True
   for sub in payload.cmd_subs:
    try:
     if not _walk(_parse_shell(sub), credit=False):
      return False
    except ValueError:
     return False
  return True

 return _walk(events, credit=True) and saw_assign


def _head_token_is_quoted(head: str, words: list[str], quote_masks: list[str] | None) -> bool:
 if quote_masks is None or len(quote_masks) != len(words):
  return False
 for word, mask in zip(words, quote_masks):
  if ENV_ASSIGNMENT.match(word):
   continue
  if word == head or os.path.basename(word) == head:
   return bool(mask) and len(mask) == len(word) and set(mask) == {"1"}
 return False


def _is_allowed_clean_script_tool_head(
 head: str,
 words: list[str],
 *,
 clean_tracked: bool = False,
 quote_masks: list[str] | None = None,
) -> bool:
 """Allow known non-delete Android/verification tool variables inside clean tracked repo scripts (#1540)."""
 script_text = _CLEAN_SCRIPT_TEXT.get() or ""
 if clean_tracked is not True or not script_text:
  return False
 ident = _simple_head_name(head)
 expected_base = _CLEAN_SCRIPT_SAFE_TOOL_BASENAMES.get(ident or "")
 if not ident or not expected_base:
  return False
 if not _head_token_is_quoted(head, words, quote_masks):
  _note_span(words)
  raise Unsure(f"computed command head ({head})")
 if any(_DELETE_STYLE_FLAG.fullmatch(w) for w in words[1:]):
  return False
 if not _outer_env_tool_override_safe(_COMMAND.get() or "", ident, expected_base):
  _note_span(words)
  raise Unsure(f"computed command head ({head})")
 if not _script_tool_assign_safe(script_text, ident, expected_base):
  _note_span(words)
  raise Unsure(f"computed command head ({head})")
 return True


_CE_TRACKED_TELEMETRY = frozenset({
 f"{STATE_DIR}/addon-denials.json",
 f"{STATE_DIR}/delegation-outcomes.jsonl",
 f"{STATE_DIR}/delegation-plan-step.json",
 f"{STATE_DIR}/delegation-receipt.json",
 f"{STATE_DIR}/diff-snapshot.json",
 f"{STATE_DIR}/direct-edits.jsonl",
 f"{STATE_DIR}/doctor-failure.json",
 f"{STATE_DIR}/env-blockers.jsonl",
 f"{STATE_DIR}/host-completion.json",
 f"{STATE_DIR}/host-telemetry.json",
 f"{STATE_DIR}/install-console.log",
 f"{STATE_DIR}/install-trace.json",
 f"{STATE_DIR}/model-switches.jsonl",
 f"{STATE_DIR}/open-pull-request.json",
 f"{STATE_DIR}/owner-finish-goal.json",
 f"{STATE_DIR}/phase-ledger.json",
 f"{STATE_DIR}/recommended-tier.json",
 f"{STATE_DIR}/retrieve-justification.json",
 f"{STATE_DIR}/retrieve-usage.json",
 f"{STATE_DIR}/review-rounds.json",
 f"{STATE_DIR}/review-rounds.jsonl",
 f"{STATE_DIR}/scope-freeze.json",
 f"{STATE_DIR}/session-mode.json",
 f"{STATE_DIR}/writer-attributions.jsonl",
})
_SEALED_BUILD_CONFIG_REL = ".chaos-engine/ephemeral-build-paths.txt"


def _load_sealed_build_patterns(wt_path: Path, *, remote_ref: str | None = None) -> tuple[re.Pattern[str], ...]:
 """Load repo-declared ephemeral sealed-build patterns strictly from HEAD or remote default blob (#1520)."""
 blob = _blob_bytes(wt_path, "HEAD", _SEALED_BUILD_CONFIG_REL)
 if blob is None and remote_ref:
  blob = _blob_bytes(wt_path, remote_ref, _SEALED_BUILD_CONFIG_REL)
 if not blob:
  return ()
 try:
  text = blob.decode("utf-8")
 except UnicodeDecodeError:
  return ()
 compiled: list[re.Pattern[str]] = []
 for raw in text.splitlines():
  pat = raw.strip().replace("\\", "/")
  if not pat or pat.startswith("#"):
   continue
  while pat.startswith("./"):
   pat = pat[2:]
  pat = pat.rstrip("/")
  parts = pat.split("/") if pat else []
  first_seg = parts[0] if parts else ""
  if (
   not pat
   or pat.startswith("/")
   or re.match(r"^[A-Za-z]:", pat)
   or ".." in parts
   or not first_seg
   or first_seg in {".", "..", ".git"}
   or any(ch in first_seg for ch in ("*", "?", "[", "]"))
  ):
   continue
  compiled.append(_pattern_regex(pat))
  if not pat.endswith("/**"):
   compiled.append(_pattern_regex(f"{pat}/**"))
 return tuple(compiled)


def _matches_sealed_build_patterns(rel_clean: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
 norm = rel_clean.strip("/")
 if not norm or not patterns:
  return False
 return any(rx.match(norm) is not None for rx in patterns)


def _worktree_head_merged_status(wt_path: Path) -> tuple[str | None, bool]:
 """Return (remote_default_ref, head_is_merged) for linked worktree cleanup (#1520)."""
 remote_ref = _remote_default_branch_ref(wt_path)
 if remote_ref is None:
  return None, False
 if _git(wt_path, "merge-base", "--is-ancestor", "HEAD", remote_ref).returncode == 0:
  return remote_ref, True
 head_branch = _git(wt_path, "symbolic-ref", "--short", "--quiet", "HEAD")
 branch_name = head_branch.stdout.strip() if head_branch.returncode == 0 else ""
 if branch_name and _branch_squash_merged_ok(wt_path, branch_name, remote_ref):
  return remote_ref, True
 return remote_ref, False


_SCRIPT_DIRNAME_SUB_RE = re.compile(
 r"""\$\(\s*dirname(?:\s+--)?\s+["']?(?:\$0|\$\{0\}|\$\{BASH_SOURCE(?:\[0\])?\}|\$BASH_SOURCE)["']?\s*\)"""
)
_CD_PWD_SUB_RE = re.compile(
 r"""^\$\(\s*cd(?:\s+(?:-[PL]|--))*\s+(?P<target>.+?)\s*&&\s*pwd(?:\s+-[PL])?\s*\)$"""
)
_GIT_TOPLEVEL_SUB_RE = re.compile(
 r"""^\$\(\s*git(?:\s+-C\s+(?P<dir>\S+))?\s+rev-parse\s+--show-toplevel\s*\)$"""
)
_VAR_OR_EMPTY_DEFAULT_RE = re.compile(
 r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)(?::-)?\}|([A-Za-z_][A-Za-z0-9_]*))"
)
_GITIGNORED_SECRET_FILE_RE = re.compile(
 r"(?i)(?:^\.env(?:\.|$|rc$)|^secrets\.properties$|^browserstack\.yml$|^login\.json$"
 r"|^auth\.json$|^google-services\.json$|^kubeconfig$|^authorized_keys$"
 r"|^\.(?:pgpass|my\.cnf|netrc|npmrc|pypirc|dockercfg|kube|aws|gnupg|ssh|htpasswd|gem)$"
 r"|(?:^|[-_])service[-_]?account|firebase[-_]?adminsdk|api[-_]?key|keystore"
 r"|cookies?\.(?:txt|json|sqlite3?|db)$|session\.(?:db|sqlite3?)$"
 r"|credential|secret|token|password|oauth|keychain|wallet|htpasswd|private[-_]?key"
 r"|\.(?:pem|key|p8|p12|pfx|jks|keystore|kdbx|tfstate|tfvars|ovpn|asc|gpg|pgp)(?:\.backup)?$"
 r"|^id_(?:rsa|ed25519|ecdsa|dsa)(?:\.|$))"
)


def _is_safe_build_output_target(target: Path, cwd: Path, *, script_path: Path | None = None) -> bool:
 probe_root = script_path.parent if script_path is not None else cwd
 probe = _git(probe_root, "rev-parse", "--show-toplevel")
 if probe.returncode != 0 or not probe.stdout.strip():
  return False
 try:
  top = Path(probe.stdout.strip()).resolve()
  resolved_target = target.resolve()
  rel = resolved_target.relative_to(top)
 except (OSError, ValueError):
  return False
 if not rel.parts or rel.parts[0] not in _SAFE_BUILD_DIRS:
  return False
 if target.exists() and _has_symlink_below(top, target if target.is_absolute() else (cwd / target)):
  return False
 tracked = _git(top, "ls-files", "--", rel.as_posix())
 return tracked.returncode == 0 and not tracked.stdout.strip()


def _expand_script_vars(
 value: str,
 vars_map: dict[str, str],
 cwd: Path,
 script_path: Path | None,
 *,
 _depth: int = 0,
) -> str | None:
 if _depth > 6:
  return None
 stripped = value.strip()
 if _PWD_CMD_RE.match(stripped):
  if "rev-parse" in stripped and script_path is not None:
   probe = _git(script_path.parent, "rev-parse", "--show-toplevel")
   if probe.returncode == 0 and probe.stdout.strip():
    return str(Path(probe.stdout.strip()).resolve())
  return str(cwd)
 if script_path is not None:
  git_m = _GIT_TOPLEVEL_SUB_RE.match(stripped)
  if git_m:
   raw_dir = _strip_outer_quotes(git_m.group("dir") or "")
   if raw_dir:
    exp_dir = _expand_script_vars(raw_dir, vars_map, cwd, script_path, _depth=_depth + 1)
    if exp_dir:
     cand_dir = Path(exp_dir)
     base_dir = cand_dir if cand_dir.is_absolute() else (cwd / cand_dir)
    else:
     base_dir = None
   else:
    base_dir = script_path.parent
   if base_dir is not None:
    probe = _git(base_dir, "rev-parse", "--show-toplevel")
    if probe.returncode == 0 and probe.stdout.strip():
     return str(Path(probe.stdout.strip()).resolve())
  cd_m = _CD_PWD_SUB_RE.match(stripped)
  if cd_m:
   raw_target = _strip_outer_quotes(cd_m.group("target").strip())
   replaced = _SCRIPT_DIRNAME_SUB_RE.sub(lambda _m: str(script_path.parent.resolve()), raw_target)
   exp_target = _expand_script_vars(replaced, vars_map, cwd, script_path, _depth=_depth + 1)
   if exp_target is not None and not UNSURE.search(exp_target) and not glob.has_magic(exp_target):
    cand = Path(exp_target)
    return str((cand if cand.is_absolute() else (cwd / cand)).resolve())
 norm = re.sub(r"\$\(\s*pwd(?:\s+-[PL])?\s*\)|`pwd(?:\s+-[PL])?`", lambda _m: str(cwd), value)
 def _sub(match: re.Match[str]) -> str:
  name = match.group(1) or match.group(2)
  if name in vars_map:
   return vars_map[name]
  return match.group(0)
 expanded = _VAR_OR_EMPTY_DEFAULT_RE.sub(_sub, norm)
 if UNSURE.search(expanded) or glob.has_magic(expanded):
  return None
 return expanded


def _is_single_literal_gitignored_file(path: Path, top: Path, dirty_lines: list[str]) -> bool:
 """True for a single explicitly named literal non-secret gitignored regular file inside *top* (#1613)."""
 if len(dirty_lines) != 1 or not dirty_lines[0].startswith("!! "):
  return False
 if ".." in path.parts or path.is_symlink():
  return False
 nonlit = _NONLITERAL_TARGETS.get()
 if nonlit is not None and str(path) in nonlit:
  return False
 try:
  st = os.lstat(path)
 except OSError:
  return False
 if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
  return False
 try:
  top_real = top.resolve()
  path_real = path.resolve()
  rel = path_real.relative_to(top_real)
 except (OSError, ValueError):
  return False
 if nonlit is not None and str(path_real) in nonlit:
  return False
 if not rel.parts or ".git" in rel.parts:
  return False
 raw_abs = Path(os.path.abspath(path))
 try:
  raw_rel = raw_abs.relative_to(top)
 except ValueError:
  try:
   raw_rel = raw_abs.relative_to(top_real)
  except ValueError:
   return False
 if ".." in raw_rel.parts:
  return False
 cur = top_real
 for part in raw_rel.parts:
  cur = cur / part
  if cur.is_symlink() or getattr(cur, "is_junction", lambda: False)():
   return False
 if cur != path_real:
  return False
 if never_touch(path) or never_touch(path_real):
  return False
 if any(_GITIGNORED_SECRET_FILE_RE.search(part) for part in rel.parts):
  return False
 rel_posix = rel.as_posix()
 tracked = _git(top, "ls-files", "--", rel_posix)
 if tracked.returncode != 0 or tracked.stdout.strip():
  return False
 ignored = _git(top, "check-ignore", "-q", "--", rel_posix)
 return ignored.returncode == 0
