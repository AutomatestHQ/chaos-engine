"""Zero-touch default-on self-healing engine across installer, first-run & first-prompt (#1488)."""
from __future__ import annotations
import contextlib
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

KNOWN_PROJECTS_FILE = "known-projects.json"
SELF_HEAL_STAMP_FILE = "self-heal-stamp.json"
HEAL_HANDOFF_FILE = "repo-heal-handoff.md"
_WARM_MEMO: dict[tuple[str, str, str], float] = {}
_FAST_WARM: dict[str, tuple[tuple[int, int], tuple[int, int], str, str, str, tuple[int, int] | None]] = {}
_PROMPT_STOPWORDS = frozenset({"test", "tests", "app", "api", "docs", "doc", "code", "repo", "main", "work", "home", "src", "bin", "lib", "core", "web", "dev", "prod", "build", "check", "fix", "run", "edit", "read", "write", "file", "files", "data", "state", "config", "help", "plan", "list", "show", "pull", "push"})
_PATH_RE = re.compile(r"(?:(?<=[\s'\"(\[])|^)(~/(?:[^\s'\"`<>|;,)]+)|/(?:[^\s'\"`<>|;,)]+)|[A-Za-z]:\\(?:[^\s'\"`<>|;,)]+))")
_SLUG_RE = re.compile(r"\b([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\b")
_WORD_RE = re.compile(r"\b([A-Za-z0-9][A-Za-z0-9_.-]{1,63})\b")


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
  base = Path(os.environ.get("XDG_STATE_HOME") or (_user_home() / ".local" / "state")).expanduser()
  return base / "chaos-engine"


def _data_root() -> Path:
 try:
  from runtime.user_paths import data_dir
  return data_dir()
 except Exception:
  base = Path(os.environ.get("XDG_DATA_HOME") or (_user_home() / ".local" / "share")).expanduser()
  return base / "chaos-engine"


def _workspace_state_dir(project: Path) -> Path:
 try:
  from runtime.user_paths import workspace_state_dir
  return workspace_state_dir(project, user_state_root=_state_root())
 except Exception:
  slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", project.name)[:32] or "repo"
  h = hashlib.sha256(str(project.resolve()).encode("utf-8")).hexdigest()[:12]
  return _state_root() / "workspaces" / f"{slug}-{h}"


def _atomic_write_text(path: Path, text: str) -> None:
 try:
  from runtime.atomic_io import atomic_write_text
  atomic_write_text(path, text, mode=0o600)
  return
 except Exception:
  pass
 path.parent.mkdir(parents=True, exist_ok=True)
 import tempfile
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


@contextlib.contextmanager
def _advisory_lock(lock_path: Path):
 try:
  from runtime.atomic_io import file_lock
 except ImportError:
  yield
  return
 with file_lock(lock_path, timeout=30.0):
  yield


def _parse_bool_env(val: str | None) -> bool | None:
 raw = str(val or "").strip().casefold()
 if not raw:
  return None
 if raw in {"0", "false", "no", "off"}:
  return False
 if raw in {"1", "true", "yes", "on"}:
  return True
 return None


def _read_toml_self_heal_auto(path: Path) -> bool | None:
 if not path.is_file() or path.is_symlink():
  return None
 with contextlib.suppress(OSError, ValueError):
  import tomllib
  doc = tomllib.loads(path.read_text(encoding="utf-8"))
  if isinstance(doc, dict):
   sh = doc.get("self_heal")
   if isinstance(sh, dict) and isinstance(sh.get("auto"), bool):
    return sh["auto"]
 return None


def _user_config_dir(env: Mapping[str, str]) -> Path:
 ov = str(env.get("CHAOS_ENGINE_CONFIG_HOME") or "").strip()
 if ov:
  return Path(ov).expanduser()
 xdg = str(env.get("XDG_CONFIG_HOME") or "").strip()
 if xdg:
  return Path(xdg).expanduser() / "chaos-engine"
 return _user_home() / ".config" / "chaos-engine"


