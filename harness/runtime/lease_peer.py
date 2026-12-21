"""Peer-authenticated loopback lease, entropy-guarded scrub, optional Landlock (#1120)."""
from __future__ import annotations
import ctypes, math, os, re, socket, struct, sys
PLACEHOLDERS = frozenset({"local", "none", "sk-1", "dummy", "changeme", "password"})
_TOK_PREFIX = re.compile(r"^(?:sk-|ghp_|AKIA|Bearer\s)", re.I)
_HDR_SECRET = re.compile(r"(?i)^((?:set-cookie|authorization|x-api-key):)\s*.+$")
_URL_CRED = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s@?#]+@")
SO_PEERCRED = getattr(socket, "SO_PEERCRED", None)
def _shannon_entropy(val: str) -> float:
  if not val:
    return 0.0
  n = len(val)
  freq: dict[str, int] = {}
  for ch in val:
    freq[ch] = freq.get(ch, 0) + 1
  return -sum((c / n) * math.log2(c / n) for c in freq.values())
def peer_ids(conn: socket.socket) -> tuple[int, int, int]:
  if conn.family != socket.AF_UNIX or SO_PEERCRED is None:
    raise PermissionError("peer credentials require AF_UNIX SO_PEERCRED")
  try:
    raw = conn.getsockopt(socket.SOL_SOCKET, SO_PEERCRED, struct.calcsize("3i"))
    pid, uid, gid = struct.unpack("3i", raw)
  except (OSError, struct.error) as exc:
    raise PermissionError("peer credentials unavailable") from exc
  return pid, uid, gid
def authorize_peer(conn: socket.socket, *, expect_uid: int | None = None) -> tuple[int, int]:
  pid, uid, _gid = peer_ids(conn)
  want = os.getuid() if expect_uid is None else expect_uid
  if uid != want:
    raise PermissionError("peer uid mismatch")
  return pid, uid
def scrub_secret(text: str, secret: str) -> str:
  val = str(secret or "")
  if len(val) < 8 or val.casefold() in PLACEHOLDERS:
    return text
  if _shannon_entropy(val) < 2.5 and not _TOK_PREFIX.match(val):
    return text
  return text.replace(val, "[REDACTED]")
def scrub_journal(text: str, secrets: list[str]) -> str:
  out = text
  for secret in secrets:
    out = scrub_secret(out, secret)
  out = _URL_CRED.sub(r"\1[REDACTED]@", out)
  lines = []
  for line in out.splitlines():
    m = _HDR_SECRET.match(line)
    if m:
      lines.append(f"{m.group(1)} [REDACTED]")
    else:
      lines.append(line)
  return "\n".join(lines)
def route_ok(route: str) -> bool:
  raw = str(route or "")
  return not any(tok in raw for tok in ("?", "#", "%", "\\", "//", "/../", "/./")) and ".." not in raw.split("/")
def landlock_status() -> dict:
  if not sys.platform.startswith("linux"):
    return {"available": False, "reason": "non-linux"}
  try:
    libc = ctypes.CDLL(None, use_errno=True)
    rc = libc.syscall(444, 0, 0, 1)  # LANDLOCK_CREATE_RULESET_VERSION
  except (AttributeError, OSError):
    return {"available": False, "reason": "landlock unavailable"}
  if rc < 0:
    return {"available": False, "reason": "landlock unavailable"}
  return {"available": True, "abi": int(rc)}
def restrict_writes(task_dir: str) -> dict:
  status = landlock_status()
  if not status["available"]:
    return {"applied": False, "fallback": status["reason"]}
  libc = ctypes.CDLL(None, use_errno=True)
  abi = int(status.get("abi") or 0)
  handled = (1 << 1) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7) | (1 << 8) | (1 << 12) | ((1 << 13) if abi >= 2 else 0) | ((1 << 14) if abi >= 3 else 0)
  attr = ctypes.c_uint64(handled)
  fd = libc.syscall(444, ctypes.byref(attr), ctypes.sizeof(attr), 0)
  if fd < 0:
    return {"applied": False, "fallback": "ruleset create failed"}
  try:
    path_fd = os.open(task_dir, os.O_PATH | os.O_CLOEXEC)
    try:
      buf = ctypes.create_string_buffer(struct.pack("=Qi", handled, path_fd))
      rc = libc.syscall(445, fd, 1, buf, 0)
    finally:
      os.close(path_fd)
    if rc != 0:
      return {"applied": False, "fallback": "add rule failed"}
    if libc.prctl(38, 1, 0, 0, 0) != 0:
      return {"applied": False, "fallback": "no_new_privs failed"}
    rc = libc.syscall(446, fd, 0)
  except OSError:
    return {"applied": False, "fallback": "open failed"}
  finally:
    os.close(fd)
  return {"applied": rc == 0, "fallback": "" if rc == 0 else "restrict failed", "task_dir": task_dir}
def guard_task_writes(task_dir: str, *, enabled: bool) -> dict:
  if not enabled:
    return {"enabled": False, "applied": False}
  status = landlock_status()
  if not status["available"]:
    return {"enabled": True, "applied": False, "fallback": status["reason"], "task_dir": task_dir}
  if os.environ.get("CHAOS_ENGINE_LANDLOCK_SELF") == "1":
    applied = restrict_writes(task_dir)
    return {"enabled": True, **applied}
  return {"enabled": True, "applied": False, "fallback": "delegate applies restrict_writes", "task_dir": task_dir, "abi": status.get("abi")}
