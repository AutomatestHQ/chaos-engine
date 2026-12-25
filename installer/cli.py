"""Console entry for the chaosengine-harness CLI."""
from __future__ import annotations

import json
import os
import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

INSTALL_COMMANDS = frozenset(
    {"install", "status", "doctor", "heal", "rollback", "uninstall", "repair", "addons", "init", "upgrade", "bundle", "cache", "explain", "verify", "restore-edits"}
)
DEFAULT_REPOSITORY = "AutomatestHQ/chaos-engine"

def _is_migrate_request(argv: list[str]) -> bool:
    if "--migrate-to-user" in argv:
        return True
    env_flag = os.environ.get("CHAOS_ENGINE_MIGRATE_TO_USER", "").strip().casefold()
    if env_flag in {"1", "true", "yes"}:
        return not argv or argv[0] == "install" or argv[0].startswith("-")
    return False

def target_for(argv: list[str]) -> str:
    if _is_migrate_request(argv):
        return "bootstrap.py"
    return "install.py" if argv and argv[0] in INSTALL_COMMANDS else "bootstrap.py"

def bootstrap_args(argv: list[str], project: str) -> list[str]:
    args = list(argv)
    if args and args[0] == "install":
        args = args[1:]
    if _is_migrate_request(argv) and "--migrate-to-user" not in args:
        args.append("--migrate-to-user")
    if "--repository" not in args and not any(a.startswith("--repository=") for a in args):
        args.extend(["--repository", DEFAULT_REPOSITORY])
    if "--project" not in args and not any(a.startswith("--project=") for a in args):
        args.extend(["--project", project])
    return args