def auto_self_heal_enabled(project: Path | None = None, *, environ: Mapping[str, str] | None = None) -> bool:
 """Default-ON unless explicitly disabled via env or layered config (#1488)."""
 env = os.environ if environ is None else environ
 env_flag = _parse_bool_env(env.get("CHAOS_ENGINE_AUTO_SELF_HEAL"))
 if env_flag is not None:
  return env_flag
 if project is not None:
  proj_val = _read_toml_self_heal_auto(Path(project) / ".chaos-engine.toml")
  if proj_val is not None:
   return proj_val
 cfg_dir = _user_config_dir(env)
 user_toml = _read_toml_self_heal_auto(cfg_dir / "config.toml")
 if user_toml is not None:
  return user_toml
 with contextlib.suppress(OSError, ValueError):
  cfg_json = cfg_dir / "config.json"
  if cfg_json.is_file() and not cfg_json.is_symlink():
   doc = json.loads(cfg_json.read_text(encoding="utf-8"))
   if isinstance(doc, dict):
    sh = doc.get("self_heal")
    if isinstance(sh, dict) and isinstance(sh.get("auto"), bool):
     return sh["auto"]
    if isinstance(doc.get("self_heal.auto"), bool):
     return doc["self_heal.auto"]
 return True


def _is_protected_checkout(root: Path) -> bool:
 raw = os.environ.get("CHAOS_ENGINE_PROTECTED_CHECKOUTS", "").strip()
 if not raw:
  return False
 try:
  resolved = root.resolve()
 except OSError:
  return False
 for item in raw.split(os.pathsep):
  cand = item.strip()
  if not cand:
   continue
  try:
   prot = Path(cand).expanduser().resolve()
  except OSError:
   continue
  if resolved == prot or prot in resolved.parents:
   return True
 return False


def resolve_git_common_dir(path: Path) -> tuple[Path, Path] | None:
 """Pure-Python O(1) resolution of (worktree_root, git_common_dir) with zero subprocesses."""
 try:
  cur = Path(path).expanduser().resolve()
 except OSError:
  return None
 if cur.is_file():
  cur = cur.parent
 for cand in (cur, *cur.parents):
  marker = cand / ".git"
  if marker.is_dir():
   return cand, marker.resolve()
  if marker.is_file():
   try:
    line = marker.read_text(encoding="utf-8").splitlines()[0].strip()
   except (OSError, IndexError):
    return None
   if not line.startswith("gitdir:"):
    return None
   raw_gd = line.split(":", 1)[1].strip()
   gd = (cand / raw_gd).resolve() if not Path(raw_gd).is_absolute() else Path(raw_gd).resolve()
   cd_file = gd / "commondir"
   if cd_file.is_file():
    try:
     rel_cd = cd_file.read_text(encoding="utf-8").strip()
     common = (gd / rel_cd).resolve() if not Path(rel_cd).is_absolute() else Path(rel_cd).resolve()
     return cand, common
    except OSError:
     return None
   return cand, gd
 return None


def _git_config_has_hooks_path(common_dir: Path, expected_hooks: Path) -> bool:
 cfg = common_dir / "config"
 if not cfg.is_file():
  return False
 try:
  text = cfg.read_text(encoding="utf-8", errors="ignore")
 except OSError:
  return False
 exp_resolved = expected_hooks.resolve()
 exp_norm = str(exp_resolved).replace("\\", "/")
 base_dir = common_dir.parent if common_dir.name == ".git" else common_dir
 in_core = False
 for line in text.splitlines():
  s = line.strip()
  if s.startswith("["):
   in_core = s.casefold() == "[core]"
   continue
  if not in_core or "=" not in s:
   continue
  key, _, val = s.partition("=")
  if key.strip().casefold() != "hookspath":
   continue
  raw = val.strip()
  if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {"\"", "'"}:
   raw = raw[1:-1].replace("\\\\", "\\")
  got = raw.replace("\\", "/")
  if got == exp_norm:
   return True
  with contextlib.suppress(OSError):
   cand = Path(raw)
   if not cand.is_absolute():
    cand = base_dir / cand
   if cand.resolve() == exp_resolved:
    return True
 return False


def _active_commit_and_payload(commit: str = "", payload_root: Path | None = None) -> tuple[str, Path | None]:
 if payload_root is not None:
  p = Path(payload_root)
  c = commit or p.name
  return c, p if p.is_dir() else None
 env_p = os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip()
 if env_p:
  p = Path(env_p)
  if p.is_dir():
   return commit or p.name, p
 try:
  from runtime.user_layer import active_user_payload
  p = active_user_payload(_data_root())
  if p is not None and p.is_dir():
   return commit or p.name, p
 except Exception:
  pass
 # Fallback to current runtime tree
 here = Path(__file__).resolve().parents[1]
 return commit or "source", here


