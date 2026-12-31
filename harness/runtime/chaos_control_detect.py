"""Auto-detect & route browser / native OS UI control through ChaosControl (#1489)."""
from __future__ import annotations
import contextlib
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv calls to chaos-control / python3 probe
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

CACHE_FILE = "chaos-control-detect.json"
DEFAULT_CACHE_TTL_S = 30.0
_ATSPI_PY_CACHE: dict[str, str] = {}
_DESKTOP_DEVICE_RE = re.compile(r"\[desktop\]\s+([A-Za-z0-9_.-]+)\s+\(([^)]+)\).*status=active", re.IGNORECASE)
_COOKIE_KEYS = frozenset({"export_cookies", "read_cookies", "storage_state_export", "dump_profile_db", "extract_session_cookies"})
_BYPASS_KEYS = frozenset({"solve_captcha", "bypass_turnstile", "bypass_2fa", "bypass_login", "automate_auth_wall"})


def _user_home() -> Path:
 try:
  from runtime.user_paths import home_dir
  return home_dir()
 except Exception:
  return Path("~").expanduser()


def _state_root() -> Path:
 try:
  from runtime.user_paths import state_dir
  return state_dir()
 except Exception:
  ov = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
  if ov:
   return Path(ov).expanduser()
  return Path(os.environ.get("XDG_STATE_HOME") or (_user_home() / ".local" / "state")).expanduser() / "chaos-engine"


def _atomic_write_text(path: Path, text: str) -> None:
 try:
  from runtime.atomic_io import atomic_write_text
  atomic_write_text(path, text, mode=0o600)
  return
 except Exception:
  pass
 path.parent.mkdir(parents=True, exist_ok=True)
 tmp: Path | None = None
 try:
  with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False, mode="w", encoding="utf-8") as fh:
   tmp = Path(fh.name)
   fh.write(text)
   fh.flush()
  os.replace(tmp, path)
  tmp = None
 finally:
  if tmp is not None:
   with contextlib.suppress(OSError):
    tmp.unlink()


def find_chaos_control_binary(*, environ: Mapping[str, str] | None = None, home: Path | None = None) -> str | None:
 """Locate chaos-control CLI on PATH or standard user install locations."""
 env = os.environ if environ is None else environ
 found = shutil.which("chaos-control", path=env.get("PATH"))
 if found:
  return found
 base = _user_home() if home is None else Path(home)
 names = ("chaos-control.exe", "chaos-control.cmd", "chaos-control") if os.name == "nt" else ("chaos-control",)
 for parent in (base / ".local" / "bin", base / ".local" / "share" / "chaos-control"):
  for nm in names:
   cand = parent / nm
   if cand.is_file() and (os.name == "nt" or os.access(cand, os.X_OK)):
    return str(cand)
 return None


def _is_ce_managed_python_dir(entry: str, *, environ: Mapping[str, str] | None = None) -> bool:
 env = os.environ if environ is None else environ
 norm = entry.replace("\\", "/").casefold().rstrip("/")
 if norm.endswith("/chaos-engine/bin") or "/chaos-engine/bin/" in norm or "/uv/python/" in norm:
  return True
 custom_dir = env.get("CHAOS_ENGINE_USER_DIR", "").strip()
 if custom_dir:
  c_bin = (Path(custom_dir).expanduser() / "bin").as_posix().casefold().rstrip("/")
  if norm == c_bin or norm.startswith(c_bin + "/"):
   return True
 return False


def _python_has_gi(py_bin: str, *, runner=None) -> bool:
 if runner is None and py_bin in _ATSPI_PY_CACHE:
  return bool(_ATSPI_PY_CACHE[py_bin])
 run = subprocess.run if runner is None else runner
 try:
  proc = run([py_bin, "-c", "import gi; gi.require_version('Atspi', '2.0')"], capture_output=True, text=True, timeout=2.0, check=False)
  ok = proc.returncode == 0
 except (OSError, subprocess.SubprocessError):
  ok = False
 if runner is None:
  _ATSPI_PY_CACHE[py_bin] = py_bin if ok else ""
 return ok


