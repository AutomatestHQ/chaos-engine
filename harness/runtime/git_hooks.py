"""
Install the secret guard as git pre-commit and pre-push hooks (#7177).
The hooks are written to ``<git common dir>/chaos-engine-hooks`` so they are never
tracked and serve every worktree of the clone. ``core.hooksPath`` points there.
A hooks setup that already existed is chained, not replaced:
- the previous ``core.hooksPath`` (or ``.git/hooks`` when it holds real hooks) is kept
  in ``chaosengine.chainedHooksPath``,
- ``pre-commit`` and ``pre-push`` run the guard first, then the chained hook,
- every other chained hook gets a pass-through shim.
Set ``CHAOS_ENGINE_SECRET_GUARD=0`` (or pass ``--no-secret-guard`` to install.py, which sets it) to skip.
"""
from __future__ import annotations
import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess  # nosec B404 - runs git only, with a resolved path and no shell
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
HOOKS_DIRECTORY = "chaos-engine-hooks"
HOOKS_MANIFEST = "hooks-manifest.json"
ADOPTER_PRE_PUSH_CONFIG_REL = ".chaos-engine/pre-push.json"
CHAIN_KEY = "chaosengine.chainedHooksPath"
GUARDED = ("pre-commit", "pre-push", "pre-rebase")
CANONICAL_PY_ARTIFACTS = ("secret_guard.py", "git_hooks.py", "commit_identity.py")
CANONICAL_HOOK_FILES = (*CANONICAL_PY_ARTIFACTS, *GUARDED)
GIT_HOOK_NAMES = frozenset({
 "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit", "pre-merge-commit",
 "prepare-commit-msg", "commit-msg", "post-commit", "pre-rebase", "post-checkout", "post-merge",
 "pre-push", "pre-receive", "update", "proc-receive", "post-receive", "post-update",
 "reference-transaction", "push-to-checkout", "pre-auto-gc", "post-rewrite", "sendemail-validate",
 "fsmonitor-watchman", "p4-changelist", "p4-prepare-changelist", "p4-post-changelist", "p4-pre-submit",
 "post-index-change",
})
_PREAMBLE = """#!/bin/sh
# ChaosEngine secret guard (#7177). Written by install.py; re-run the install to update it.
chained=$(git config --get {key})
case "$chained" in
  ""|/*|[A-Za-z]:*) ;;
  *) chained="$(git rev-parse --show-toplevel)/$chained" ;;
esac
# Git for Windows has no Unix exec bit, and its bash treats '\\' as an escape,
# so a chained hook written with a native path never creates its target.
if [ -n "$WINDIR" ]; then
  chained=$(printf '%s' "$chained" | sed 's/\\\\/\\//g' | tr -d '\\015')
fi
run_chained() {
  hook=$1
  shift
  [ -f "$hook" ] || return 0
  if [ -n "$WINDIR" ]; then
    norm=$(mktemp 2>/dev/null || printf '/tmp/ce-hook-%s' $$)
    sed '/[A-Za-z]:\\\\/ s/\\\\/\\//g' "$hook" | tr -d '\\015' > "$norm" || return 1
    sh "$norm" "$@"
    rc=$?
    rm -f "$norm"
    return $rc
  fi
  if [ -x "$hook" ]; then
    exec "$hook" "$@"
    return $?
  fi
  return 0
}
"""
_PY = """_ce_is_winapps() {
  case "$1" in
    *[Mm][Ii][Cc][Rr][Oo][Ss][Oo][Ff][Tt]/[Ww][Ii][Nn][Dd][Oo][Ww][Ss][Aa][Pp][Pp][Ss]*|*[Mm][Ii][Cc][Rr][Oo][Ss][Oo][Ff][Tt]\\\\[Ww][Ii][Nn][Dd][Oo][Ww][Ss][Aa][Pp][Pp][Ss]*) return 0 ;;
  esac
  return 1
}
_ce_check_py3() {
  [ -n "$1" ] && ! _ce_is_winapps "$1" && "$1" -c "import sys; raise SystemExit(0 if sys.version_info[0] >= 3 else 1)" >/dev/null 2>&1
}
_ce_pick_py() {
  for _name in python3 python; do
    _cand=$(command -v "$_name" 2>/dev/null || true)
    if _ce_check_py3 "$_cand"; then
      printf '%s' "$_cand"
      return 0
    fi
  done
  _old_ifs=$IFS
  IFS=:
  for _dir in $PATH; do
    [ -n "$_dir" ] || continue
    _ce_is_winapps "$_dir" && continue
    for _name in python3 python3.exe python python.exe; do
      _cand="$_dir/$_name"
      if [ -x "$_cand" ] && _ce_check_py3 "$_cand"; then
        IFS=$_old_ifs
        printf '%s' "$_cand"
        return 0
      fi
    done
  done
  IFS=$_old_ifs
  _py_launcher=$(command -v py 2>/dev/null || true)
  if [ -n "$_py_launcher" ] && ! _ce_is_winapps "$_py_launcher"; then
    _cand=$("$_py_launcher" -3 -c "import sys; print(sys.executable.replace(chr(92), '/'))" 2>/dev/null || true)
    if _ce_check_py3 "$_cand"; then
      printf '%s' "$_cand"
      return 0
    fi
  fi
  return 1
}
PY=$(_ce_pick_py || true)
if [ -z "$PY" ]; then
  printf '%s\\n' 'ChaosEngine hook: python3 or python not found' >&2
  exit 1
fi
"""
_PRE_COMMIT = _PREAMBLE + _PY + """"$PY" "$(dirname "$0")/secret_guard.py" --staged || exit 1
# H-IDENTITY: block ChaosEngine authorship outside the allowed-repo map.
ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || ROOT=
if [ -n "$ROOT" ]; then
  for cand in "$(dirname "$0")/commit_identity.py" "$ROOT/.chaos-engine/runtime/commit_identity.py" "$ROOT/harness/runtime/commit_identity.py" "$ROOT/.chaos-engine/commit_identity.py" "$ROOT/chaos-engine/commit_identity.py"; do
    if [ -f "$cand" ]; then
      "$PY" "$cand" --pre-commit || exit 1
      break
    fi
  done
  _ce_gh_found=
  for _ce_gh in "$(dirname "$0")/git_hooks.py" "$ROOT/.chaos-engine/runtime/git_hooks.py" "$ROOT/harness/runtime/git_hooks.py" "$ROOT/.chaos-engine/git_hooks.py"; do
    if [ -f "$_ce_gh" ]; then
      "$PY" "$_ce_gh" --check-hookless-receipt "$ROOT" || exit 1
      _ce_gh_found=1
      break
    fi
  done
  if [ -z "$_ce_gh_found" ]; then
    _ce_host=$(printf '%s' "${CHAOS_ENGINE_HOST:-}" | tr '[:upper:]' '[:lower:]')
    case "$_ce_host" in
      openbot|aider|grok-bot|muse-cloud|muse-code|crush|goose|junie|windsurf|zed|cline|roo)
        printf '%s\\n' 'ChaosEngine hook: git_hooks.py missing for hookless host' >&2
        exit 1
        ;;
    esac
    if [ -f "$ROOT/.crush.json" ] || [ -f "$ROOT/.aider.conf.yml" ] || [ -f "$ROOT/.windsurf/hooks.json" ] || [ -f "$ROOT/.muse/hooks.json" ] || [ -f "$ROOT/.openbot/chaos-engine.json" ] || [ -f "$ROOT/.goosehints" ] || [ -f "$ROOT/.clinerules" ] || [ -f "$ROOT/.roo/rules/chaos-engine.md" ] || [ -f "$ROOT/.junie/AGENTS.md" ] || [ -f "$ROOT/.grok-bot/mcp-server.json" ]; then
      printf '%s\\n' 'ChaosEngine hook: git_hooks.py missing for hookless adapter' >&2
      exit 1
    fi
  fi
fi
if [ -n "$chained" ]; then
  run_chained "$chained/pre-commit" "$@"
  exit $?
fi
"""
_PRE_PUSH = _PREAMBLE + _PY + """refs=$(cat)
printf '%s\\n' "$refs" | "$PY" "$(dirname "$0")/secret_guard.py" --push || exit 1
ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || ROOT=
if [ -n "$ROOT" ] && [ -f "$ROOT/.chaos-engine/pre-push.json" ]; then
  for _ce_gh in "$(dirname "$0")/git_hooks.py" "$ROOT/.chaos-engine/runtime/git_hooks.py" "$ROOT/harness/runtime/git_hooks.py" "$ROOT/.chaos-engine/git_hooks.py"; do
    if [ -f "$_ce_gh" ]; then
      "$PY" "$_ce_gh" --adopter-pre-push "$ROOT" || exit 1
      break
    fi
  done
fi
if [ -n "$chained" ]; then
  printf '%s\\n' "$refs" | run_chained "$chained/pre-push" "$@"
  exit $?
fi
"""
_PRE_REBASE = _PREAMBLE + _PY + """"$PY" "$(dirname "$0")/secret_guard.py" --pre-rebase "$1" "$2" || exit $?
if [ -n "$chained" ]; then
  run_chained "$chained/pre-rebase" "$@"
  exit $?
fi
"""
_SHIM = _PREAMBLE + """if [ -n "$chained" ]; then
  run_chained "$chained/{name}" "$@"
  exit $?
fi
"""
_BACKSTOP_COMMIT = """# #448 opt-out host backstop: deny test-weakening even without a proven exit-2 block.
_ce_test_files=$(git diff --cached --name-only 2>/dev/null | grep -E '(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|(_test|\\.test|\\.spec)\\.[^/.]+$|Tests?\\.java$' || true)
if [ -n "$_ce_test_files" ] && git diff --cached --unified=0 -- $_ce_test_files 2>/dev/null | grep -E '^[+].*(pytest[.]skip|unittest[.]skip|@pytest[.]mark[.]skip|xfail[(]|test[.]skip[(]|it[.]skip[(]|describe[.]skip[(]|xit[(]|xdescribe[(]|@Disabled|@Ignore|enabled[[:space:]]*=[[:space:]]*false|t[.]Skip[(]|#\\[ignore\\])' >/dev/null 2>&1; then
  printf '%s\\n' 'BLOCKED: test-weakening requires owner approval' '{"hook_event_name":"PreToolUse","decision": "deny","reason":"test-weakening"}'
  exit 1
fi
"""
_BACKSTOP_PUSH = """# #448 opt-out host backstop: verify the turn and guard force-push to the default branch.
ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || ROOT=
if [ -n "$ROOT" ] && [ -n "${CE_PRE_DONE_GATE_FILE:-}" ] && [ -f "$CE_PRE_DONE_GATE_FILE" ]; then
  for _ce_tool in "$ROOT/.chaos-engine/tool.py" "$ROOT/harness/tool.py"; do
    if [ -f "$_ce_tool" ]; then
      "$PY" "$_ce_tool" pre-done --gate "$CE_PRE_DONE_GATE_FILE" || exit 1
      break
    fi
  done
fi
_ce_zero_sha="0000000000000000000000000000000000000000"
if [ -n "$refs" ]; then
  printf '%s\\n' "$refs" | while IFS=' ' read -r _local_ref _local_sha _remote_ref _remote_sha; do
    case "$_remote_ref" in
      refs/heads/main|refs/heads/master)
        if [ "$_local_sha" = "$_ce_zero_sha" ]; then
          printf '%s\\n' 'BLOCKED: force-push guard rejects deleting main or master' '{"hook_event_name":"PreToolUse","decision": "deny","reason":"force-push-without-approval"}'
          exit 1
        fi
        if [ -n "$_remote_sha" ] && [ "$_remote_sha" != "$_ce_zero_sha" ]; then
          if ! git merge-base --is-ancestor "$_remote_sha" "$_local_sha" >/dev/null 2>&1; then
            printf '%s\\n' 'BLOCKED: force-push guard rejects non-fast-forward push to main or master' '{"hook_event_name":"PreToolUse","decision": "deny","reason":"force-push-without-approval"}'
            exit 1
          fi
        fi
        ;;
    esac
  done || exit 1
fi
"""
def _git(project: Path, *args: str, missing_ok: bool = False) -> str:
 """Run git in ``project``; with ``missing_ok`` any failure reads as empty output."""
 executable = shutil.which("git")
 if not executable:
  if missing_ok:
   return ""
  raise FileNotFoundError("git is not on PATH")
 try:
  completed = subprocess.run(  # nosec B603 - fixed git argv, no shell
  [executable, "-C", str(project), *args], capture_output=True, text=True, check=False
  )
 except OSError:
  if missing_ok:
   return ""
  raise
 if completed.returncode not in (0, 1) and not missing_ok:
  raise subprocess.CalledProcessError(completed.returncode, args, completed.stderr)
 return completed.stdout.strip() if completed.returncode == 0 else ""
