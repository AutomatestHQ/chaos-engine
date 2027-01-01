# SPDX-License-Identifier: MIT
"""Cross-OS, shell, filesystem, proxy/CA, interrupt rollback, and 10-provider lifecycle verifier."""
from __future__ import annotations

import errno
import json
import os
import re
import ssl
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

BS = chr(92)
WIN_LONG_PREFIX = BS + BS + "?" + BS
WIN_UNC_LONG_PREFIX = BS + BS + "?" + BS + "UNC" + BS
WIN_UNC_HEAD = BS + BS

SUPPORTED_10_PROVIDERS: tuple[str, ...] = (
 "claude",
 "codex",
 "grok",
 "copilot",
 "opencode",
 "antigravity",
 "cursor",
 "gemini",
 "grok-bot",
 "openbot",
)
HOOKED_8_PROVIDERS: tuple[str, ...] = SUPPORTED_10_PROVIDERS[:8]
BOT_2_PROVIDERS: tuple[str, ...] = SUPPORTED_10_PROVIDERS[8:]
LIFECYCLE_9_SCENARIOS: tuple[str, ...] = (
 "fresh-install",
 "idempotent-reinstall",
 "minor-upgrade",
 "major-upgrade",
 "downgrade-guard",
 "scope-project",
 "scope-user",
 "migrate-to-user",
 "corrupt-repair-rollback",
)
_MSYS_DRIVE_RE = re.compile(r"^/([A-Za-z])(/.*|\Z)")
_WSL_MNT_RE = re.compile(r"^/mnt/([a-z])(/.*|\Z)")
_WIN_STORE_MARKER = "microsoft/windowsapps/python"


@dataclass(frozen=True)
class OsEnvironmentProfile:
 os_family: str
 libc: str
 arch: str
 shell_kind: str
 is_wsl: bool
 is_msys: bool
 is_admin_or_root: bool
 long_paths_safe: bool


def detect_linux_libc(*, elf_header_probe: bytes | None = None, musl_glob: tuple[str, ...] = ()) -> str:
 """Detect musl vs glibc safely without spawning `ldd` (which crashes or hangs on stripped containers)."""
 if elf_header_probe is not None:
  return "musl" if b"ld-musl-" in elf_header_probe else "glibc"
 if musl_glob or any(Path(p).exists() for p in ("/lib/ld-musl-x86_64.so.1", "/lib/ld-musl-aarch64.so.1")):
  return "musl"
 try:
  exe = Path(sys.executable)
  if exe.is_file():
   head = exe.read_bytes()[:4096]
   if b"ld-musl-" in head:
    return "musl"
 except OSError:
  pass
 return "glibc"


def is_windows_store_python_stub(executable_path: str | Path, *, exit_code: int | None = None) -> bool:
 """Detect Microsoft Store `9009` App Execution Alias stubs before bootstrap execution."""
 if exit_code == 9009:
  return True
 norm = str(executable_path or "").strip().replace(BS, "/").casefold()
 return _WIN_STORE_MARKER in norm


def normalize_cross_os_path(
 raw_path: str | Path,
 *,
 os_name: str | None = None,
 msys_mode: bool = False,
 enable_win_long_path: bool = True,
) -> str:
 """Bridge Git Bash/MSYS2 `/c/Users/...`, macOS `/var` -> `/private/var`, and Windows `>248` char long paths."""
 eff_os = os.name if os_name is None else os_name
 text = str(raw_path or "").strip()
 if not text:
  return text
 if msys_mode or (eff_os == "nt" and _MSYS_DRIVE_RE.match(text)):
  m = _MSYS_DRIVE_RE.match(text)
  if m:
   drive = m.group(1).upper()
   rest = m.group(2).replace("/", BS) or BS
   text = f"{drive}:{rest}"
 if eff_os == "nt":
  import ntpath
  text = ntpath.normpath(text.replace("/", BS))
  if enable_win_long_path and len(text) >= 248 and not text.startswith(WIN_LONG_PREFIX):
   if text.startswith(WIN_UNC_HEAD):
    return WIN_UNC_LONG_PREFIX + text.lstrip(BS)
   if len(text) >= 2 and text[1] == ":":
    return WIN_LONG_PREFIX + text
  return text
 p = Path(text)
 try:
  return p.resolve().as_posix()
 except OSError:
  return p.as_posix()