def resolve_atspi_python(*, path_env: str | None = None, chaos_control_home: Path | None = None, environ: Mapping[str, str] | None = None, runner=None) -> str:
 """Resolve a gi/Atspi-capable Python on Linux even when ChaosEngine's managed shim is first on PATH (CC-ROUTE-03)."""
 if sys.platform != "linux" and runner is None:
  return ""
 home = _user_home() if chaos_control_home is None else Path(chaos_control_home)
 candidates: list[str] = []
 for cand in (
 home / ".local" / "share" / "chaos-control" / ".venv" / "bin" / "python3",
 Path("/usr/bin/python3"),
 Path("/usr/local/bin/python3"),
 ):
  if cand.is_file() and os.access(cand, os.X_OK):
   candidates.append(str(cand))
 if path_env:
  for part in path_env.split(os.pathsep):
   if not part or _is_ce_managed_python_dir(part, environ=environ):
    continue
   cand = Path(part) / "python3"
   if cand.is_file() and os.access(cand, os.X_OK) and str(cand) not in candidates:
    candidates.append(str(cand))
 for py in candidates:
  if _python_has_gi(py, runner=runner):
   return py
 return ""


def build_chaos_control_env(base_env: Mapping[str, str] | None = None, *, chaos_control_home: Path | None = None, runner=None) -> dict[str, str]:
 """Build subprocess env for chaos-control ensuring ChaosEngine's managed Python shim never breaks gi.repository.Atspi."""
 env = dict(os.environ if base_env is None else base_env)
 raw_path = env.get("PATH", "")
 parts = [p for p in raw_path.split(os.pathsep) if p]
 non_ce = [p for p in parts if not _is_ce_managed_python_dir(p, environ=env)]
 ce_dirs = [p for p in parts if _is_ce_managed_python_dir(p, environ=env)]
 if sys.platform == "linux" or runner is not None:
  atspi_py = resolve_atspi_python(path_env=raw_path, chaos_control_home=chaos_control_home, environ=env, runner=runner)
  if atspi_py:
   env["CHAOS_CONTROL_ATSPI_PYTHON"] = atspi_py
   py_dir = str(Path(atspi_py).parent)
   if py_dir in non_ce:
    non_ce.remove(py_dir)
   non_ce.insert(0, py_dir)
 env["PATH"] = os.pathsep.join(non_ce + ce_dirs)
 return env


def _platform_name() -> str:
 if sys.platform.startswith("linux"):
  return "linux"
 if sys.platform == "darwin":
  return "macos"
 if os.name == "nt" or sys.platform.startswith("win"):
  return "windows"
 return sys.platform


def _parse_doctor_and_devices(doctor_doc: Mapping[str, Any] | None, devices_text: str) -> dict[str, Any]:
 active = False
 live_attach = False
 nickname = ""
 plat = _platform_name()
 if isinstance(doctor_doc, Mapping):
  readiness = doctor_doc.get("readiness")
  if isinstance(readiness, Mapping) and readiness.get("live_browser_attach_ready") is True:
   live_attach = True
  for chk in doctor_doc.get("checks") or ():
   if not isinstance(chk, Mapping):
    continue
   nm = str(chk.get("name") or "")
   if nm == "systemd_service" and chk.get("status") == "pass":
    active = True
   elif nm == "browser_and_shaft_readiness" and chk.get("live_browser_attach_ready") is True:
    live_attach = True
   elif nm == "spki_and_vault" and not nickname:
    m_v = re.search(r"desktop:([A-Za-z0-9_.-]+)", str(chk.get("detail") or ""))
    if m_v:
     nickname = m_v.group(1)
 m_dev = _DESKTOP_DEVICE_RE.search(devices_text or "")
 if m_dev:
  nickname = m_dev.group(1)
  plat = m_dev.group(2).strip().lower()
  active = True
 native_ready = bool(active and plat in {"linux", "windows", "macos"})
 preferred = "live_attach" if (active and live_attach) else ("native-os" if native_ready else "unavailable")
 return {
 "active": active,
 "desktop_nickname": nickname,
 "platform": plat,
 "live_attach_ready": bool(active and live_attach),
 "native_os_ready": native_ready,
 "preferred_mode": preferred,
 }


