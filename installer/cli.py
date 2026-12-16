"""Console entry for the chaosengine-harness CLI."""
from __future__ import annotations

import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

INSTALL_COMMANDS = frozenset(
    {"install", "status", "doctor", "rollback", "uninstall", "repair", "addons", "init", "upgrade", "bundle", "cache", "explain", "verify", "restore-edits"}
)
DEFAULT_REPOSITORY = "ShaftHQ/chaos-engine"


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


def _managed_python_candidates() -> list[list[str]]:
    found, seen = [], set()
    add = lambda c: (seen.add(str(c)), found.append([str(c)])) if str(c) not in seen and c.is_file() else None
    home = Path.home()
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
        if rt.is_dir():
            for exe in ("python.exe", "python3", "python"):
                for m in sorted(rt.rglob(exe)):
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
        if subprocess.run([*c, "-c", probe], check=False, capture_output=True).returncode == 0:
            return c
    return None


def main() -> int:
    here = Path(__file__).resolve().parent
    argv = sys.argv[1:]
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