def _is_file_safe(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False

def _is_dir_safe(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False

def _is_link_or_junction(path: Path) -> bool:
    try:
        return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())
    except OSError:
        return True

def _is_contained_file(path: Path, base_real: Path) -> bool:
    try:
        if _is_link_or_junction(path) or not _is_file_safe(path):
            return False
        return path.resolve().is_relative_to(base_real)
    except OSError:
        return False

def _managed_python_candidates() -> list[list[str]]:
    found, seen = [], set()
    add = lambda c: (seen.add(str(c)), found.append([str(c)])) if str(c) not in seen and _is_file_safe(c) else None
    home_raw = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    home = Path(os.path.expandvars(os.path.expanduser(home_raw))) if home_raw else Path.home()
    xs, xd, la = (os.environ.get(k, "").strip() for k in ("XDG_STATE_HOME", "XDG_DATA_HOME", "LOCALAPPDATA"))
    sdirs = [Path.cwd() / ".chaos-engine-state", (Path(xs) if xs else home / ".local/state") / "chaos-engine", home / ".local/state/chaos-engine"]
    if sd_env := os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip():
        sdirs.append(Path(sd_env))
    if la:
        sdirs.append(Path(la) / "chaos-engine/state")
    if sys.platform == "darwin":
        sdirs.append(home / "Library/Application Support/chaos-engine/state")
    for sd in sdirs:
        p = sd / "hook-python"
        try:
            if p.is_file() and not p.is_symlink():
                add(Path(p.read_text(encoding="utf-8").strip()))
        except OSError:
            pass
    sh = Path(xd) if xd else home / ".local/share"
    bdirs, roots = [sh / "chaos-engine/bin"], [sh / "chaos-engine/python"]
    if uv_py := os.environ.get("UV_PYTHON_INSTALL_DIR", "").strip():
        roots.insert(0, Path(uv_py))
    if la:
        bdirs.extend([Path(la) / "chaos-engine/bin", Path(la) / "ce/bin"])
        roots.extend([Path(la) / "chaos-engine/python", Path(la) / "ce/py"])
    for bd in bdirs:
        for exe in ("python3", "python", "python.exe"):
            add(bd / exe)
    for rt in roots:
        if _is_dir_safe(rt):
            for exe in ("python.exe", "python3", "python"):
                try:
                    matches = sorted(rt.rglob(exe))
                except OSError:
                    continue
                for m in matches:
                    add(m)
    return found

def discover_python() -> list[str] | None:
    cmds = [[sys.executable], *_managed_python_candidates()]
    for n in ("python3", "python"):
        if w := shutil.which(n):
            cmds.append([w])
    if py := shutil.which("py"):
        cmds.append([py, "-3"])
    probe = "import sys; raise SystemExit(0 if sys.version_info >= (3, 14) else 1)"
    for c in cmds:
        try:
            if subprocess.run([*c, "-c", probe], check=False, capture_output=True).returncode == 0:
                return c
        except OSError:
            continue
    return None

def _user_data_dir() -> Path:
    override = os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    home_raw = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    home = Path(os.path.expandvars(os.path.expanduser(home_raw))) if home_raw else Path.home()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = Path(os.path.expandvars(os.path.expanduser(base))) if base else home / "AppData" / "Local"
        return root / "chaos-engine"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "chaos-engine"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    root = Path(os.path.expandvars(os.path.expanduser(xdg))) if xdg else home / ".local" / "share"
    return root / "chaos-engine"

def _project_from_tool_args(argv: list[str]) -> Path | None:
    for idx, arg in enumerate(argv):
        raw = ""
        if arg == "--project" and idx + 1 < len(argv):
            raw = argv[idx + 1]
        elif arg.startswith("--project="):
            raw = arg.split("=", 1)[1]
        if raw.strip():
            try:
                return Path(raw).expanduser().resolve()
            except OSError:
                return Path(raw).expanduser()
    env_proj = os.environ.get("CHAOS_ENGINE_PROJECT_DIR", "").strip()
    if env_proj:
        try:
            cand = Path(env_proj).expanduser().resolve()
            if cand.is_dir():
                return cand
        except OSError:
            return None
    return None

def _git_main_root(start: Path) -> Path | None:
    git_exe = shutil.which("git")
    if not git_exe:
        return None
    try:
        res = subprocess.run([git_exe, "-C", str(start), "rev-parse", "--git-common-dir"], capture_output=True, text=True, check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        common = Path(res.stdout.strip())
        if not common.is_absolute():
            common = (start / common).resolve()
        return common.parent.resolve()
    except OSError:
        return None

def resolve_tool_py(project: Path | None = None, *, here: Path | None = None) -> Path | None:
    """Resolve `tool.py` along project `.chaos-engine/tool.py` -> git_main_root -> active_user_payload."""
    start: Path | None = project
    try:
        if start is None:
            start = Path.cwd()
        start = start.resolve()
    except OSError:
        pass
    if start is not None:
        for cand in (start, *start.parents):
            overlay_tool = cand / ".chaos-engine" / "tool.py"
            if _is_file_safe(overlay_tool):
                return overlay_tool
        for cand in (start, *start.parents):
            src_tool = cand / "harness" / "tool.py"
            if _is_file_safe(src_tool):
                return src_tool
        main_root = _git_main_root(start)
        if main_root is not None:
            for rel in ((".chaos-engine", "tool.py"), ("harness", "tool.py")):
                cand = main_root.joinpath(*rel)
                if _is_file_safe(cand):
                    return cand
    env_tool = os.environ.get("CHAOS_ENGINE_TOOL_PY", "").strip()
    if env_tool:
        p = Path(env_tool).expanduser()
        if _is_file_safe(p):
            return p
    env_payload = os.environ.get("CHAOS_ENGINE_USER_PAYLOAD", "").strip()
    if env_payload:
        p = Path(env_payload).expanduser() / "tool.py"
        if _is_file_safe(p):
            return p
    udata = _user_data_dir()
    current = udata / "current" / "tool.py"
    if _is_file_safe(current):
        return current
    payload_dir = udata / "payload"
    receipt = udata / "user-receipt.json"
    if _is_file_safe(receipt):
        try:
            doc = json.loads(receipt.read_text(encoding="utf-8"))
            commit = doc.get("commit") if isinstance(doc, dict) else None
            if isinstance(commit, str):
                commit = commit.strip()
                if (
                    re.fullmatch(r"[A-Za-z0-9._-]+", commit)
                    and commit not in {".", ".."}
                    and not commit.endswith(".")
                ):
                    base_real = payload_dir.resolve()
                    commit_dir = payload_dir / commit
                    if not _is_link_or_junction(commit_dir) and _is_dir_safe(commit_dir):
                        cand = commit_dir / "tool.py"
                        if _is_contained_file(cand, base_real):
                            return cand
        except (OSError, json.JSONDecodeError, ValueError):
            pass
    if _is_dir_safe(payload_dir):
        items: list[tuple[float, Path]] = []
        try:
            base_real = payload_dir.resolve()
            for p in payload_dir.iterdir():
                try:
                    if _is_link_or_junction(p) or not _is_dir_safe(p):
                        continue
                    tp = p / "tool.py"
                    if _is_contained_file(tp, base_real):
                        items.append((p.stat().st_mtime, tp))
                except OSError:
                    continue
        except OSError:
            items = []
        if items:
            items.sort(key=lambda item: item[0], reverse=True)
            return items[0][1]
    if here is not None:
        repo_tool = here.parent / "harness" / "tool.py"
        if _is_file_safe(repo_tool):
            return repo_tool
    return None

def main() -> int:
    here = Path(__file__).resolve().parent
    argv = sys.argv[1:]
    if argv and argv[0] in {"tool", "delegation"}:
        tool_args = argv[1:] if argv[0] == "tool" else argv
        tool_py = resolve_tool_py(_project_from_tool_args(tool_args), here=here)
        if tool_py is None:
            sys.stderr.write("ChaosEngine tool.py not found in .chaos-engine/, git main root, or active user payload. fix-next: run chaos-engine install.\n")
            return 1
        py = discover_python()
        if py is None:
            sys.stderr.write("ChaosEngine requires Python 3.14 or newer. fix-next: install Python 3.14+ or rerun the ChaosEngine installer.\n")
            return 1
        return int(subprocess.run([*py, str(tool_py), *tool_args], check=False).returncode)
    name = target_for(argv)
    target = here / name
    if not target.is_file():
        repo_inst = here.parent / "installer" / name
        target = repo_inst if repo_inst.is_file() else here.parent / name
    if not target.is_file():
        sys.stderr.write(f"chaosengine-harness: {name} is missing beside the console entry\n")
        return 1
    if name == "install.py":
        if sys.version_info < (3, 14) and (py := discover_python()) is not None:
            return int(subprocess.run([*py, str(target), *argv], check=False).returncode)
        sys.argv = [str(target), *argv]
        try:
            runpy.run_path(str(target), run_name="__main__")
        except SystemExit as exc:
            return 0 if exc.code in (None, 0) else (exc.code if isinstance(exc.code, int) else 1)
        return 0
    py = discover_python()
    if py is None:
        sys.stderr.write("ChaosEngine requires Python 3.14 or newer. fix-next: install Python 3.14+ or rerun the ChaosEngine installer.\n")
        return 1
    return int(subprocess.run([*py, str(target), *bootstrap_args(argv, os.getcwd())], check=False).returncode)

if __name__ == "__main__":
    raise SystemExit(main())