def detect_chaos_control(
 *,
 force_refresh: bool = False,
 cache_ttl_s: float = DEFAULT_CACHE_TTL_S,
 environ: Mapping[str, str] | None = None,
 home: Path | None = None,
 runner=None,
) -> dict[str, Any]:
 """Cached O(1) capability probe (<= 5 ms warm hit; zero overhead when absent)."""
 binary = find_chaos_control_binary(environ=environ, home=home)
 if not binary:
  return {
  "installed": False,
  "binaryPath": "",
  "active": False,
  "desktop_nickname": "",
  "platform": _platform_name(),
  "live_attach_ready": False,
  "native_os_ready": False,
  "preferred_mode": "unavailable",
  "python_for_atspi": "",
  "cached": False,
  }
 cache_path = _state_root() / CACHE_FILE
 now = time.time()
 if not force_refresh and cache_path.is_file():
  try:
   cached = json.loads(cache_path.read_text(encoding="utf-8"))
   if (
   isinstance(cached, dict)
   and cached.get("binaryPath") == binary
   and 0.0 <= (now - float(cached.get("checkedAt", 0.0))) <= cache_ttl_s
   ):
    out = dict(cached)
    out["cached"] = True
    return out
  except (OSError, ValueError, TypeError):
   pass

 run = subprocess.run if runner is None else runner
 cc_env = build_chaos_control_env(environ, chaos_control_home=home, runner=runner)
 doctor_doc: dict[str, Any] | None = None
 devices_text = ""
 try:
  p_doc = run([binary, "doctor", "--json"], capture_output=True, text=True, timeout=3.0, check=False, env=cc_env)
  if p_doc.stdout:
   loaded = json.loads(p_doc.stdout)
   if isinstance(loaded, dict):
    doctor_doc = loaded
 except (OSError, subprocess.SubprocessError, ValueError):
  pass
 try:
  p_dev = run([binary, "devices"], capture_output=True, text=True, timeout=2.0, check=False, env=cc_env)
  devices_text = p_dev.stdout or ""
 except (OSError, subprocess.SubprocessError):
  pass

 parsed = _parse_doctor_and_devices(doctor_doc, devices_text)
 result = {
 "schemaVersion": 1,
 "installed": True,
 "binaryPath": binary,
 **parsed,
 "python_for_atspi": cc_env.get("CHAOS_CONTROL_ATSPI_PYTHON", ""),
 "checkedAt": round(now, 3),
 "cached": False,
 }
 with contextlib.suppress(OSError):
  _atomic_write_text(cache_path, json.dumps(result, indent=2, sort_keys=True) + "\n")
 return result