def _canonical_guard_source(project: Path, payload_root: Path | None) -> tuple[Path | None, str]:
 """Return (secret_guard_path, scope). Project-pin .chaos-engine/ ALWAYS wins."""
 pin = project / ".chaos-engine"
 if pin.is_dir():
  for cand in (pin / "runtime" / "secret_guard.py", pin / "harness" / "runtime" / "secret_guard.py"):
   if cand.is_file():
    return cand, "project"
  return None, "project"
 if payload_root is not None:
  for cand in (payload_root / "runtime" / "secret_guard.py", payload_root / "harness" / "runtime" / "secret_guard.py"):
   if cand.is_file():
    return cand, "user"
 fallback = Path(__file__).resolve().with_name("secret_guard.py")
 return (fallback if fallback.is_file() else None), "user"


def known_projects_path() -> Path:
 return _state_root() / KNOWN_PROJECTS_FILE


def load_known_projects() -> dict[str, dict[str, Any]]:
 p = known_projects_path()
 if not p.is_file() or p.is_symlink():
  return {}
 try:
  doc = json.loads(p.read_text(encoding="utf-8"))
 except (OSError, ValueError):
  return {}
 projs = doc.get("projects") if isinstance(doc, dict) else None
 return {str(k): dict(v) for k, v in projs.items() if isinstance(v, dict)} if isinstance(projs, dict) else {}


def register_known_project(
 project_root: Path,
 common_dir: Path,
 *,
 scope: str,
 commit: str = "",
 status: str = "seen",
 manifest_sha256: str = "",
) -> dict[str, Any]:
 kp_path = known_projects_path()
 common_str = str(common_dir.resolve())
 now = round(time.time(), 3)
 with _advisory_lock(kp_path.with_suffix(".lock")):
  projects = load_known_projects()
  prev = projects.get(common_str) or {}
  entry = {
  "projectRoot": str(project_root.resolve()),
  "gitCommonDir": common_str,
  "scope": scope,
  "lastSeenAt": now,
  "lastHealedCommit": commit or str(prev.get("lastHealedCommit") or ""),
  "lastStatus": status,
  "hooksManifestSha256": manifest_sha256 or str(prev.get("hooksManifestSha256") or ""),
  }
  projects[common_str] = entry
  _atomic_write_text(kp_path, json.dumps({"schemaVersion": 1, "projects": projects}, indent=2, sort_keys=True) + "\n")
 return entry


def _append_handoff(project: Path, reason: str) -> None:
 hp = _state_root() / HEAL_HANDOFF_FILE
 line = f"- `{project}`: {reason} (fix: `chaos-engine self-heal --project \"{project}\"`)\n"
 with _advisory_lock(hp.with_suffix(".lock")):
  existing = hp.read_text(encoding="utf-8") if hp.is_file() else "# ChaosEngine Self-Heal Handoff\n\n"
  if line not in existing:
   _atomic_write_text(hp, existing + line)


def _clear_handoff(project: Path) -> None:
 hp = _state_root() / HEAL_HANDOFF_FILE
 if not hp.is_file():
  return
 prefix = f"- `{project}`:"
 with _advisory_lock(hp.with_suffix(".lock")):
  if not hp.is_file():
   return
  lines = hp.read_text(encoding="utf-8").splitlines(keepends=True)
  kept = [ln for ln in lines if not ln.startswith(prefix)]
  if len(kept) != len(lines):
   _atomic_write_text(hp, "".join(kept))


def _stamp_path(common_dir: Path) -> Path:
 return _workspace_state_dir(common_dir.parent if common_dir.name == ".git" else common_dir) / SELF_HEAL_STAMP_FILE


def _read_stamp(common_dir: Path) -> dict[str, Any]:
 sp = _stamp_path(common_dir)
 if not sp.is_file():
  return {}
 try:
  doc = json.loads(sp.read_text(encoding="utf-8"))
  return doc if isinstance(doc, dict) else {}
 except (OSError, ValueError):
  return {}


def _write_stamp(common_dir: Path, doc: dict[str, Any]) -> None:
 with contextlib.suppress(OSError):
  _atomic_write_text(_stamp_path(common_dir), json.dumps(doc, indent=2, sort_keys=True) + "\n")


def _manifest_sha_on_disk(common_dir: Path) -> str:
 mf = common_dir / "chaos-engine-hooks" / "hooks-manifest.json"
 if not mf.is_file():
  return ""
 try:
  return hashlib.sha256(mf.read_bytes()).hexdigest()
 except OSError:
  return ""