def _real_hooks(directory: Path) -> list[str]:
 if not directory.is_dir():
  return []
 return sorted(
 path.name for path in directory.iterdir()
 if path.is_file() and not path.name.endswith(".sample") and os.access(path, os.X_OK)
 )
def _write_executable(path: Path, text: str) -> None:
 path.write_text(text, encoding="utf-8", newline="\n")
 path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
def hook_text(name: str, *, backstop: bool = False) -> str:
 """Script text for one hook; ``backstop`` adds the #448 opt-out host layer."""
 template = {
 "pre-commit": _PRE_COMMIT,
 "pre-push": _PRE_PUSH,
 "pre-rebase": _PRE_REBASE,
 }.get(name, _SHIM)
 text = template.replace("{key}", CHAIN_KEY).replace("{name}", name)
 if backstop:
  layer = {"pre-commit": _BACKSTOP_COMMIT, "pre-push": _BACKSTOP_PUSH}.get(name, "")
  if layer:
   text = text.replace('if [ -n "$chained" ]', layer + 'if [ -n "$chained" ]', 1)
 return text
def install_backstop(project: Path, hosts: tuple[str, ...] | list[str] | set[str]) -> dict[str, object]:
 """Write the #448 opt-out backstop into the guard's hook directory."""
 if not hosts:
  return {"status": "skipped", "reason": "no host opted out of exit-2"}
 current = _git(project, "config", "--get", "core.hooksPath", missing_ok=True)
 if not current:
  return {"status": "skipped", "reason": "secret guard hooks are not installed"}
 target = _absolute(project, current)
 if target.name != HOOKS_DIRECTORY:
  return {"status": "skipped", "reason": f"not the guard hook dir: {current}"}
 common_dir = target.parent
 with _repo_hook_lock(common_dir):
  mf_path = target / HOOKS_MANIFEST
  mf_doc: dict[str, object] = {}
  if mf_path.is_file():
   with contextlib.suppress(OSError, ValueError):
    loaded = json.loads(mf_path.read_text(encoding="utf-8"))
    if isinstance(loaded, dict):
     mf_doc = loaded
  files_map = dict(mf_doc.get("files") or {}) if isinstance(mf_doc.get("files"), dict) else {}
  if (target / "secret_guard.py").is_file():
   files_map["secret_guard.py"] = hashlib.sha256((target / "secret_guard.py").read_bytes()).hexdigest()
  for sibling in ("commit_identity.py", "git_hooks.py"):
   if not (target / sibling).is_file():
    sib_src = Path(__file__).resolve().with_name(sibling)
    if sib_src.is_file():
     sib_bytes = sib_src.read_bytes()
     _atomic_write_bytes(target / sibling, sib_bytes)
     files_map[sibling] = hashlib.sha256(sib_bytes).hexdigest()
   elif sibling not in files_map:
    files_map[sibling] = hashlib.sha256((target / sibling).read_bytes()).hexdigest()
  for name in GUARDED:
   h_bytes = hook_text(name, backstop=True).encode("utf-8")
   _atomic_write_bytes(target / name, h_bytes, executable=True)
   files_map[name] = hashlib.sha256(h_bytes).hexdigest()
  mf_doc["schemaVersion"] = 1
  mf_doc["backstop"] = True
  mf_doc["files"] = files_map
  _atomic_write_bytes(mf_path, (json.dumps(mf_doc, indent=2, sort_keys=True) + "\n").encode("utf-8"))
  status, reason = guard_health(project)
  if status != "pass":
   raise RuntimeError(f"installed host backstop is broken: {reason}")
 return {"status": "installed", "hooksPath": str(target), "hosts": sorted(hosts)}