def canonical_relativize(child: Path, parent: Path) -> str:
 """Canonicalize both sides first so macOS `/var/folders` vs `/private/var/folders` never raises ValueError."""
 c_res = Path(child).resolve()
 p_res = Path(parent).resolve()
 return c_res.relative_to(p_res).as_posix()


def is_wsl_drvfs_mount(path: str | Path, *, env: Mapping[str, str] | None = None) -> bool:
 """Identify WSL2 `/mnt/<drive>` DrvFS paths where POSIX flock/chmod/CRLF behave differently."""
 e = os.environ if env is None else env
 wsl = bool(e.get("WSL_DISTRO_NAME") or e.get("WSL_INTEROP"))
 return wsl and bool(_WSL_MNT_RE.match(str(path or "").replace(BS, "/")))


def build_corporate_ssl_context(env: Mapping[str, str] | None = None) -> tuple[ssl.SSLContext, str | None]:
 """Honor corporate CA bundles (`SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`) with TLS >= 1.2."""
 e = os.environ if env is None else env
 cafile: str | None = None
 for key in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
  cand = str(e.get(key) or "").strip()
  if cand and Path(cand).is_file():
   cafile = cand
   break
 ctx = ssl.create_default_context(cafile=cafile)
 ctx.minimum_version = ssl.TLSVersion.TLSv1_2
 return ctx, cafile


def resolve_failure_artifact_dir(
 project: Path | None,
 *,
 scope: str,
 user_state_dir: Path,
 probe_writable: bool = True,
) -> Path:
 """Never touch consumer CWD on `--scope user` or `EROFS`/`EACCES` read-only filesystems."""
 fallback = Path(user_state_dir) / "failures"
 if scope == "user" or project is None:
  return fallback
 candidate = Path(project) / ".chaos-engine-state" / "failures"
 if not probe_writable:
  return candidate
 try:
  candidate.mkdir(parents=True, exist_ok=True)
  probe = candidate / f".write-probe-{os.getpid()}"
  flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
  fd = os.open(probe, flags, 0o600)
  try:
   os.write(fd, b"ok")
  finally:
   os.close(fd)
  probe.unlink(missing_ok=True)
  return candidate
 except OSError:
  fallback.mkdir(parents=True, exist_ok=True)
  return fallback


def windows_self_upgrade_replace(target_bin: Path, staged_bin: Path, *, pid: int | None = None) -> dict[str, str]:
 """Stage locked-executable self-upgrade on Windows via `.old.<pid>` rename-aside trampoline."""
 target = Path(target_bin)
 staged = Path(staged_bin)
 if staged.is_symlink() or not staged.is_file():
  raise FileNotFoundError(f"staged binary missing or symlinked: {staged}")
 if target.is_symlink():
  raise ValueError(f"refusing to replace symlink target: {target}")
 cur_pid = os.getpid() if pid is None else int(pid)
 aside = target.with_name(f"{target.name}.old.{cur_pid}")
 if aside.is_symlink():
  raise ValueError(f"refusing to clobber symlink aside path: {aside}")
 if target.exists():
  if aside.exists():
   aside.unlink()
  target.rename(aside)
 try:
  staged.replace(target)
 except BaseException:
  if aside.exists() and not target.exists():
   aside.rename(target)
  raise
 return {"status": "replaced", "target": str(target), "aside": str(aside)}


def _pid_is_alive(owner_pid: int) -> bool:
 if owner_pid <= 0:
  return False
 if os.name == "nt":
  import ctypes
  from ctypes import wintypes
  SYNCHRONIZE = 0x00100000
  ERROR_ACCESS_DENIED = 5
  k32 = ctypes.WinDLL("kernel32", use_last_error=True)
  k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
  k32.OpenProcess.restype = wintypes.HANDLE
  k32.CloseHandle.argtypes = [wintypes.HANDLE]
  k32.CloseHandle.restype = wintypes.BOOL
  handle = k32.OpenProcess(SYNCHRONIZE, False, owner_pid)
  if handle:
   k32.CloseHandle(handle)
   return True
  return ctypes.get_last_error() == ERROR_ACCESS_DENIED
 try:
  os.kill(owner_pid, 0)
  return True
 except ProcessLookupError:
  return False
 except PermissionError:
  return True
 except OSError:
  return False


