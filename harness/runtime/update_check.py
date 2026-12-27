"""Session-start release check.
A newer release is reported and left unapplied until the caller confirms.
A failed fetch does not raise and does not change files.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
_RELEASE = "https://api.github.com/repos/AutomatestHQ/chaos-engine/releases/latest"
_VERSION = re.compile(r"^v?(\d+(?:\.\d+)*)$")
def _parts(value: str) -> tuple[int, ...] | None:
    match = _VERSION.fullmatch(value.strip())
    if match is None:
        return None
    return tuple(int(part) for part in match.group(1).split("."))
def _version_file() -> Path:
    """VERSION stays at the package root. A harness/ checkout is one level deeper."""
    tree = Path(__file__).resolve().parents[1]
    direct = tree / "VERSION"
    if direct.is_file() or tree.name != "harness":
        return direct
    return tree.parent / "VERSION"
def _installed_text(version_file: Path | None) -> str:
    path = version_file or _version_file()
    try:
        from runtime.version_resolver import resolve_version
        root = path.parent if path.name == "VERSION" else path
        resolved = resolve_version(root)
        if resolved.version:
            return resolved.version
    except Exception:
        pass
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
def _default_fetcher(timeout: float = 1.5, *, include_meta: bool = False) -> str | dict[str, str]:
    import urllib.request
    request = urllib.request.Request(
        _RELEASE,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "chaosengine-update-check",
        },
    )
    with urllib.request.urlopen(request, timeout=min(1.5, float(timeout))) as response:  # nosec B310 - fixed GitHub releases URL
        payload = json.loads(response.read().decode("utf-8"))
    tag = payload.get("tag_name") if isinstance(payload, dict) else None
    if not isinstance(tag, str) or not tag.strip():
        raise ValueError("release tag missing")
    if include_meta:
        commit = str(payload.get("target_commitish") or "").strip() if isinstance(payload, dict) else ""
        return {"tag_name": tag.strip(), "target_commitish": commit}
    return tag.strip()
def _parsed(payload: object) -> tuple[str, object, dict, str]:
    if isinstance(payload, str):
        return payload.strip(), None, {}, ""
    if isinstance(payload, dict):
        version = str(payload.get("version") or payload.get("tag_name") or "").strip()
        files = payload.get("files")
        commit = str(payload.get("target_commitish") or payload.get("commit") or "").strip()
        return version, payload.get("root"), files if isinstance(files, dict) else {}, commit
    return "", None, {}, ""
_HEX_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
def read_release_meta(root: Path | None) -> dict[str, str]:
    if root is None:
        return {}
    import stat as _stat
    for cand in (Path(root) / "RELEASE_META.json", Path(root) / ".chaos-engine" / "RELEASE_META.json"):
        if cand.is_symlink():
            continue
        fd = -1
        try:
            fd = os.open(str(cand), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            st = os.fstat(fd)
            if not _stat.S_ISREG(st.st_mode) or st.st_size > 65536:
                continue
            doc = json.loads(os.read(fd, 65537).decode("utf-8"))
            if isinstance(doc, dict):
                return {k: str(v).strip() for k, v in doc.items() if isinstance(v, (str, int, float))}
        except (OSError, UnicodeError, ValueError):
            continue
        finally:
            if fd >= 0:
                os.close(fd)
    return {}
def _commits_match(installed_commit: str, target_commit: str) -> bool:
    ic = (installed_commit or "").strip().casefold()
    tc = (target_commit or "").strip().casefold()
    if not _HEX_COMMIT_RE.fullmatch(ic) or not _HEX_COMMIT_RE.fullmatch(tc):
        return False
    return ic == tc or ic.startswith(tc) or tc.startswith(ic)
def _apply_files(root: object, files: dict) -> None:
    if not root or not files:
        return
    base = Path(str(root)).resolve()
    if not base.is_dir():
        return
    for name, content in files.items():
        relative = Path(str(name))
        if relative.is_absolute() or any(part == ".." for part in relative.parts):
            continue
        target = (base / relative).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
def session_start_update_check(
    fetcher: Callable[[], object] | None = None,
    installed_version: str | None = None,
    confirm: bool = False,
    *,
    installed: str | None = None,
    apply: Callable[[str], None] | None = None,
    version_file: Path | None = None,
) -> str:
    """Report whether a newer ChaosEngine release exists.
    ``up-to-date`` leaves files untouched. A failed fetch returns
    ``update check failed``. ``update confirmed`` is returned only after
    ``apply`` runs or a confirmed payload's files are written.
    """
    current = installed if installed is not None else installed_version
    if current is None:
        current = _installed_text(version_file)
    try:
        payload = (lambda: _default_fetcher(include_meta=True))() if fetcher is None else fetcher()
        remote, root, files, target_commit = _parsed(payload)
        meta_path = version_file if version_file is not None else _version_file()
        meta_root = meta_path.parent if meta_path.name == "VERSION" else meta_path
        if target_commit and meta_root is not None:
            installed_commit = read_release_meta(meta_root).get("commit", "")
            if _commits_match(installed_commit, target_commit):
                return "up-to-date"
        current_parts = _parts(str(current))
        remote_parts = _parts(remote)
        if current_parts is None or remote_parts is None:
            raise ValueError("unreadable version")
    except Exception:
        return "update check failed"
    if remote_parts <= current_parts:
        return "up-to-date"
    if not confirm:
        return f"update available: {remote}"
    try:
        if apply is not None:
            apply(remote)
        elif files:
            _apply_files(root, files)
        else:
            return f"update available: {remote}"
    except Exception:
        return "update check failed"
    return f"update confirmed: {remote}"
_MAX_RECORDED_SESSIONS = 64
def format_update_offer(status: str, installed: str = "") -> str:
    """Return a non-intrusive update offer when behind latest, else empty string."""
    if not isinstance(status, str) or not status.startswith("update available:"):
        return ""
    remote = status.split(":", 1)[1].strip()
    current_note = f" (current {installed})" if installed else ""
    return (
        f"Chaos Engine update available: {remote}{current_note}. "
        "Run `chaos-engine upgrade`, `chaosengine-harness upgrade`, `tool.py upgrade`, or "
        "`curl -fsSL https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install | sh` "
        "to update (auto-apply is opt-in only)."
    )
def daily_update_check_once(
    state_root: Path,
    *,
    fetcher: Callable[[], object] | None = None,
    installed_version: str | None = None,
    confirm: bool = False,
    installed: str | None = None,
    apply: Callable[[str], None] | None = None,
    version_file: Path | None = None,
    timeout_seconds: float = 1.5,
    today: str | None = None,
) -> str:
    """Run release check at most once per local calendar day under user ``state_root``."""
    marker_path = Path(state_root) / "update-check-daily.json"
    day_key = (today or time.strftime("%Y-%m-%d", time.localtime())).strip()
    if marker_path.is_file() and not marker_path.is_symlink():
        try:
            loaded = json.loads(marker_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and str(loaded.get("date") or "") == day_key:
                return "skipped"
        except (OSError, UnicodeError, json.JSONDecodeError):
            pass
    active_fetcher = fetcher if fetcher is not None else (lambda: _default_fetcher(timeout=timeout_seconds, include_meta=True))
    status = session_start_update_check(
        fetcher=active_fetcher,
        installed_version=installed_version,
        confirm=confirm,
        installed=installed,
        apply=apply,
        version_file=version_file,
    )
    current = installed if installed is not None else (installed_version or _installed_text(version_file))
    try:
        from runtime import atomic_io
        atomic_io.atomic_write_json(marker_path, {"date": day_key, "ts": round(time.time(), 3), "status": status, "installed": current}, indent=None, fsync=False)
    except OSError:
        pass
    return status
def session_update_check_once(
    session_id: str,
    state_root: Path,
    *,
    fetcher: Callable[[], object] | None = None,
    installed_version: str | None = None,
    confirm: bool = False,
    installed: str | None = None,
    apply: Callable[[str], None] | None = None,
    version_file: Path | None = None,
) -> str:
    """Run ``session_start_update_check`` at most once per ``session_id`` under ``state_root``."""
    sid = str(session_id or "").strip()
    marker_path = Path(state_root) / "update-check-sessions.json"
    key = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:16] if sid else ""
    recorded: dict[str, dict[str, object]] = {}
    if key and marker_path.is_file():
        try:
            loaded = json.loads(marker_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                recorded = {str(k): v for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, UnicodeError, json.JSONDecodeError):
            recorded = {}
        if key in recorded:
            return "skipped"
    status = session_start_update_check(
        fetcher=fetcher,
        installed_version=installed_version,
        confirm=confirm,
        installed=installed,
        apply=apply,
        version_file=version_file,
    )
    if key:
        try:
            marker_path.parent.mkdir(parents=True, exist_ok=True)
            recorded[key] = {"ts": round(time.time(), 3), "status": status}
            if len(recorded) > _MAX_RECORDED_SESSIONS:
                ordered = sorted(
                    recorded.items(),
                    key=lambda item: float(item[1].get("ts", 0.0)) if isinstance(item[1].get("ts"), (int, float)) else 0.0,
                )
                recorded = dict(ordered[-_MAX_RECORDED_SESSIONS:])
            from runtime import atomic_io
            atomic_io.atomic_write_json(marker_path, recorded, indent=None, fsync=False)
        except OSError:
            pass
    return status
def _load_user_paths(installed_root: Path):
    try:
        from runtime import user_paths
        return user_paths
    except Exception:
        pass
    try:
        from runtime._loader import load_module
    except Exception:
        load_module = None
    for cand in (
        Path(__file__).resolve().with_name("user_paths.py"),
        installed_root / "runtime" / "user_paths.py",
        installed_root / "harness" / "runtime" / "user_paths.py",
        installed_root / "user_paths.py",
    ):
        if cand.is_file() and load_module is not None:
            try:
                return load_module("_chaos_engine_up_cli", cand)
            except Exception:
                pass
            break
    return None
def _default_state_root(installed_root: Path, project: Path) -> Path:
    up = _load_user_paths(installed_root)
    if up is not None and hasattr(up, "workspace_state_dir"):
        try:
            return Path(up.workspace_state_dir(project))
        except Exception:
            pass
    return project / ".chaos-engine-state"
def _resolve_cli_session_id(installed_root: Path, resolved_state: Path, explicit: str) -> str:
    sid = str(explicit or "").strip()
    if sid:
        return sid
    up = _load_user_paths(installed_root)
    if up is not None and hasattr(up, "resolve_env_session_id"):
        try:
            sid = str(up.resolve_env_session_id() or "").strip()
        except Exception:
            sid = ""
        if sid:
            return sid
    latest_path = resolved_state / "sessions" / "latest"
    if latest_path.is_file():
        try:
            sid = latest_path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            sid = ""
        if sid:
            return sid
    return f"ppid:{os.getppid()}"
def format_payload_reload_notice(info: dict[str, object] | None) -> str:
    """One-line session-start notice when user payload lags origin/main (never auto-applies)."""
    if not isinstance(info, dict):
        return ""
    status = str(info.get("status") or "").strip()
    installed = str(info.get("installed") or "").strip()[:12]
    origin = str(info.get("origin") or "").strip()[:12]
    if not installed or not origin:
        return ""
    if status == "payload-diverged":
        return (
            f"ChaosEngine payload notice: installed user payload ({installed}) diverged from "
            f"origin/main ({origin}); run `tool.py upgrade --scope user` and reload session when ready (never auto-applies)."
        )
    behind = info.get("behind")
    if status == "payload-behind" and isinstance(behind, int) and behind > 0:
        return (
            f"ChaosEngine payload notice: installed user payload ({installed}) is {behind} commit(s) behind "
            f"origin/main ({origin}) with hook/runtime changes; run `tool.py upgrade --scope user` and reload session when ready (never auto-applies)."
        )
    return ""
def _resolve_user_receipt_path(installed_root: Path, explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    env_receipt = os.environ.get("CHAOS_ENGINE_USER_RECEIPT", "").strip()
    if env_receipt:
        return Path(os.path.expandvars(os.path.expanduser(env_receipt)))
    up = _load_user_paths(installed_root)
    if up is not None and hasattr(up, "data_dir"):
        try:
            return Path(up.data_dir()) / "user-receipt.json"
        except Exception:
            pass
    return None
_COMMIT_ISH_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._/-]{3,127}$")
def payload_freshness_notice(
    project: Path | None = None,
    *,
    receipt_path: Path | None = None,
    source_repo: Path | None = None,
) -> dict[str, object] | None:
    """Detect whether installed user-receipt.json lags origin/main on hook/runtime paths (never fetches or applies)."""
    import subprocess  # nosec B404 - fixed git argv, no shell.
    installed_root = Path(__file__).resolve().parents[1]
    target_receipt = _resolve_user_receipt_path(installed_root, receipt_path)
    if target_receipt is None or not target_receipt.is_file():
        return None
    try:
        doc = json.loads(target_receipt.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    installed = str(doc.get("commit") or "").strip()
    if not installed or ".." in installed or _COMMIT_ISH_RE.fullmatch(installed) is None:
        return None
    repo_root: Path | None = None
    for cand in (
        source_repo,
        project,
        Path(str(doc.get("source") or doc.get("repo") or "").strip())
        if str(doc.get("source") or doc.get("repo") or "").strip()
        else None,
    ):
        if cand is None:
            continue
        p = Path(cand)
        if (p / ".git").exists() and (p / "harness" / "hooks").is_dir():
            repo_root = p
            break
    if repo_root is None or not (repo_root / ".git").exists():
        return None
    try:
        origin_res = subprocess.run(  # nosec B404,B603 - fixed git argv, no shell.
            ["git", "-C", str(repo_root), "rev-parse", "--verify", "origin/main"],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if origin_res.returncode != 0:
        return None
    origin = origin_res.stdout.strip()
    if not origin or origin == installed or ".." in origin or origin.startswith("-"):
        return None
    try:
        anc_res = subprocess.run(  # nosec B603 - fixed git argv, no shell.
            ["git", "-C", str(repo_root), "merge-base", "--is-ancestor", installed, origin],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if anc_res.returncode == 1:
        return {
            "status": "payload-diverged",
            "installed": installed,
            "origin": origin,
            "behind": None,
            "changed_paths": True,
            "repo": str(repo_root),
        }
    if anc_res.returncode != 0:
        return None
    try:
        count_res = subprocess.run(  # nosec B603 - fixed git argv, no shell.
            ["git", "-C", str(repo_root), "rev-list", "--count", f"{installed}..{origin}", "--"],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
        diff_res = subprocess.run(  # nosec B603 - fixed git argv, no shell.
            [
                "git",
                "-C",
                str(repo_root),
                "diff",
                "--quiet",
                f"{installed}..{origin}",
                "--",
                "harness/hooks",
                "harness/runtime",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if count_res.returncode != 0 or diff_res.returncode not in {0, 1}:
        return None
    try:
        behind = int(count_res.stdout.strip() or "0")
    except ValueError:
        return None
    if behind <= 0 or diff_res.returncode == 0:
        return None
    return {
        "status": "payload-behind",
        "installed": installed,
        "origin": origin,
        "behind": behind,
        "changed_paths": True,
        "repo": str(repo_root),
    }
def update_check_cli(
    installed_root: Path,
    project: Path,
    arguments: list[str],
    *,
    state_root: Path | None = None,
    fetcher: Callable[[], object] | None = None,
) -> int:
    """Non-intrusive session update check CLI: offers upgrade when behind, never auto-applies."""
    if arguments and arguments[0] in {"--help", "-h", "help"}:
        print("usage: tool.py update-check [--once] [--daily] [--session ID] [--project DIR] [--json]")
        return 0
    once = False
    daily = False
    json_out = False
    explicit_session = ""
    idx = 0
    while idx < len(arguments):
        arg = arguments[idx]
        if arg == "--once":
            once = True
        elif arg == "--daily":
            daily = True
        elif arg == "--json":
            json_out = True
        elif arg == "--session" and idx + 1 < len(arguments):
            explicit_session = arguments[idx + 1].strip()
            idx += 1
        elif arg.startswith("--session="):
            explicit_session = arg.split("=", 1)[1].strip()
        else:
            print("usage: tool.py update-check [--once] [--daily] [--session ID] [--project DIR] [--json]", file=sys.stderr)
            return 2
        idx += 1
    version_file = installed_root / "VERSION"
    if not version_file.is_file() and installed_root.name == "harness":
        version_file = installed_root.parent / "VERSION"
    resolved_state = state_root if state_root is not None else _default_state_root(installed_root, project)
    if fetcher is None:
        release_override = os.environ.get("CHAOS_ENGINE_RELEASE_VERSION", "").strip()
        if release_override:
            fetcher = lambda: release_override
    if daily:
        up = _load_user_paths(installed_root)
        daily_state = Path(up.state_dir()) if (state_root is None and up is not None and hasattr(up, "state_dir")) else resolved_state
        status = daily_update_check_once(daily_state, fetcher=fetcher, version_file=version_file)
    elif once:
        sid = _resolve_cli_session_id(installed_root, resolved_state, explicit_session)
        status = session_update_check_once(sid, resolved_state, fetcher=fetcher, version_file=version_file)
    else:
        status = session_start_update_check(fetcher=fetcher, version_file=version_file)
    offer = format_update_offer(status, _installed_text(version_file))
    payload_notice = format_payload_reload_notice(payload_freshness_notice(project))
    if json_out:
        out_doc: dict[str, object] = {"status": status, "offer": offer}
        if payload_notice:
            out_doc["payload_notice"] = payload_notice
        print(json.dumps(out_doc, sort_keys=True))
    else:
        if offer:
            print(offer)
        elif status != "skipped":
            print(f"ChaosEngine: {status}")
        if payload_notice:
            print(payload_notice)
    return 0