def doctor_line(project: Path) -> str:
 """Doctor row for the opt-out backstop layer and optional adopter pre-push config."""
 current = _git(project, "config", "--get", "core.hooksPath", missing_ok=True)
 cfg = Path(project) / ADOPTER_PRE_PUSH_CONFIG_REL
 adopter_suffix = f" adopter-pre-push={'configured' if cfg.is_file() else 'off'}"
 if not current:
  return "git-hooks: inactive" + (adopter_suffix if cfg.is_file() else "")
 target = _absolute(project, current)
 if target.name != HOOKS_DIRECTORY:
  return "git-hooks: inactive" + (adopter_suffix if cfg.is_file() else "")
 commit = target / "pre-commit"
 try:
  active = commit.is_file() and "BLOCKED:" in commit.read_text(encoding="utf-8")
 except OSError:
  active = False
 base = "git-hooks: active" if active else "git-hooks: inactive"
 return base + (adopter_suffix if cfg.is_file() else "")
def lock_is_stale(age_seconds: float, limit: float | None = 30.0) -> bool:
 """True when a lock older than ``limit`` may be cleared after a stale-lock timeout."""
 return limit is not None and age_seconds >= limit
def _absolute(project: Path, value: str) -> Path:
 path = Path(value).expanduser()
 return (path if path.is_absolute() else project / path).resolve()
def _git_dir_marker(project: Path) -> Path | None:
 """Return the ``.git`` file or directory when present (possibly broken)."""
 marker = Path(project) / ".git"
 return marker if marker.exists() else None
def _git_objects_healthy(common_dir: Path) -> bool:
 """True when the common git dir has the usual objects/refs layout."""
 objects = common_dir / "objects"
 refs = common_dir / "refs"
 return objects.is_dir() and refs.is_dir()
def _owned_common_dir(marker: Path) -> Path | None:
 """Common dir named by this project's own ``.git`` marker.
    Git's discovery walks past a husk (HEAD present, no ``objects``/``refs``)
    into a parent worktree. That walk must not decide the guard's status.
    """
 if marker.is_file():
  try:
   raw = marker.read_text(encoding="utf-8", errors="replace")
  except OSError:
   return None
  target: Path | None = None
  for line in raw.splitlines():
   if line.startswith("gitdir:"):
    target = Path(line.split(":", 1)[1].strip())
    break
  if target is None:
   return None
  if not target.is_absolute():
   target = (marker.parent / target).resolve()
  else:
   target = target.resolve()
  if target.parent.name == "worktrees" and (target.parent.parent / "objects").is_dir():
   return target.parent.parent
  return target
 if marker.is_dir():
  return marker.resolve()
 return None
def _husk_failure(common_dir: Path) -> dict[str, object]:
 return {
 "status": "failed",
 "reason": (
 f"broken git metadata (missing objects/refs under {common_dir}); "
 "git-husk: restore the clone using references/box-durability.md"
 ),
 }
def _atomic_write_bytes(path: Path, data: bytes, *, executable: bool = False) -> None:
 mode = 0o755 if executable else 0o644
 try:
  from runtime.atomic_io import atomic_write_bytes
  atomic_write_bytes(path, data, mode=mode)
  return
 except Exception:
  pass
 path.parent.mkdir(parents=True, exist_ok=True)
 tmp_path: Path | None = None
 try:
  with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as fh:
   tmp_path = Path(fh.name)
   fh.write(data)
   fh.flush()
  if executable and os.name != "nt":
   os.chmod(tmp_path, 0o755)
  os.replace(tmp_path, path)
  tmp_path = None
 finally:
  if tmp_path is not None:
   with contextlib.suppress(OSError):
    tmp_path.unlink()
def _lock_root() -> Path:
 try:
  from runtime.user_paths import state_dir
  return state_dir() / "hook-locks"
 except Exception:
  ov = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
  base = Path(ov).expanduser() if ov else Path(os.environ.get("XDG_STATE_HOME") or (Path("~").expanduser() / ".local/state")).expanduser() / "chaos-engine"
  return base / "hook-locks"
@contextlib.contextmanager
def _repo_hook_lock(common_dir: Path):
 lock_dir = _lock_root()
 lock_dir.mkdir(parents=True, exist_ok=True)
 key = hashlib.sha256(str(common_dir.resolve()).encode("utf-8")).hexdigest()[:16]
 lock_path = lock_dir / f"{key}.lock"
 try:
  from runtime.atomic_io import file_lock
 except ImportError:
  yield
  return
 with file_lock(lock_path, timeout=30.0):
  yield