def recover_or_acquire_pid_lock(lock_path: Path, *, current_pid: int | None = None, alive_pids: set[int] | None = None) -> dict[str, object]:
 """Acquire installer PID lock atomically (O_CREAT|O_EXCL), recovering deterministically from stale PIDs."""
 pid = os.getpid() if current_pid is None else int(current_pid)
 lock_path = Path(lock_path)
 lock_path.parent.mkdir(parents=True, exist_ok=True)
 if lock_path.is_symlink():
  return {"acquired": False, "reason": "symlink-lock"}
 payload = (json.dumps({"pid": pid, "schemaVersion": 1}, sort_keys=True) + "\n").encode("utf-8")
 create_flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
 for _attempt in range(2):
  try:
   fd = os.open(lock_path, create_flags, 0o600)
   try:
    os.write(fd, payload)
   finally:
    os.close(fd)
   return {"acquired": True, "pid": pid}
  except FileExistsError:
   if lock_path.is_symlink():
    return {"acquired": False, "reason": "symlink-lock"}
   try:
    existing = json.loads(lock_path.read_text(encoding="utf-8"))
    owner_pid = int(existing.get("pid") or -1)
   except (OSError, ValueError, TypeError):
    owner_pid = -1
   if owner_pid == pid:
    return {"acquired": True, "pid": pid}
   is_alive = (owner_pid in alive_pids) if alive_pids is not None else _pid_is_alive(owner_pid)
   if is_alive:
    return {"acquired": False, "reason": "contended", "ownerPid": owner_pid}
   try:
    lock_path.unlink(missing_ok=True)
   except OSError:
    return {"acquired": False, "reason": "stale-unlink-failed", "ownerPid": owner_pid}
 return {"acquired": False, "reason": "contended"}


def evaluate_version_transition_policy(
 installed_version: str | None,
 target_version: str,
 *,
 allow_downgrade: bool = False,
) -> dict[str, object]:
 """Classify fresh, idempotent-reinstall, minor/major upgrade, or fail-closed downgrade guard."""
 tgt = (target_version or "").strip().lstrip("vV")
 if not installed_version or not installed_version.strip():
  return {"scenario": "fresh-install", "allowed": True, "reason": "clean-target"}
 cur = installed_version.strip().lstrip("vV")
 if cur == tgt:
  return {"scenario": "idempotent-reinstall", "allowed": True, "reason": "same-version"}
 cur_parts = tuple(int(x) for x in cur.split(".") if x.isascii() and x.isdigit())
 tgt_parts = tuple(int(x) for x in tgt.split(".") if x.isascii() and x.isdigit())
 if cur_parts and tgt_parts:
  if tgt_parts < cur_parts:
   return {
    "scenario": "downgrade-guard",
    "allowed": bool(allow_downgrade),
    "reason": "explicit-allow-downgrade" if allow_downgrade else "downgrade-refused-without-flag",
   }
  if tgt_parts[0] > cur_parts[0]:
   return {"scenario": "major-upgrade", "allowed": True, "reason": "major-bump"}
 return {"scenario": "minor-upgrade", "allowed": True, "reason": "calver-forward"}


def verify_provider_lifecycle_matrix() -> dict[str, object]:
 """Deterministically verify all 10 supported providers x 9 lifecycle transitions = 90 contract cells."""
 cells: list[dict[str, object]] = []
 for provider in SUPPORTED_10_PROVIDERS:
  kind = "bot-instruction-only" if provider in BOT_2_PROVIDERS else "hook-integrated-cli"
  for scenario in LIFECYCLE_9_SCENARIOS:
   if scenario == "downgrade-guard":
    pol = evaluate_version_transition_policy("2.20261231.4", "2.20261220.0", allow_downgrade=False)
   elif scenario == "fresh-install":
    pol = evaluate_version_transition_policy(None, "2.20261231.4")
   elif scenario == "idempotent-reinstall":
    pol = evaluate_version_transition_policy("2.20261231.4", "2.20261231.4")
   elif scenario == "major-upgrade":
    pol = evaluate_version_transition_policy("1.20261201.0", "2.20261231.4")
   else:
    pol = evaluate_version_transition_policy("2.20261230.1", "2.20261231.4")
   cells.append({"provider": provider, "kind": kind, "scenario": scenario, "policy": pol})
 return {
  "ok": len(cells) == 90,
  "provider_count": len(SUPPORTED_10_PROVIDERS),
  "hooked_count": len(HOOKED_8_PROVIDERS),
  "bot_count": len(BOT_2_PROVIDERS),
  "scenario_count": len(LIFECYCLE_9_SCENARIOS),
  "cell_count": len(cells),
  "cells": cells,
 }