def _read_manifest_commit(common_dir: Path) -> str:
 mf = common_dir / "chaos-engine-hooks" / "hooks-manifest.json"
 if not mf.is_file():
  return ""
 try:
  doc = json.loads(mf.read_text(encoding="utf-8"))
  return str(doc.get("commit") or "") if isinstance(doc, dict) else ""
 except (OSError, ValueError):
  return ""


def _canonical_py_digest(guard_source: Path) -> str:
 h = hashlib.sha256()
 for name in ("secret_guard.py", "git_hooks.py", "commit_identity.py"):
  fp = guard_source.parent / name
  if fp.is_file():
   h.update(name.encode("utf-8"))
   h.update(b"\x00")
   h.update(fp.read_bytes())
 return h.hexdigest()[:16]


def _stat_sig(path: Path) -> tuple[int, int] | None:
 try:
  st = path.stat()
  return (int(st.st_mtime_ns), int(st.st_size))
 except OSError:
  return None


def ensure_project_healed(
 project: Path,
 *,
 trigger: str = "session-start",
 commit: str = "",
 payload_root: Path | None = None,
 auto_enabled: bool | None = None,
 force: bool = False,
) -> dict[str, Any]:
 """Fast, idempotent, zero-tracked-diff project self-heal (#1488)."""
 if auto_enabled is False:
  return {"status": "skipped-disabled", "trigger": trigger, "project": str(project)}
 if auto_enabled is None and _parse_bool_env(os.environ.get("CHAOS_ENGINE_AUTO_SELF_HEAL")) is False:
  return {"status": "skipped-disabled", "trigger": trigger, "project": str(project)}
 resolved_git = resolve_git_common_dir(project)
 if resolved_git is None:
  return {"status": "skipped-non-git", "trigger": trigger, "project": str(project)}
 proj_root, common_dir = resolved_git
 common_str = str(common_dir)
 enabled = auto_self_heal_enabled(proj_root) if auto_enabled is None else bool(auto_enabled)
 if not enabled:
  return {"status": "skipped-disabled", "trigger": trigger, "project": str(proj_root)}
 if _is_protected_checkout(proj_root):
  return {"status": "skipped-protected", "trigger": trigger, "project": str(proj_root), "gitCommonDir": common_str}
 cur_payload_env = os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "")
 cur_receipt_sig = _stat_sig(_data_root() / "user-receipt.json")
 if not force and not commit and payload_root is None:
  fast = _FAST_WARM.get(common_str)
  if fast is not None:
   mf_sig = _stat_sig(common_dir / "chaos-engine-hooks" / "hooks-manifest.json")
   cfg_sig = _stat_sig(common_dir / "config")
   if mf_sig is not None and cfg_sig is not None and fast[0] == mf_sig and fast[1] == cfg_sig and fast[4] == cur_payload_env and fast[5] == cur_receipt_sig:
    return {"status": "clean", "warm": True, "trigger": trigger, "scope": fast[2], "project": str(proj_root), "gitCommonDir": common_str}
 active_commit, eff_payload = _active_commit_and_payload(commit, payload_root)
 guard_source, scope = _canonical_guard_source(proj_root, eff_payload)
 if guard_source is None:
  register_known_project(proj_root, common_dir, scope=scope, commit=active_commit, status="skipped-no-guard")
  return {"status": "skipped-no-guard", "trigger": trigger, "scope": scope, "project": str(proj_root)}

 effective_commit = f"project:{_canonical_py_digest(guard_source)}" if scope == "project" else f"{active_commit}:{_canonical_py_digest(guard_source)}"
 hooks_dir = (common_dir / "chaos-engine-hooks").resolve()
 disk_msha = _manifest_sha_on_disk(common_dir)
 memo_id = (common_str, effective_commit, disk_msha)

 # Ultra-fast O(1) warm hit path (<= 1 ms, zero subprocesses)
 if not force and disk_msha and _git_config_has_hooks_path(common_dir, hooks_dir):
  if memo_id in _WARM_MEMO:
   mf_sig = _stat_sig(hooks_dir / "hooks-manifest.json")
   cfg_sig = _stat_sig(common_dir / "config")
   if mf_sig and cfg_sig:
    _FAST_WARM[common_str] = (mf_sig, cfg_sig, scope, effective_commit, cur_payload_env, cur_receipt_sig)
   return {"status": "clean", "warm": True, "trigger": trigger, "scope": scope, "project": str(proj_root), "gitCommonDir": common_str}
  stamp = _read_stamp(common_dir)
  if (
  stamp.get("gitCommonDir") == common_str
  and stamp.get("activeCommit") == effective_commit
  and stamp.get("hooksManifestSha256") == disk_msha
  and stamp.get("status") in {"clean", "healed"}
  ):
   _WARM_MEMO[memo_id] = time.time()
   mf_sig = _stat_sig(hooks_dir / "hooks-manifest.json")
   cfg_sig = _stat_sig(common_dir / "config")
   if mf_sig and cfg_sig:
    _FAST_WARM[common_str] = (mf_sig, cfg_sig, scope, effective_commit, cur_payload_env, cur_receipt_sig)
   return {"status": "clean", "warm": True, "trigger": trigger, "scope": scope, "project": str(proj_root), "gitCommonDir": common_str}

 # Cold or drifted path: verify health & repair deterministically
 try:
  from runtime import git_hooks, user_overlay
  h_status, h_reason = git_hooks.guard_health(proj_root, canonical_dir=guard_source.parent)
  need_install = force or h_status != "pass" or h_reason == "not installed" or (scope == "user" and _read_manifest_commit(common_dir) != effective_commit)
  healed_actions: list[str] = []
  manifest_sha = disk_msha
  if need_install:
   hook_res = git_hooks.install_secret_guard(proj_root, guard_source, commit=effective_commit)
   st = str(hook_res.get("status") or "")
   if st == "skipped":
    register_known_project(proj_root, common_dir, scope=scope, commit=effective_commit, status="skipped")
    return {"status": "skipped", "reason": "hook install skipped", "trigger": trigger, "scope": scope, "project": str(proj_root)}
   if st != "installed":
    _append_handoff(proj_root, "hook install failed")
    register_known_project(proj_root, common_dir, scope=scope, commit=effective_commit, status="failed")
    return {"status": "failed", "reason": "hook install failed", "trigger": trigger, "scope": scope, "project": str(proj_root)}
   manifest_sha = _manifest_sha_on_disk(common_dir)
   healed_actions.append("git-hooks")
  if scope == "user":
   # HEAL-05: write local excludes ONLY to <git-common-dir>/info/exclude, never tracked .gitignore
   with git_hooks._repo_hook_lock(common_dir):
    user_overlay.apply_ignore(proj_root, user_scope_only=True)
  _clear_handoff(proj_root)
  status_out = "healed" if healed_actions else "clean"
  _write_stamp(common_dir, {
  "schemaVersion": 1,
  "gitCommonDir": common_str,
  "projectRoot": str(proj_root),
  "scope": scope,
  "activeCommit": effective_commit,
  "hooksManifestSha256": manifest_sha,
  "status": status_out,
  "trigger": trigger,
  "checkedAt": round(time.time(), 3),
  })
  if manifest_sha:
   _WARM_MEMO[(common_str, effective_commit, manifest_sha)] = time.time()
   mf_sig = _stat_sig(hooks_dir / "hooks-manifest.json")
   cfg_sig = _stat_sig(common_dir / "config")
   if mf_sig and cfg_sig:
    _FAST_WARM[common_str] = (mf_sig, cfg_sig, scope, effective_commit, cur_payload_env, cur_receipt_sig)
  register_known_project(proj_root, common_dir, scope=scope, commit=effective_commit, status=status_out, manifest_sha256=manifest_sha)
  return {
  "status": status_out,
  "warm": False,
  "trigger": trigger,
  "scope": scope,
  "project": str(proj_root),
  "gitCommonDir": common_str,
  "healed": healed_actions,
  "manifestSha256": manifest_sha,
  }
 except Exception as exc:
  err_name = type(exc).__name__
  with contextlib.suppress(Exception):
   _append_handoff(proj_root, err_name)
   register_known_project(proj_root, common_dir, scope=scope, commit=effective_commit, status="failed")
  return {"status": "failed", "reason": err_name, "trigger": trigger, "scope": scope, "project": str(proj_root)}