def _existing_backstop_active(target: Path) -> bool:
 mf = target / HOOKS_MANIFEST
 if mf.is_file():
  with contextlib.suppress(OSError, ValueError):
   doc = json.loads(mf.read_text(encoding="utf-8"))
   if isinstance(doc, dict) and isinstance(doc.get("backstop"), bool):
    return doc["backstop"]
 pc = target / "pre-commit"
 with contextlib.suppress(OSError):
  return pc.is_file() and "BLOCKED:" in pc.read_text(encoding="utf-8")
 return False
def install_secret_guard(project: Path, guard_source: Path, *, commit: str = "", backstop: bool | None = None) -> dict[str, object]:
 """Wire the guard into the clone at ``project``; return what was done."""
 if os.environ.get("CHAOS_ENGINE_SECRET_GUARD", "1").strip().casefold() in {"0", "false", "no", "off"}:
  return {"status": "skipped", "reason": "CHAOS_ENGINE_SECRET_GUARD=0"}
 marker = _git_dir_marker(project)
 if marker is not None:
  owned = _owned_common_dir(marker)
  if owned is None or not _git_objects_healthy(owned):
   return _husk_failure(owned if owned is not None else marker)
 common = _git(project, "rev-parse", "--git-common-dir", missing_ok=True)
 if not common:
  if marker is not None:
   return {
   "status": "failed",
   "reason": (
   "broken git metadata (.git present but rev-parse failed); "
   "git-husk: restore the clone using references/box-durability.md"
   ),
   }
  return {"status": "skipped", "reason": "not a git repository"}
 common_dir = (Path(common) if Path(common).is_absolute() else (project / common)).resolve()
 if not _git_objects_healthy(common_dir):
  return _husk_failure(common_dir)
 top = _git(project, "rev-parse", "--show-toplevel", missing_ok=True)
 if not top or Path(top).resolve() != project.resolve():
  return {"status": "skipped", "reason": "not the root of its git repository"}
 target = (common_dir / HOOKS_DIRECTORY).resolve()
 with _repo_hook_lock(common_dir):
  use_backstop = _existing_backstop_active(target) if backstop is None else bool(backstop)
  current = _git(project, "config", "--get", "core.hooksPath")
  chained = _git(project, "config", "--get", CHAIN_KEY)
  if current and _absolute(project, current) != target:
   chained = current
  elif not current:
   default_hooks = common_dir / "hooks"
   chained = str(default_hooks.resolve()) if _real_hooks(default_hooks) else ""
  target.mkdir(parents=True, exist_ok=True)
  manifest_files: dict[str, str] = {}
  guard_bytes = Path(guard_source).read_bytes()
  _atomic_write_bytes(target / "secret_guard.py", guard_bytes)
  manifest_files["secret_guard.py"] = hashlib.sha256(guard_bytes).hexdigest()
  for sibling in ("commit_identity.py", "git_hooks.py"):
   sibling_source = Path(guard_source).parent / sibling
   if not sibling_source.is_file():
    sibling_source = Path(__file__).resolve().with_name(sibling)
   if sibling_source.is_file():
    sib_bytes = sibling_source.read_bytes()
    _atomic_write_bytes(target / sibling, sib_bytes)
    manifest_files[sibling] = hashlib.sha256(sib_bytes).hexdigest()
  for name in GUARDED:
   h_bytes = hook_text(name, backstop=use_backstop).encode("utf-8")
   _atomic_write_bytes(target / name, h_bytes, executable=True)
   manifest_files[name] = hashlib.sha256(h_bytes).hexdigest()
  shims = [
  name for name in _real_hooks(_absolute(project, chained))
  if name in GIT_HOOK_NAMES and name not in GUARDED
  ] if chained else []
  for name in shims:
   _atomic_write_bytes(target / name, hook_text(name).encode("utf-8"), executable=True)
  manifest_doc = {
  "schemaVersion": 1,
  "commit": str(commit or ""),
  "backstop": use_backstop,
  "chainedHooksPath": chained or "",
  "shims": sorted(shims),
  "files": manifest_files,
  }
  manifest_bytes = (json.dumps(manifest_doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
  _atomic_write_bytes(target / HOOKS_MANIFEST, manifest_bytes)
  if chained:
   _git(project, "config", CHAIN_KEY, chained)
  elif _git(project, "config", "--get", CHAIN_KEY):
   _git(project, "config", "--unset", CHAIN_KEY)
  _git(project, "config", "core.hooksPath", str(target))
  status, reason = guard_health(project, canonical_dir=Path(guard_source).parent)
  if status != "pass":
   raise RuntimeError(f"installed secret guard is broken: {reason}")
 return {
 "status": "installed",
 "hooksPath": str(target),
 "chained": chained or None,
 "shims": shims,
 "backstop": use_backstop,
 "manifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
 }
def _strip_sh_comments(text: str) -> str:
 """Remove shell `#` comments outside quotes for shim precedence inspection (#1537)."""
 out: list[str] = []
 for line in text.splitlines():
  in_sq = in_dq = False
  esc = False
  cut = len(line)
  for idx, ch in enumerate(line):
   if esc:
    esc = False
    continue
   if ch == "\\" and not in_sq:
    esc = True
    continue
   if ch == "'" and not in_dq:
    in_sq = not in_sq
   elif ch == '"' and not in_sq:
    in_dq = not in_dq
   elif ch == "#" and not in_sq and not in_dq and (idx == 0 or line[idx - 1].isspace()):
    cut = idx
    break
  out.append(line[:cut])
 return "\n".join(out)
def _python_has_flag_literal(source: str, flag: str) -> bool:
 """True when ``flag`` appears as a Python string token (ignores comments, #1537)."""
 import io, tokenize
 try:
  for tok in tokenize.generate_tokens(io.StringIO(source).readline):
   if tok.type == tokenize.STRING:
    val = tok.string
    if flag in val:
     return True
 except (tokenize.TokenError, IndentationError):
  return False
 return False
def _shim_flag_compat_failure(target: Path, project: Path) -> str:
 """#1537: verify installed shims prefer sibling runners and match runner CLI flags."""
 checks = (
  ("pre-commit", "commit_identity.py", "--pre-commit"),
  ("pre-commit", "git_hooks.py", "--check-hookless-receipt"),
  ("pre-push", "git_hooks.py", "--adopter-pre-push"),
 )
 for hook_name, script_name, flag in checks:
  hp = target / hook_name
  try:
   raw_shim = hp.read_text(encoding="utf-8")
  except OSError:
   continue
  shim_code = _strip_sh_comments(raw_shim)
  if not re.search(rf"(?:^|\s){re.escape(flag)}(?:\s|$|[\"'])", shim_code):
   continue
  sib_tok = f'"$(dirname "$0")/{script_name}"'
  ov_toks = [
   f'"$ROOT/.chaos-engine/runtime/{script_name}"',
   f'"$ROOT/harness/runtime/{script_name}"',
   f'"$ROOT/.chaos-engine/{script_name}"',
  ]
  if script_name == "commit_identity.py":
   ov_toks.append(f'"$ROOT/chaos-engine/{script_name}"')
  sib_pos = shim_code.find(sib_tok)
  ov_positions = [pos for tok in ov_toks if (pos := shim_code.find(tok)) != -1]
  if sib_pos == -1 or any(pos < sib_pos for pos in ov_positions):
   return (
    f"{hook_name} resolves repo overlay {script_name} before sibling; "
    "re-run `install.py repair --project .`"
   )
  candidates = [
   target / script_name,
   project / ".chaos-engine" / "runtime" / script_name,
   project / "harness" / "runtime" / script_name,
   project / ".chaos-engine" / script_name,
  ]
  if script_name == "commit_identity.py":
   candidates.append(project / "chaos-engine" / script_name)
  first_hit = next((c for c in candidates if c.is_symlink() or c.exists()), None)
  if first_hit is None or not first_hit.is_file():
   return f"{hook_name} invokes {script_name} {flag} but {script_name} is missing; re-run `install.py repair --project .`"
  if first_hit.is_symlink():
   return f"{script_name} escapes hook directory"
  try:
   raw_runner = first_hit.read_text(encoding="utf-8")
  except OSError as error:
   return f"{script_name} unreadable: {type(error).__name__}"
  if not _python_has_flag_literal(raw_runner, flag):
   return (
    f"{hook_name} invokes {flag} not supported by {first_hit.name}; "
    "re-run `install.py repair --project .`"
   )
 return ""
def guard_health(project: Path, *, canonical_dir: Path | None = None) -> tuple[str, str]:
 """#7323/#1488: verify full 6-file hook bundle, exec bits, manifest, and chained shims."""
 current = _git(project, "config", "--get", "core.hooksPath", missing_ok=True)
 if not current:
  return "pass", "not installed"
 target = _absolute(project, current)
 if target.name != HOOKS_DIRECTORY:
  return "fail", f"not live {current}"
 canon_root = Path(canonical_dir).resolve() if canonical_dir is not None else Path(__file__).resolve().parent
 for py_name in CANONICAL_PY_ARTIFACTS:
  art = target / py_name
  canonical = canon_root / py_name
  if py_name != "secret_guard.py" and not canonical.is_file():
   continue
  try:
   compile(art.read_text(encoding="utf-8"), str(art), "exec")
  except (OSError, UnicodeDecodeError) as error:
   return "fail", f"{art.name} unreadable: {type(error).__name__}"
  except SyntaxError as error:
   return "fail", f"{art.name} line {error.lineno}: {error.msg}"
  if canonical.is_file():
   try:
    installed = art.read_bytes()
    expected = canonical.read_bytes()
   except OSError as error:
    return "fail", f"{art.name} unreadable: {type(error).__name__}"
   if installed != expected:
    if py_name == "secret_guard.py":
     return "fail", "secret_guard.py differs from the canonical guard"
    return "fail", f"{py_name} differs from the canonical hook bundle"
 manifest_path = target / HOOKS_MANIFEST
 try:
  manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
 except (OSError, ValueError):
  return "fail", f"{HOOKS_MANIFEST} missing or invalid"
 if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
  return "fail", f"{HOOKS_MANIFEST} schema invalid"
 is_backstop = bool(manifest.get("backstop", False))
 for hook_name in GUARDED:
  hp = target / hook_name
  try:
   h_bytes = hp.read_bytes()
  except OSError as error:
   return "fail", f"{hook_name} unreadable: {type(error).__name__}"
  if h_bytes != hook_text(hook_name, backstop=is_backstop).encode("utf-8"):
   return "fail", f"{hook_name} differs from canonical hook template"
  if os.name != "nt":
   try:
    if not (hp.stat().st_mode & stat.S_IXUSR):
     return "fail", f"{hook_name} is not executable"
   except OSError as error:
    return "fail", f"{hook_name} stat failed: {type(error).__name__}"
 target_resolved = target.resolve()
 for fname, expected_sha in manifest["files"].items():
  if not isinstance(fname, str) or not fname or Path(fname).name != fname or "/" in fname or "\\" in fname or fname in {".", ".."}:
   return "fail", f"{HOOKS_MANIFEST} invalid entry name: {fname!r}"
  fp = target / fname
  try:
   if fp.is_symlink() or fp.resolve().parent != target_resolved:
    return "fail", f"{fname} escapes hook directory"
   actual_sha = hashlib.sha256(fp.read_bytes()).hexdigest()
  except OSError:
   return "fail", f"{fname} missing from hook bundle"
  if actual_sha != str(expected_sha):
   return "fail", f"{fname} hash mismatch with {HOOKS_MANIFEST}"
 compat_err = _shim_flag_compat_failure(target, Path(project))
 if compat_err:
  return "fail", compat_err
 chained = _git(project, "config", "--get", CHAIN_KEY, missing_ok=True)
 if chained:
  for name in _real_hooks(_absolute(project, chained)):
   if name in GIT_HOOK_NAMES and name not in GUARDED:
    sp = target / name
    if not sp.is_file():
     return "fail", f"chained hook shim {name} missing"
    if os.name != "nt" and not (sp.stat().st_mode & stat.S_IXUSR):
     return "fail", f"chained hook shim {name} not executable"
 return "pass", ""
_CLOSING_KEYWORD_RE = re.compile(
 r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*"
 r"(?:(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#([1-9][0-9]*)|https://github\.com/[^\s)]+/issues/([1-9][0-9]*))"
)
def _resolve_within_project(project: Path, rel_or_abs: str) -> Path | None:
 root = Path(project).resolve()
 raw = Path(str(rel_or_abs or "").strip())
 candidate = raw if raw.is_absolute() else root / raw
 try:
  resolved = candidate.resolve()
 except OSError:
  return None
 if resolved != root and root not in resolved.parents:
  return None
 return resolved
def branch_aware_patch_coverage(report_path: Path) -> tuple[float | None, dict[str, int]]:
 """Compute strict branch-aware coverage ``hits / (hits + partials + misses) * 100`` (#831).
    Supports JSON summaries (``hits``, ``partials``, ``misses``) and Cobertura XML
    (per-line ``condition-coverage`` / ``hits`` attributes).
    """
 counts = {"hits": 0, "partials": 0, "misses": 0}
 if not report_path.is_file():
  return None, counts
 suffix = report_path.suffix.casefold()
 try:
  text = report_path.read_text(encoding="utf-8")
 except (OSError, UnicodeDecodeError):
  return None, counts
 if suffix == ".json":
  try:
   payload = json.loads(text)
  except ValueError:
   return None, counts
  if not isinstance(payload, dict):
   return None, counts
  for key in counts:
   val = payload.get(key)
   if isinstance(val, bool) or not isinstance(val, int) or val < 0:
    return None, counts
   counts[key] = val
 elif suffix == ".xml":
  try:
   root = ET.fromstring(text)  # nosec B314 - local coverage report
  except ET.ParseError:
   return None, counts
  for line in root.iter("line"):
   cond = str(line.attrib.get("condition-coverage") or "")
   m = re.search(r"\((\d+)\s*/\s*(\d+)\)", cond)
   if m:
    covered_br = int(m.group(1))
    total_br = int(m.group(2))
    if total_br > 0 and covered_br == total_br:
     counts["hits"] += 1
    elif covered_br > 0:
     counts["partials"] += 1
    else:
     counts["misses"] += 1
    continue
   try:
    hit_val = int(line.attrib.get("hits", "0"))
   except ValueError:
    hit_val = 0
   if hit_val > 0:
    counts["hits"] += 1
   else:
    counts["misses"] += 1
 else:
  return None, counts
 denom = counts["hits"] + counts["partials"] + counts["misses"]
 if denom <= 0:
  return None, counts
 pct = round(counts["hits"] * 100.0 / denom, 2)
 return pct, counts
def _validate_str_list(raw: object, reason: str, reasons: list[str]) -> list[str]:
 """Validate optional JSON string list config, failing closed on non-list or non-str items."""
 if raw is None:
  return []
 if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
  reasons.append(reason)
  return []
 return [item for item in raw if item]
def validate_pr_closing_keywords(
 body_text: str,
 *,
 require_closing_keyword: bool = True,
 forbidden_issues: object = (),
 required_sections: object = (),
) -> list[str]:
 """Validate PR closing keywords, forbidden epic closers, and required sections (#831, #833)."""
 reasons: list[str] = []
 matches = _CLOSING_KEYWORD_RE.findall(body_text or "")
 matched_nums = {num for pair in matches for num in pair if num}
 if require_closing_keyword and not matched_nums:
  reasons.append("missing-closing-keyword")
 if forbidden_issues is None:
  forbidden: set[str] = set()
 elif not isinstance(forbidden_issues, (list, tuple, set, frozenset)) or any(
 isinstance(x, bool) or not isinstance(x, (str, int)) for x in forbidden_issues
 ):
  reasons.append("invalid-pre-push-config:forbidden_issues")
  forbidden = set()
 else:
  forbidden = {str(x).lstrip("#").strip() for x in forbidden_issues if str(x).strip()}
 for bad in sorted(matched_nums & forbidden):
  reasons.append(f"forbidden-closing-keyword:#{bad}")
 if required_sections is None:
  sections: list[str] = []
 elif not isinstance(required_sections, (list, tuple, set, frozenset)) or any(
 not isinstance(x, str) for x in required_sections
 ):
  reasons.append("invalid-pre-push-config:required_sections")
  sections = []
 else:
  sections = [str(section or "").strip() for section in required_sections]
 for token in sections:
  if token and token not in (body_text or ""):
   reasons.append(f"missing-pr-section:{token}")
 return reasons
def evaluate_adopter_pre_push(project: Path) -> dict[str, object]:
 """Evaluate optional ``.chaos-engine/pre-push.json`` adopter hygiene gates (#831)."""
 root = Path(project).resolve()
 cfg_path = root / ADOPTER_PRE_PUSH_CONFIG_REL
 if not cfg_path.is_file():
  return {"configured": False, "ok": True, "reasons": [], "details": {}}
 try:
  config = json.loads(cfg_path.read_text(encoding="utf-8"))
 except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
  return {"configured": True, "ok": False, "reasons": [f"invalid-pre-push-config:{type(exc).__name__}"], "details": {}}
 if not isinstance(config, dict):
  return {"configured": True, "ok": False, "reasons": ["invalid-pre-push-config:not-object"], "details": {}}
 reasons: list[str] = []
 details: dict[str, object] = {}
 cov_cfg = config.get("coverage")
 if cov_cfg is not None and not isinstance(cov_cfg, dict):
  reasons.append("invalid-pre-push-config:coverage")
 elif isinstance(cov_cfg, dict) and cov_cfg.get("enabled", True):
  strict = bool(cov_cfg.get("strict", False))
  floor = cov_cfg.get("min_patch_percent")
  floor_pct: float | None = 90.0 if strict else 80.0
  if "min_patch_percent" in cov_cfg and floor is not None:
   if isinstance(floor, bool) or not isinstance(floor, (int, float)) or not (0.0 <= float(floor) <= 100.0):
    reasons.append("invalid-pre-push-config:min_patch_percent")
    floor_pct = None
   else:
    floor_pct = float(floor)
  rel_report = str(cov_cfg.get("report") or "").strip()
  report_path = _resolve_within_project(root, rel_report) if rel_report else None
  if floor_pct is not None:
   if report_path is None or not report_path.is_file():
    reasons.append("coverage-report-missing")
   else:
    patch_pct, counts = branch_aware_patch_coverage(report_path)
    details["coverage"] = {"patch_percent": patch_pct, "floor": floor_pct, **counts}
    if patch_pct is None or patch_pct < floor_pct:
     reasons.append(f"patch-coverage:{patch_pct}<{floor_pct}")
    if "base_percent" in cov_cfg and cov_cfg.get("base_percent") is not None:
     base_pct = cov_cfg.get("base_percent")
     if isinstance(base_pct, bool) or not isinstance(base_pct, (int, float)) or not (0.0 <= float(base_pct) <= 100.0):
      reasons.append("invalid-pre-push-config:base_percent")
     elif patch_pct is None or patch_pct < float(base_pct):
      reasons.append(f"coverage-ratchet:{patch_pct}<{float(base_pct)}")
 ck_cfg = config.get("closing_keywords")
 if ck_cfg is not None and not isinstance(ck_cfg, dict):
  reasons.append("invalid-pre-push-config:closing_keywords")
 elif isinstance(ck_cfg, dict) and ck_cfg.get("enabled", True):
  body_text = ""
  rel_body = str(ck_cfg.get("pr_body_file") or "").strip()
  if rel_body:
   body_path = _resolve_within_project(root, rel_body)
   if body_path is None or not body_path.is_file():
    reasons.append("pr-body-missing")
    body_text = ""
   else:
    body_text = body_path.read_text(encoding="utf-8")
  elif isinstance(ck_cfg.get("pr_body"), str):
   body_text = ck_cfg["pr_body"]
  else:
   reasons.append("pr-body-missing")
  raw_forbidden = ck_cfg.get("forbidden_issues")
  if raw_forbidden is not None and (
  not isinstance(raw_forbidden, list)
  or any(isinstance(x, bool) or not isinstance(x, (str, int)) for x in raw_forbidden)
  ):
   reasons.append("invalid-pre-push-config:forbidden_issues")
   raw_forbidden = ()
  raw_sections = ck_cfg.get("required_sections")
  if raw_sections is not None and (
  not isinstance(raw_sections, list)
  or any(not isinstance(x, str) for x in raw_sections)
  ):
   reasons.append("invalid-pre-push-config:required_sections")
   raw_sections = ()
  if "pr-body-missing" not in reasons:
   ck_reasons = validate_pr_closing_keywords(
   body_text,
   require_closing_keyword=bool(ck_cfg.get("require_closing_keyword", True)),
   forbidden_issues=raw_forbidden or (),
   required_sections=raw_sections or (),
   )
   details["closing_keywords"] = {"reasons": ck_reasons}
   reasons.extend(ck_reasons)
 qp_cfg = config.get("quality_preflight")
 if qp_cfg is not None and not isinstance(qp_cfg, dict):
  reasons.append("invalid-pre-push-config:quality_preflight")
 elif isinstance(qp_cfg, dict) and qp_cfg.get("enabled", True):
  raw_checks = qp_cfg.get("token_checks")
  if raw_checks is not None and not isinstance(raw_checks, list):
   reasons.append("invalid-pre-push-config:token_checks")
  elif isinstance(raw_checks, list):
   for check in raw_checks:
    if not isinstance(check, dict):
     reasons.append("invalid-pre-push-config:token_checks-entry")
     continue
    forbidden_markers = _validate_str_list(
    check.get("forbidden_tokens"),
    "invalid-pre-push-config:forbidden_tokens",
    reasons,
    )
    required_markers = _validate_str_list(
    check.get("required_tokens"),
    "invalid-pre-push-config:required_tokens",
    reasons,
    )
    raw_path = check.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
     reasons.append("invalid-pre-push-config:token-check-path")
     continue
    target = _resolve_within_project(root, raw_path)
    if target is None or not target.is_file():
     reasons.append(f"token-check-missing:{raw_path}")
     continue
    content = target.read_text(encoding="utf-8", errors="replace")
    for marker in forbidden_markers:
     if marker in content:
      reasons.append(f"forbidden-token:{raw_path}:{marker}")
    for marker in required_markers:
     if marker not in content:
      reasons.append(f"missing-token:{raw_path}:{marker}")
 return {"configured": True, "ok": not reasons, "reasons": reasons, "details": details}
def self_heal_cli(project: Path, arguments: list[str], guard_source: Path) -> int:
 """Wire ChaosEngine project parity (including git hooks) into the current workspace."""
 if arguments and arguments[0] in {"--help", "-h", "help"}:
  print("usage: tool.py self-heal [--project DIR] [--check] [--json]")
  return 0
 check_only = "--check" in arguments
 json_out = "--json" in arguments
 prune_mp = "--prune-mempalace" in arguments
 dedup_mp = "--dedup-mempalace" in arguments
 remaining = [a for a in arguments if a not in {"--check", "--json", "--prune-mempalace", "--dedup-mempalace"}]
 if remaining:
  print("usage: tool.py self-heal [--project DIR] [--check] [--json] [--prune-mempalace] [--dedup-mempalace]", file=sys.stderr)
  return 2
 scope = "project" if (project / ".chaos-engine").is_dir() else "user"
 if not guard_source.is_file():
  payload = {"status": "failed", "scope": scope, "project": str(project), "reason": "secret_guard.py missing"}
  if json_out:
   print(json.dumps(payload, sort_keys=True))
  else:
   print(f"self-heal ({scope}): failed ({payload['reason']})", file=sys.stderr)
  return 1
 if check_only:
  is_git = (project / ".git").exists()
  if not is_git:
   status, reason = "skipped", "not a git repository"
  else:
   health_status, reason = guard_health(project)
   status = "pass" if (health_status == "pass" and reason != "not installed") else "needs-heal"
  payload = {"status": status, "scope": scope, "project": str(project), "reason": reason}
  try:
   import importlib
   fed = importlib.import_module("runtime.skill_federation")
   skills = Path(project) / "harness" / "skills"
   if not skills.is_dir():
    skills = Path(__file__).resolve().parents[1] / "skills"
   payload["retired"] = fed.prune_retired(skills, dry_run=True)
  except Exception as exc:
   payload["retired"] = {"error": str(exc)}
  try:
   from runtime import identity_audit as _id_audit, user_paths as _up
   payload["identityHealthLog"] = _id_audit.identity_health_log_status(_up.state_dir())
  except Exception:
   pass
  if json_out:
   print(json.dumps(payload, sort_keys=True))
  else:
   print(f"self-heal ({scope}): git-hooks={status} project={project}")
   ihl = payload.get("identityHealthLog")
   if isinstance(ihl, dict) and (ihl.get("needsRotation") or int(ihl.get("rotated") or 0) > 0):
    print(f"self-heal ({scope}): identity-health-log rotated={ihl.get('rotated', 0)} active_bytes={ihl.get('activeBytes', 0)} total_bytes={ihl.get('totalBytes', 0)} needs_rotation={ihl.get('needsRotation', False)}")
  return 0 if status in {"pass", "skipped"} else 1
 orphan_healed: list[str] = []
 if scope == "user":
  try:
   from runtime import setup_optimizer as _so
   orphan_healed = _so.heal_orphaned_project_hooks(project)
  except Exception:
   orphan_healed = []
 result = dict(install_secret_guard(project, guard_source))
 if prune_mp or dedup_mp:
  try:
   from runtime import stores as _st
   result["mempalacePrune"] = _st.prune_stores(project, apply=True, dedup=dedup_mp)
  except Exception as exc:
   result["mempalacePrune"] = {"error": str(exc)}
 if orphan_healed:
  result["healedOrphanHooks"] = orphan_healed
 id_health: dict[str, object] | None = None
 try:
  from runtime import identity_audit as _id_audit, user_paths as _up
  id_health = _id_audit.rotate_health_log(_up.state_dir())
  result["identityHealthLog"] = id_health
 except Exception:
  pass
 result.setdefault("scope", scope)
 result.setdefault("project", str(project))
 status = str(result.get("status") or "unknown")
 if json_out:
  print(json.dumps(result, sort_keys=True, default=str))
 else:
  detail = f" ({result['reason']})" if status in {"skipped", "failed"} and result.get("reason") else ""
  print(f"self-heal ({scope}): git-hooks={status}{detail} project={project}")
  if isinstance(id_health, dict):
   if id_health.get("error"):
    print(f"self-heal ({scope}): identity-health-log error={id_health['error']}", file=sys.stderr)
   elif id_health.get("rotated") or int(id_health.get("archiveCount") or 0) > 0:
    print(f"self-heal ({scope}): identity-health-log rotated={bool(id_health.get('rotated'))} archives={id_health.get('archiveCount', 0)} total_bytes={id_health.get('totalBytes', 0)}")
 return 1 if status == "failed" else 0
_HOOKLESS_GIT_HOSTS = frozenset({
 "openbot", "aider", "grok-bot", "muse-cloud", "muse-code", "crush", "goose", "junie", "windsurf", "zed", "cline", "roo",
})
def _user_data_dir() -> Path | None:
 """User data dir via the exempt path helper."""
 try:
  from runtime import user_paths
  return user_paths.data_dir()
 except Exception:  # noqa: BLE001 - copied hook; honor explicit dirs only
  pass
 override = os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip()
 if override:
  return Path(override)
 xdg = os.environ.get("XDG_DATA_HOME", "").strip()
 if xdg:
  return Path(xdg) / "chaos-engine"
 home = os.environ.get("HOME", "").strip() or os.environ.get("USERPROFILE", "").strip()
 if home:
  return Path(home) / ".local" / "share" / "chaos-engine"
 return None
def _user_payload_dir() -> Path | None:
 data = _user_data_dir()
 if data is None:
  return None
 try:
  commit = str(json.loads((data / "user-receipt.json").read_text(encoding="utf-8")).get("commit") or "").strip()
 except (OSError, ValueError, AttributeError):
  return None
 payload = data / "payload" / commit
 return payload if commit and payload.is_dir() else None
def _hookless_entry_gate_file(project: Path) -> Path | None:
 here = Path(__file__).resolve()
 root = Path(project)
 user = _user_payload_dir()
 for candidate in (
 here.parents[1] / "hooks" / "entry_gate.py",
 here.parent / "entry_gate.py",
 root / ".chaos-engine" / "hooks" / "entry_gate.py",
 root / "harness" / "hooks" / "entry_gate.py",
 *((user / "hooks" / "entry_gate.py",) if user else ()),
 ):
  if candidate.is_file():
   return candidate
 return None
_HOOKED_HOST_ENV = ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SANDBOX", "CURSOR_TRACE_ID", "GEMINI_PROJECT_DIR", "OPENCODE_SESSION_ID", "OPENCODE_CLIENT", "GROK_HOOK_EVENT", "COPILOT_CLI", "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID")
def _hooked_host_env() -> bool:
 entry = os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").strip().casefold()
 if entry and entry not in _HOOKLESS_GIT_HOSTS:
  return True
 return any(os.environ.get(key, "").strip() for key in _HOOKED_HOST_ENV)
def _infer_hookless_host(project: Path) -> str:
 root = Path(project)
 markers = (
 (root / ".openbot" / "chaos-engine.json", "openbot"),
 (root / ".aider.conf.yml", "aider"),
 (root / ".grok-bot" / "mcp-server.json", "grok-bot"),
 (root / ".muse" / "hooks.json", "muse-code"),
 (root / ".chaos-engine" / "manifests" / "muse-cloud-mcp.json", "muse-cloud"),
 (root / ".crush.json", "crush"),
 (root / ".goosehints", "goose"),
 (root / ".junie" / "AGENTS.md", "junie"),
 (root / ".windsurf" / "hooks.json", "windsurf"),
 (root / ".clinerules", "cline"),
 (root / ".roo" / "rules" / "chaos-engine.md", "roo"),
 )
 for path, host in markers:
  if path.is_file():
   return host
 rules = root / ".rules"
 if rules.is_file():
  try:
   text = rules.read_text(encoding="utf-8")
  except OSError:
   text = ""
  folded = text.casefold()
  if "chaos-engine" in folded or "bot-entry.md" in folded:
   return "zed"
 return ""
def _load_session_identity_file(path: Path):
 """Load session_identity.py with the required sys.modules rollback."""
 import importlib.util
 mod_name = "ce_session_identity_git_hooks"
 spec = importlib.util.spec_from_file_location(mod_name, path)
 if spec is None or spec.loader is None:
  return None
 module = importlib.util.module_from_spec(spec)
 sys.modules[mod_name] = module
 try:
  spec.loader.exec_module(module)
 except BaseException:
  sys.modules.pop(mod_name, None)
  raise
 return module
def _strong_hookless_session_id(project: Path) -> str:
 """Resolve a strong session id without reading the session env in this module."""
 try:
  from runtime import session_identity
  return str(session_identity.resolve_strong_session_id() or "")
 except Exception:  # noqa: BLE001 - copied hook; load the stdlib module by path
  pass
 candidates = [
 Path(__file__).resolve().parent / "session_identity.py",
 Path(project) / "harness" / "runtime" / "session_identity.py",
 Path(project) / ".chaos-engine" / "runtime" / "session_identity.py",
 ]
 user_payload = _user_payload_dir()
 if user_payload is not None:
  candidates.append(user_payload / "runtime" / "session_identity.py")
 for path in candidates:
  if not path.is_file():
   continue
  try:
   module = _load_session_identity_file(path)
  except Exception:  # noqa: BLE001 - try the next install layout
   continue
  resolver = getattr(module, "resolve_strong_session_id", None)
  if not callable(resolver):
   continue
  try:
   return str(resolver() or "")
  except Exception:  # noqa: BLE001 - try the next install layout
   continue
 return ""
def check_hookless_entry_receipt(project: Path) -> tuple[bool, str]:
 """Verify .entry.json acked receipt when CHAOS_ENGINE_HOST is a hookless host."""
 host = os.environ.get("CHAOS_ENGINE_HOST", "").strip().casefold()
 if host not in _HOOKLESS_GIT_HOSTS:
  host = _infer_hookless_host(project) if not host and not _hooked_host_env() else ""
 if host not in _HOOKLESS_GIT_HOSTS:
  return True, "not-hookless-host"
 import importlib.util
 gate_file = _hookless_entry_gate_file(project)
 if gate_file is None:
  return False, "entry_gate unavailable"
 mod_name = "ce_entry_gate_git_hooks"
 entry_gate = sys.modules.get(mod_name)
 if entry_gate is None:
  spec = importlib.util.spec_from_file_location(mod_name, gate_file)
  if spec is None or spec.loader is None:
   return False, "entry_gate unavailable"
  entry_gate = importlib.util.module_from_spec(spec)
  sys.modules[mod_name] = entry_gate
  try:
   spec.loader.exec_module(entry_gate)
  except BaseException:
   sys.modules.pop(mod_name, None)
   raise
 here = Path(__file__).resolve()
 for extra in (gate_file.parent.parent, here.parent, here.parent.parent, Path(project) / "harness", Path(project) / ".chaos-engine"):
  text = str(extra)
  if extra.is_dir() and text not in sys.path:
   sys.path.insert(0, text)
 strong = _strong_hookless_session_id(project)
 candidates = [
 strong,
 entry_gate.derive_fallback_session_id(host=host, cwd=project),
 entry_gate.read_latest_session(project) if hasattr(entry_gate, "read_latest_session") else "",
 ]
 for sid in dict.fromkeys(item for item in candidates if item):
  state = entry_gate.load_entry_state(project, sid)
  if state.get("injected") and state.get("acked"):
   return True, "acked"
  if sid == strong and state.get("injected"):
   break
 return False, f"missing entry receipt for hookless host {host}"
def main(argv: list[str] | None = None) -> int:
 parser = argparse.ArgumentParser(description="ChaosEngine git hooks & adopter pre-push helper")
 parser.add_argument("--adopter-pre-push", type=Path, default=None)
 parser.add_argument("--doctor", type=Path, default=None)
 parser.add_argument("--check-hookless-receipt", type=Path, default=None)
 args = parser.parse_args(argv)
 if args.check_hookless_receipt is not None:
  ok, reason = check_hookless_entry_receipt(args.check_hookless_receipt)
  if not ok:
   print(reason, file=sys.stderr)
   return 2
  return 0
 if args.doctor is not None:
  print(doctor_line(args.doctor))
  return 0
 if args.adopter_pre_push is not None:
  result = evaluate_adopter_pre_push(args.adopter_pre_push)
  if not result["ok"]:
   print(json.dumps(result, sort_keys=True), file=sys.stderr)
   return 1
  return 0
 return 0
if __name__ == "__main__":
 raise SystemExit(main())
