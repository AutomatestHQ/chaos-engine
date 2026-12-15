#!/usr/bin/env python3
"""Managed Python 3.14 discovery/provisioning, version-aware bootstrap selection, and workspace sweep (#906)."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path
from typing import Any

FLOOR_PYTHON = (3, 14)
DEFAULT_REPOSITORY = "ShaftHQ/chaosengine-harness"
_PRUNE_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "target", "__pycache__"})
_VERSION_RE = re.compile(r"(\d+)")
_EMBEDDED_VERSION_RE = re.compile(r"""_EMBEDDED_VERSION\s*=\s*["']([^"']+)["']""")
_PROJECT_SCOPE_PIN_RE = re.compile(r"""(?m)^\s*scope\s*=\s*["']project["']""")
_INSTALL_SECTION_RE = re.compile(r"""(?m)^\s*\[([^\]]+)\]\s*$""")


def _is_windows_stub(candidate: str) -> bool:
    return "\\microsoft\\windowsapps\\" in candidate.replace("/", "\\").lower()


def _safe_home() -> Path | None:
    try:
        from runtime import user_paths

        return user_paths.home_dir()
    except Exception:  # noqa: BLE001
        pass
    for key in ("CHAOS_ENGINE_USER_HOME", "HOME", "USERPROFILE"):
        raw = os.environ.get(key, "").strip()
        if raw:
            return Path(os.path.expandvars(os.path.expanduser(raw)))
    expanded = os.path.expanduser("~")
    return Path(expanded) if expanded and expanded != "~" else None


def _state_dirs(project: Path | None = None) -> list[Path]:
    dirs: list[Path] = []
    if project is not None:
        dirs.append(Path(project) / ".chaos-engine-state")
    if override := os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip():
        dirs.append(Path(override))
        return dirs
    home = _safe_home()
    if os.name == "nt":
        if local := os.environ.get("LOCALAPPDATA", "").strip():
            dirs.append(Path(local) / "chaos-engine" / "state")
        if home is not None:
            dirs.append(home / "AppData" / "Local" / "chaos-engine" / "state")
    elif sys.platform == "darwin" and home is not None:
        dirs.append(home / "Library" / "Application Support" / "chaos-engine" / "state")
    if xdg := os.environ.get("XDG_STATE_HOME", "").strip():
        dirs.append(Path(xdg) / "chaos-engine")
    if home is not None:
        dirs.append(home / ".local" / "state" / "chaos-engine")
    return dirs


def _data_dirs() -> list[Path]:
    if override := os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip():
        return [Path(override)]
    dirs: list[Path] = []
    home = _safe_home()
    if os.name == "nt":
        if local := os.environ.get("LOCALAPPDATA", "").strip():
            dirs.append(Path(local) / "chaos-engine")
        if home is not None:
            dirs.append(home / "AppData" / "Local" / "chaos-engine")
    elif sys.platform == "darwin" and home is not None:
        dirs.append(home / "Library" / "Application Support" / "chaos-engine")
    if xdg := os.environ.get("XDG_DATA_HOME", "").strip():
        dirs.append(Path(xdg) / "chaos-engine")
    if home is not None:
        dirs.append(home / ".local" / "share" / "chaos-engine")
    return dirs


def _python_ok(executable: str, runner: Any = subprocess.run) -> bool:
    if not executable or _is_windows_stub(executable):
        return False
    exe_path = Path(executable)
    if not exe_path.is_file():
        return False
    try:
        if os.path.realpath(executable) == os.path.realpath(sys.executable):
            return sys.version_info >= FLOOR_PYTHON
        res = runner(  # nosec B603 - fixed probe on candidate Python interpreter
            [executable, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 14) else 1)"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return int(getattr(res, "returncode", 1)) == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _find_uv() -> str | None:
    for data_root in _data_dirs():
        for name in ("uv.exe", "uv"):
            cand = data_root / "bin" / name
            if cand.is_file():
                return str(cand)
    return shutil.which("uv")


def _stamp_hook_python(python_exe: str, project: Path | None = None) -> None:
    targets = _state_dirs(project)
    primary_user = _state_dirs(None)[:1]
    wrote = False
    for st in targets:
        if not (st.is_dir() or st in primary_user):
            continue
        try:
            st.mkdir(parents=True, exist_ok=True)
            (st / "hook-python").write_text(python_exe + "\n", encoding="utf-8")
            wrote = True
        except OSError:
            continue
    if not wrote and targets:
        try:
            targets[0].mkdir(parents=True, exist_ok=True)
            (targets[0] / "hook-python").write_text(python_exe + "\n", encoding="utf-8")
        except OSError:
            pass


def discover_or_provision_python_314(
    project: Path | None = None,
    *,
    auto_install: bool = True,
    runner: Any = subprocess.run,
) -> str | None:
    """Resolve a Python >= 3.14 interpreter, provisioning via managed `uv` when absent."""
    candidates: list[str] = []
    seen: set[str] = set()

    def add(path_str: str) -> None:
        cleaned = str(path_str or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            candidates.append(cleaned)

    for st in _state_dirs(project):
        ptr = st / "hook-python"
        try:
            if ptr.is_file() and not ptr.is_symlink():
                add(ptr.read_text(encoding="utf-8").strip())
        except OSError:
            pass

    for d in _data_dirs():
        for exe in ("python3.14", "python3", "python", "python.exe"):
            add(str(d / "bin" / exe))
        py_root = d / "python"
        if py_root.is_dir():
            for exe in ("python.exe", "python3", "python"):
                for match in sorted(py_root.rglob(exe)):
                    add(str(match))

    if uv_py := os.environ.get("UV_PYTHON_INSTALL_DIR", "").strip():
        uv_root = Path(uv_py)
        if uv_root.is_dir():
            for exe in ("python.exe", "python3", "python"):
                for match in sorted(uv_root.rglob(exe)):
                    add(str(match))

    for name in ("python3.14", "python3", "python"):
        if w := shutil.which(name):
            add(w)

    uv_bin = _find_uv()
    if uv_bin:
        try:
            found = runner(  # nosec B603
                [uv_bin, "python", "find", "3.14"],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if int(getattr(found, "returncode", 1)) == 0 and getattr(found, "stdout", "").strip():
                add(found.stdout.strip().splitlines()[0].strip())
        except (OSError, subprocess.SubprocessError):
            pass

    for cand in candidates:
        if _python_ok(cand, runner=runner):
            return cand

    if auto_install and uv_bin:
        try:
            inst = runner(  # nosec B603
                [uv_bin, "python", "install", "3.14", "--no-progress"],
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
            )
            if int(getattr(inst, "returncode", 1)) == 0:
                found = runner(  # nosec B603
                    [uv_bin, "python", "find", "3.14"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                resolved = getattr(found, "stdout", "").strip().splitlines()[0].strip() if getattr(found, "stdout", "").strip() else ""
                if resolved and _python_ok(resolved, runner=runner):
                    _stamp_hook_python(resolved, project)
                    return resolved
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def parse_version_tuple(raw: str) -> tuple[int, ...]:
    """Parse dot-separated numeric version components for monotonic ordering."""
    cleaned = str(raw or "").strip()
    if not cleaned:
        return ()
    return tuple(int(m.group(1)) for m in _VERSION_RE.finditer(cleaned))


def bootstrap_embedded_version(path: Path) -> tuple[int, ...]:
    """Read `_EMBEDDED_VERSION` from a bootstrap.py file (or adjacent VERSION)."""
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:32768]
    except OSError:
        return ()
    match = _EMBEDDED_VERSION_RE.search(head)
    if match:
        return parse_version_tuple(match.group(1))
    ver_file = path.parent.parent / "VERSION" if path.parent.name == "installer" else path.parent / "VERSION"
    if ver_file.is_file():
        return parse_version_tuple(ver_file.read_text(encoding="utf-8", errors="replace"))
    return ()


def _user_payload_bootstraps(data_root: Path) -> list[Path]:
    cands: list[Path] = []
    receipt = data_root / "user-receipt.json"
    if receipt.is_file() and not receipt.is_symlink():
        try:
            doc = json.loads(receipt.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        commit = str(doc.get("commit", "")).strip() if isinstance(doc, dict) else ""
        if commit:
            cands.append(data_root / "payload" / commit / "installer" / "bootstrap.py")
            cands.append(data_root / "payload" / commit / "bootstrap.py")
    cands.append(data_root / "current" / "bootstrap.py")
    return cands


def _resolve_real_bootstrap(path: Path) -> Path:
    if path.parent.name != "installer":
        nested = path.parent / "installer" / "bootstrap.py"
        if nested.is_file() and not nested.is_symlink():
            return nested
    return path


def select_newest_bootstrap(
    installed_root: Path,
    project: Path,
    *,
    user_payload: Path | None = None,
) -> Path | None:
    """Return the highest-version `bootstrap.py` across user payload, checkout, and overlay."""
    candidates: list[Path] = []
    if user_payload is not None:
        candidates.extend([user_payload / "bootstrap.py", user_payload / "installer" / "bootstrap.py"])
    elif os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip() or (
        installed_root.name == ".chaos-engine"
        and ((installed_root / "VERSION").is_file() or not (installed_root / "bootstrap.py").is_file())
    ):
        for data_root in _data_dirs():
            candidates.extend(_user_payload_bootstraps(data_root))
    candidates.extend(
        [
            project / "installer" / "bootstrap.py",
            project / "bootstrap.py",
            installed_root / "bootstrap.py",
            project / ".chaos-engine" / "bootstrap.py",
        ]
    )
    existing: list[tuple[tuple[int, ...], int, Path]] = []
    seen: set[Path] = set()
    for idx, cand in enumerate(candidates):
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved in seen or not cand.is_file() or cand.is_symlink():
            continue
        seen.add(resolved)
        existing.append((bootstrap_embedded_version(cand), -idx, cand))
    if not existing:
        for cand in (
            Path(__file__).resolve().parents[2] / "installer" / "bootstrap.py",
            Path(__file__).resolve().parents[1] / "bootstrap.py",
        ):
            try:
                if cand.is_file() and not cand.is_symlink():
                    return cand
            except OSError:
                continue
        return None
    existing.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return existing[0][2]


def has_fallback_target(installed_root: Path) -> bool:
    """True when `installed_root` or user-scope payload can serve a consumer fallback upgrade."""
    if (installed_root / "bootstrap.py").is_file():
        return True
    if (installed_root / "VERSION").is_file():
        return any((d / "user-receipt.json").is_file() for d in _data_dirs())
    return False


def maintain_local_fallback_command(
    installed_root: Path,
    project: Path,
    python_exe: str,
) -> list[str]:
    """Build a non-fatal fallback command for `kind: local` consumer installs missing local snapshots."""
    for data_root in _data_dirs():
        receipt = data_root / "user-receipt.json"
        if receipt.is_file():
            boot = next((c for c in _user_payload_bootstraps(data_root) if c.is_file() and not c.is_symlink()), None)
            if boot is None:
                boot = select_newest_bootstrap(installed_root, project, user_payload=data_root / "current")
            if boot is not None:
                return [
                    python_exe,
                    str(boot),
                    "--project",
                    str(project),
                    "--repository",
                    DEFAULT_REPOSITORY,
                ]
    boot = select_newest_bootstrap(installed_root, project)
    if boot is not None:
        return [
            python_exe,
            str(boot),
            "--project",
            str(project),
            "--repository",
            DEFAULT_REPOSITORY,
        ]
    return [
        python_exe,
        str(installed_root / "install.py"),
        "install",
        "--project",
        str(project),
        "--repository",
        DEFAULT_REPOSITORY,
    ]


def has_intentional_project_scope_pin(project: Path) -> bool:
    """True when project config explicitly pins `install.scope = \"project\"`."""
    for name in (".chaos-engine.toml", ".chaos-engine.local.toml"):
        cfg = Path(project) / name
        if not cfg.is_file() or cfg.is_symlink():
            continue
        try:
            text = cfg.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        in_install = False
        for line in text.splitlines():
            sec = _INSTALL_SECTION_RE.match(line)
            if sec:
                in_install = sec.group(1).strip() == "install"
                continue
            if in_install and _PROJECT_SCOPE_PIN_RE.match(line):
                return True
    return False


def _matches_keep(repo: Path, patterns: tuple[str, ...]) -> bool:
    posix = repo.as_posix()
    name = repo.name
    try:
        repo_resolved = repo.resolve()
    except OSError:
        repo_resolved = repo
    for pat in patterns:
        p = str(pat).strip()
        if not p:
            continue
        if fnmatch.fnmatch(posix, p) or fnmatch.fnmatch(name, p):
            return True
        if not any(ch in p for ch in "*?["):
            try:
                if Path(p).expanduser().resolve() == repo_resolved:
                    return True
            except OSError:
                continue
    return False


def discover_overlay_workspaces(scan_root: Path) -> list[Path]:
    """Walk `scan_root` returning repos with `.chaos-engine/`, pruning build/backup trees."""
    root = Path(scan_root).expanduser().resolve()
    found: list[Path] = []
    if not root.is_dir():
        return found
    for current, dirs, _files in os.walk(root):
        dirs[:] = sorted(
            d for d in dirs
            if d not in _PRUNE_DIRS
            and not d.startswith(".Trash")
            and not d.startswith(".chaos-engine.backup")
        )
        cur_path = Path(current)
        if ".chaos-engine" in dirs:
            found.append(cur_path)
            dirs.remove(".chaos-engine")
    return found


def sweep_workspaces(
    scan_root: Path,
    *,
    migrate_to_user: bool = False,
    keep_projects: tuple[str, ...] = (),
    dry_run: bool = False,
    yes: bool = False,
    runner: Any = subprocess.run,
    bootstrap_path: Path | None = None,
    repository: str = DEFAULT_REPOSITORY,
    branch: str = "main",
) -> dict[str, object]:
    """Scan a workspace root and selectively upgrade kept project overlays or migrate others."""
    workspaces = discover_overlay_workspaces(scan_root)
    py314 = sys.executable if sys.version_info >= FLOOR_PYTHON else (discover_or_provision_python_314(auto_install=False, runner=runner) or sys.executable)
    boot = bootstrap_path or select_newest_bootstrap(Path(__file__).resolve().parents[1], Path(scan_root))
    summary: dict[str, object] = {
        "scanRoot": str(Path(scan_root).resolve()),
        "dryRun": bool(dry_run),
        "upgraded": [],
        "migrated": [],
        "skipped": [],
        "failed": [],
    }
    if boot is None or not boot.is_file():
        summary["error"] = "bootstrap.py not found"
        return summary
    boot = _resolve_real_bootstrap(boot)

    temp_dir = Path(tempfile.mkdtemp(prefix="ce-sweep-bootstrap-"))
    staged_bootstrap = temp_dir / "bootstrap.py"
    try:
        shutil.copy2(boot, staged_bootstrap)
        for ws in workspaces:
            pinned = has_intentional_project_scope_pin(ws) or _matches_keep(ws, keep_projects)
            action = "upgrade-project" if pinned else ("migrate-to-user" if migrate_to_user else "upgrade-project")
            if dry_run:
                bucket = "upgraded" if action == "upgrade-project" else "migrated"
                summary[bucket].append(str(ws))  # type: ignore[union-attr]
                continue
            cmd = [py314, str(staged_bootstrap), "--project", str(ws), "--repository", repository, "--branch", branch]
            if action == "upgrade-project":
                cmd.extend(["--scope", "project"])
            else:
                cmd.extend(["--scope", "user", "--migrate-to-user"])
            if yes:
                cmd.append("--yes")
            try:
                completed = runner(  # nosec B603 - staged owned bootstrap + fixed flags
                    cmd,
                    cwd=ws,
                    check=False,
                    stdin=subprocess.DEVNULL if yes else None,
                )
                rc = int(getattr(completed, "returncode", 1))
                if rc == 0:
                    bucket = "upgraded" if action == "upgrade-project" else "migrated"
                    summary[bucket].append(str(ws))  # type: ignore[union-attr]
                else:
                    summary["failed"].append({"path": str(ws), "returncode": rc, "action": action})  # type: ignore[union-attr]
            except Exception as exc:  # noqa: BLE001 - isolate single-workspace errors per #906 REQ-4
                summary["failed"].append({"path": str(ws), "error": str(exc), "action": action})  # type: ignore[union-attr]
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return summary