def sweep_known_projects(
 *,
 commit: str = "",
 payload_root: Path | None = None,
 current_project: Path | None = None,
 max_workers: int = 4,
 auto_enabled: bool | None = None,
 trigger: str = "user-install",
) -> dict[str, Any]:
 """Refresh all known non-protected repos + current repo in parallel (#1488 Trigger A)."""
 enabled = auto_self_heal_enabled(current_project) if auto_enabled is None else bool(auto_enabled)
 if not enabled:
  return {"status": "skipped-disabled", "healed": 0, "clean": 0, "skipped": 0, "failed": 0, "pruned": 0, "results": [], "summaryLine": ""}
 active_commit, eff_payload = _active_commit_and_payload(commit, payload_root)
 targets: dict[str, Path] = {}
 pruned: list[str] = []

 kp_path = known_projects_path()
 with _advisory_lock(kp_path.with_suffix(".lock")):
  known = load_known_projects()
  alive: dict[str, dict[str, Any]] = {}
  for cdir_str, entry in known.items():
   cdir = Path(cdir_str)
   proot = Path(str(entry.get("projectRoot") or ""))
   if cdir.is_dir() and proot.is_dir():
    alive[cdir_str] = entry
    targets[cdir_str] = proot
   else:
    pruned.append(cdir_str)
  if pruned:
   _atomic_write_text(kp_path, json.dumps({"schemaVersion": 1, "projects": alive}, indent=2, sort_keys=True) + "\n")

 if current_project is not None:
  resolved = resolve_git_common_dir(current_project)
  if resolved is not None:
   proot, cdir = resolved
   targets[str(cdir)] = proot

 results: list[dict[str, Any]] = []
 target_list = list(targets.values())
 if len(target_list) <= 1 or max_workers <= 1:
  for proj in target_list:
   results.append(ensure_project_healed(proj, trigger=trigger, commit=active_commit, payload_root=eff_payload, auto_enabled=None))
 else:
  import concurrent.futures
  workers = min(max(1, int(max_workers)), len(target_list))
  with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
   futs = [pool.submit(ensure_project_healed, proj, trigger=trigger, commit=active_commit, payload_root=eff_payload, auto_enabled=None) for proj in target_list]
   for fut in futs:
    results.append(fut.result())

 healed_n = sum(1 for r in results if r.get("status") == "healed")
 clean_n = sum(1 for r in results if r.get("status") == "clean")
 skipped_n = sum(1 for r in results if str(r.get("status") or "").startswith("skipped"))
 failed_n = sum(1 for r in results if r.get("status") == "failed")
 total_n = len(results)
 tail = f"; {failed_n} need attention -> {HEAL_HANDOFF_FILE}" if failed_n else ""
 summary = f"Self-healed {healed_n}/{total_n} known repos ({clean_n} clean, {skipped_n} skipped{tail})"
 return {
 "status": "attention" if failed_n else ("healed" if healed_n else "clean"),
 "healed": healed_n,
 "clean": clean_n,
 "skipped": skipped_n,
 "failed": failed_n,
 "pruned": len(pruned),
 "total": total_n,
 "results": results,
 "summaryLine": summary,
 }