def select_browser_route(
 capabilities: Mapping[str, Any],
 *,
 requires_user_auth: bool = True,
 explicit_isolated: bool = False,
 has_host_browser_mcp: bool = False,
) -> dict[str, Any]:
 """Enforce User-Profile-First 3-tier browser routing ladder (CC-ROUTE-02)."""
 if has_host_browser_mcp:
  return {"route": "host-browser-mcp", "profile": "host", "reason": "host-native browser MCP active"}
 if not capabilities.get("installed") or not capabilities.get("active"):
  return {"route": "unavailable", "profile": "none", "reason": "chaos-control not installed or desktop daemon inactive"}
 if explicit_isolated:
  return {"route": "isolated", "profile": "isolated", "mode": "isolated", "reason": "isolated browser explicitly requested"}
 if capabilities.get("live_attach_ready"):
  return {
  "route": "live_attach",
  "profile": "user-live",
  "mode": "live_attach",
  "tab_policy": "new_tab",
  "reason": "live_browser_attach_ready=true; attaching to user live profile",
  }
 if capabilities.get("native_os_ready"):
  return {
  "route": "native_os_live_profile",
  "profile": "user-live",
  "mode": "native-os",
  "reason": "live_attach unavailable; routing via ChaosControl native OS control on user live browser profile",
  }
 if requires_user_auth:
  return {
  "route": "unavailable",
  "profile": "none",
  "reason": "authenticated workflow refuses fallback to isolated unauthenticated profile",
  }
 return {"route": "isolated", "profile": "isolated", "mode": "isolated", "reason": "unauthenticated public workflow fallback"}


def _norm_path_for_prefix(raw: str) -> Path:
 resolved = Path(raw).expanduser().resolve(strict=False)
 if os.name == "nt":
  return Path(os.path.normcase(str(resolved)))
 return resolved


def validate_browser_action_policy(
 action: Mapping[str, Any],
 *,
 blocked_apps: Iterable[str] = (),
 protected_checkouts: Iterable[str] = (),
) -> dict[str, Any]:
 """Enforce ADR-003/ADR-005 single-approval, blocked_apps, zero cookie export, and auth/CAPTCHA stop laws (CC-ROUTE-05)."""
 violations: list[str] = []
 raw_op = str(action.get("op") or action.get("action") or "").strip().lower()
 op_norm = re.split(r"[.:/]", raw_op)[-1].replace("-", "_")
 if op_norm in _COOKIE_KEYS or any(action.get(k) is True for k in (*_COOKIE_KEYS, "read_profile_cookies")):
  violations.append("LIVE_PROFILE_COOKIE_EXPORT_FORBIDDEN")
 if op_norm in _BYPASS_KEYS or any(action.get(k) is True for k in (*_BYPASS_KEYS, "bypass_captcha")):
  violations.append("AUTH_OR_CAPTCHA_HANDOFF_REQUIRED")
 blocked = {str(a).strip().casefold() for a in blocked_apps if a and str(a).strip()}
 target_app = str(action.get("app") or action.get("target_app") or "").strip().casefold()
 if target_app and target_app in blocked:
  violations.append("BLOCKED_APP_FORBIDDEN")
 raw_path = str(action.get("target_path") or "").strip()
 if raw_path:
  try:
   target_resolved = _norm_path_for_prefix(raw_path)
  except OSError:
   target_resolved = None
  for prot in protected_checkouts:
   p_str = str(prot).strip()
   if not p_str or target_resolved is None:
    continue
   try:
    prot_resolved = _norm_path_for_prefix(p_str)
   except OSError:
    continue
   if target_resolved == prot_resolved or target_resolved.is_relative_to(prot_resolved):
    violations.append("PROTECTED_CHECKOUT_FORBIDDEN")
    break
 if action.get("mutating") is True and not str(action.get("approval_lease_id") or "").strip():
  violations.append("SINGLE_APPROVAL_LEASE_REQUIRED")
 deduped = list(dict.fromkeys(violations))
 return {"ok": len(deduped) == 0, "status": "ALLOW" if not deduped else "BLOCKED", "violations": deduped}


def session_hint(capabilities: Mapping[str, Any] | None) -> str:
 """Return compact SessionStart hint only when chaos-control is installed & active."""
 if not isinstance(capabilities, Mapping) or not (capabilities.get("installed") and capabilities.get("active")):
  return ""
 nick = str(capabilities.get("desktop_nickname") or "local").strip() or "local"
 mode = str(capabilities.get("preferred_mode") or "native-os").strip() or "native-os"
 return f"desktop-control: chaos-control({nick}, {mode})"