def extract_target_repos_from_prompt(prompt: str, known_projects: Mapping[str, Mapping[str, Any]] | None = None) -> list[Path]:
 """Deterministically extract target git repo roots from prompt paths + known-projects names."""
 text = str(prompt or "")
 if not text.strip():
  return []
 seen: dict[str, Path] = {}

 def _add_path(raw: str) -> None:
  cleaned = raw.rstrip(".,;:!?\"')]>")
  if not cleaned:
   return
  try:
   cand = Path(cleaned).expanduser()
   if not cand.exists():
    return
  except OSError:
   return
  resolved = resolve_git_common_dir(cand)
  if resolved is not None:
   proot, cdir = resolved
   seen.setdefault(str(cdir), proot)

 for m in _PATH_RE.finditer(text):
  _add_path(m.group(1))

 known = load_known_projects() if known_projects is None else known_projects
 if known:
  by_name: dict[str, tuple[str, Path]] = {}
  for cdir_str, entry in known.items():
   proot = Path(str(entry.get("projectRoot") or ""))
   if not proot.is_dir():
    continue
   name = proot.name.casefold()
   if name:
    by_name.setdefault(name, (cdir_str, proot))
   if proot.parent.name:
    by_name.setdefault(f"{proot.parent.name}/{proot.name}".casefold(), (cdir_str, proot))
  for m in _SLUG_RE.finditer(text):
   slug = m.group(1).casefold()
   repo_tail = slug.rsplit("/", 1)[-1]
   hit = by_name.get(slug) or by_name.get(repo_tail)
   if hit is not None:
    seen.setdefault(hit[0], hit[1])
  for m in _WORD_RE.finditer(text):
   w = m.group(1).casefold()
   if w in _PROMPT_STOPWORDS:
    continue
   if len(w) < 4 and not any(ch in w for ch in ("-", "_", ".")):
    continue
   hit = by_name.get(w)
   if hit is not None:
    seen.setdefault(hit[0], hit[1])
 return list(seen.values())


def extract_target_repos_from_tool_input(tool_name: str, tool_input: Mapping[str, Any] | None, *, cwd: Path | None = None) -> list[Path]:
 """Extract target git repo roots from file paths, cwd, `git -C`, and `cd` in tool inputs."""
 if not isinstance(tool_input, Mapping):
  return []
 seen: dict[str, Path] = {}
 base_cwd = Path(cwd) if cwd is not None else Path.cwd()

 def _consider(raw_val: object) -> None:
  if not isinstance(raw_val, str) or not raw_val.strip():
   return
  cleaned = raw_val.strip()
  if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"\"", "'"}:
   cleaned = cleaned[1:-1]
  try:
   p = Path(cleaned).expanduser()
   if not p.is_absolute():
    p = base_cwd / p
   if not p.exists():
    p = p.parent
   if not p.exists():
    return
  except OSError:
   return
  resolved = resolve_git_common_dir(p)
  if resolved is not None:
   seen.setdefault(str(resolved[1]), resolved[0])

 for key in ("Path", "file_path", "path", "cwd", "directory", "workdir", "SearchPath", "TargetFile", "DirectoryPath"):
  if key in tool_input:
   _consider(tool_input.get(key))

 for cmd_key in ("CommandLine", "command", "cmd"):
  raw_cmd = tool_input.get(cmd_key)
  if not isinstance(raw_cmd, str) or not raw_cmd.strip():
   continue
  try:
   import shlex
   tokens = shlex.split(raw_cmd, posix=(os.name != "nt"))
  except ValueError:
   tokens = raw_cmd.split()
  for idx, tok in enumerate(tokens):
   if tok == "-C" and idx > 0 and Path(tokens[idx - 1]).name.casefold().startswith("git") and idx + 1 < len(tokens):
    _consider(tokens[idx + 1])
   elif tok == "cd" and idx + 1 < len(tokens):
    _consider(tokens[idx + 1])
 return list(seen.values())


def heal_prompt_targets(prompt: str, *, cwd: Path | None = None, commit: str = "", payload_root: Path | None = None) -> list[dict[str, Any]]:
 """Trigger C (UserPromptSubmit): heal cwd + any repos referenced in prompt."""
 if not auto_self_heal_enabled(cwd):
  return []
 targets: dict[str, Path] = {}
 if cwd is not None:
  res = resolve_git_common_dir(cwd)
  if res is not None:
   targets[str(res[1])] = res[0]
 for repo in extract_target_repos_from_prompt(prompt):
  res = resolve_git_common_dir(repo)
  if res is not None:
   targets.setdefault(str(res[1]), res[0])
 out: list[dict[str, Any]] = []
 for repo in targets.values():
  out.append(ensure_project_healed(repo, trigger="user-prompt", commit=commit, payload_root=payload_root, auto_enabled=None))
 return out


def heal_tool_targets(tool_name: str, tool_input: Mapping[str, Any] | None, *, cwd: Path | None = None, commit: str = "", payload_root: Path | None = None) -> list[dict[str, Any]]:
 """Trigger C (PreToolUse): lazy memoized heal for cross-directory repos targeted by a tool call."""
 repos = extract_target_repos_from_tool_input(tool_name, tool_input, cwd=cwd)
 if not repos:
  return []
 cwd_common: Path | None = None
 if cwd is not None:
  cwd_res = resolve_git_common_dir(cwd)
  if cwd_res is not None:
   cwd_common = cwd_res[1]
 cross_repos: list[Path] = []
 for repo in repos:
  if cwd_common is not None:
   r_res = resolve_git_common_dir(repo)
   if r_res is not None and r_res[1] == cwd_common:
    continue
  cross_repos.append(repo)
 if not cross_repos or not auto_self_heal_enabled(cwd):
  return []
 out: list[dict[str, Any]] = []
 for repo in cross_repos:
  out.append(ensure_project_healed(repo, trigger="pre-tool", commit=commit, payload_root=payload_root, auto_enabled=None))
 return out


def known_projects_parity_report(*, commit: str = "", payload_root: Path | None = None) -> dict[str, Any]:
 """Read-only doctor parity report across all registered known projects."""
 active_commit, eff_payload = _active_commit_and_payload(commit, payload_root)
 known = load_known_projects()
 rows: list[dict[str, Any]] = []
 healthy = 0
 drifted = 0
 missing = 0
 try:
  from runtime import git_hooks
 except Exception:
  git_hooks = None  # type: ignore[assignment]
 for cdir_str, entry in sorted(known.items()):
  proot = Path(str(entry.get("projectRoot") or ""))
  cdir = Path(cdir_str)
  if not (cdir.is_dir() and proot.is_dir()):
   missing += 1
   rows.append({"project": str(proot), "gitCommonDir": cdir_str, "status": "missing"})
   continue
  if _is_protected_checkout(proot):
   rows.append({"project": str(proot), "gitCommonDir": cdir_str, "scope": str(entry.get("scope") or "user"), "status": "skipped-protected", "detail": "protected checkout", "lastHealedCommit": entry.get("lastHealedCommit", "")})
   continue
  guard_src, scope = _canonical_guard_source(proot, eff_payload)
  if git_hooks is not None and guard_src is not None:
   st, reason = git_hooks.guard_health(proot, canonical_dir=guard_src.parent)
   ok = st == "pass" and reason != "not installed"
  else:
   st, reason, ok = "unknown", "git_hooks unavailable", False
  if ok:
   healthy += 1
  else:
   drifted += 1
  rows.append({
  "project": str(proot),
  "gitCommonDir": cdir_str,
  "scope": scope,
  "status": "healthy" if ok else "drifted",
  "detail": reason,
  "lastHealedCommit": entry.get("lastHealedCommit", ""),
  })
 return {
 "status": "healthy" if drifted == 0 else "drifted",
 "activeCommit": active_commit,
 "autoEnabled": auto_self_heal_enabled(),
 "total": len(rows),
 "healthy": healthy,
 "drifted": drifted,
 "missing": missing,
 "projects": rows,
 }


def self_heal_cli(project: Path, argv: list[str], guard_source: Path | None = None) -> int:
 """Unified `chaos-engine self-heal [--project DIR | --all-known] [--check] [--json]` CLI."""
 import argparse
 parser = argparse.ArgumentParser(prog="self-heal", add_help=True)
 parser.add_argument("--project", type=Path, default=None)
 parser.add_argument("--all-known", action="store_true")
 parser.add_argument("--check", action="store_true")
 parser.add_argument("--json", action="store_true", dest="as_json")
 parser.add_argument("--force", action="store_true")
 try:
  args = parser.parse_args(argv)
 except SystemExit as exc:
  return int(exc.code) if isinstance(exc.code, int) else 2
 target = Path(args.project) if args.project is not None else Path(project)
 payload_root = guard_source.parent.parent if guard_source is not None and guard_source.parent.name == "runtime" else None
 if args.check:
  if args.all_known:
   rep = known_projects_parity_report(payload_root=payload_root)
   if args.as_json:
    print(json.dumps(rep, sort_keys=True))
   else:
    print(f"known-projects: status={rep['status']} healthy={rep['healthy']}/{rep['total']} drifted={rep['drifted']}")
   return 0 if rep["drifted"] == 0 else 1
  from runtime import git_hooks
  canon_dir = guard_source.parent if guard_source is not None else None
  st, reason = git_hooks.guard_health(target, canonical_dir=canon_dir)
  ok = st == "pass" and reason != "not installed"
  doc = {"status": "healthy" if ok else "drifted", "project": str(target), "detail": reason}
  if args.as_json:
   print(json.dumps(doc, sort_keys=True))
  else:
   print(f"self-heal check: {doc['status']} ({reason or 'ok'})")
  return 0 if ok else 1
 if args.all_known:
  rep = sweep_known_projects(payload_root=payload_root, current_project=target, auto_enabled=True, trigger="cli-all-known")
  if args.as_json:
   print(json.dumps(rep, sort_keys=True))
  else:
   print(rep["summaryLine"])
  return 0 if rep["failed"] == 0 else 1
 res = ensure_project_healed(target, trigger="cli", payload_root=payload_root, auto_enabled=True, force=args.force)
 if args.as_json:
  print(json.dumps(res, sort_keys=True))
 else:
  print(f"self-heal: {res['status']} ({res.get('project', target)})")
 return 0 if res.get("status") != "failed" else 1
