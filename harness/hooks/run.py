#!/usr/bin/env python3
"""Static ChaosEngine Python hook locator/launcher (#1211, #7667).

Replaces the inline `py -3 -c "..."` locator for Windows cmd.exe hosts
(Grok, Antigravity) so registered hook commands stay <= 300 chars while
preserving parent walk, linked-worktree adopt, Antigravity user-layer
fallback, and fail-closed JSON responses.
"""
from __future__ import annotations

import json
import os
import subprocess  # nosec B404 - fixed git and launch.py argv, no shell.
import sys
from pathlib import Path

HOOK_LAUNCH_PY = ".chaos-engine/hooks/launch.py"


def _antigravity_fail_json(event: str | None, reason: str) -> str:
    if event == "PreInvocation":
        payload: dict[str, object] = {
            "injectSteps": [{"errorMessage": {"userMessage": reason}}],
            "terminationBehavior": "terminate",
        }
    elif event is not None and event.casefold() == "stop":
        payload = {"decision": "continue", "reason": reason}
    elif event in {"PostToolUse", "SessionStart", "PostInvocation"}:
        payload = {}
    else:
        payload = {"decision": "deny", "reason": reason}
    return json.dumps(payload, separators=(",", ":"))


def _walk(start: Path) -> Path | None:
    rel = Path(HOOK_LAUNCH_PY)
    for root in (start, *start.parents):
        cand = root / rel
        if cand.is_file():
            return cand
    return None


def _has_ce_dir(start: Path | None) -> bool:
    if start is None:
        return False
    for root in (start, *start.parents):
        try:
            if (root / ".chaos-engine").is_dir():
                return True
        except OSError:
            continue
    return False


def _try_adopt(cwd: Path) -> Path | None:
    import shutil

    git = shutil.which("git")
    if not git:
        return None
    proc = subprocess.run(  # nosec B603 - fixed git argv.
        [git, "rev-parse", "--git-common-dir"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    common = (cwd / proc.stdout.strip()).resolve()
    primary = common.parent if common.name == ".git" else common
    for prefix in (".chaos-engine", "chaos-engine", "."):
        for rel in ("runtime/worktree_overlay.py", "worktree_overlay.py"):
            script = primary / prefix / rel
            if script.is_file():
                subprocess.call(  # nosec B603 - fixed adopt argv.
                    [sys.executable, str(script), "adopt"],
                    cwd=cwd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return primary
    return primary


def _user_home() -> Path:
    raw = os.environ.get("HOME") or os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return Path(raw)


def _user_launch() -> Path | None:
    env = os.environ.get
    home = _user_home()
    candidates: list[Path] = []
    if env("CHAOS_ENGINE_USER_DIR"):
        candidates.append(Path(env("CHAOS_ENGINE_USER_DIR", "")) / "current" / "launch.py")
    if os.name == "nt":
        local_app = Path(env("LOCALAPPDATA") or (home / "AppData" / "Local"))
        candidates.append(local_app / "chaos-engine" / "current" / "launch.py")
    else:
        xdg = Path(env("XDG_DATA_HOME") or (home / ".local" / "share"))
        candidates.append(xdg / "chaos-engine" / "current" / "launch.py")
        candidates.append(home / "Library" / "Application Support" / "chaos-engine" / "current" / "launch.py")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "agy":
        args[0] = "antigravity"
    host = args[0] if args else ""
    event = args[1] if len(args) > 1 else None
    try:
        cwd: Path | None = Path.cwd()
    except OSError:
        cwd = None
    found = _walk(cwd) if cwd is not None else None
    if found is None:
        env_key = "GEMINI_PROJECT_DIR" if host == "gemini" else "CLAUDE_PROJECT_DIR"
        hint = os.environ.get(env_key, "").strip()
        if hint:
            found = _walk(Path(hint))
    if found is None and cwd is not None:
        primary = _try_adopt(cwd)
        found = _walk(cwd)
        if found is None and primary is not None:
            cand = primary / HOOK_LAUNCH_PY
            if cand.is_file():
                found = cand
    has_ce_dir = _has_ce_dir(cwd)
    extra: list[str] = []
    if found is None and host == "antigravity" and not has_ce_dir:
        user = _user_launch()
        if user is not None:
            found = user
            extra = ["--layer", "user"]
    if found is None:
        is_stop = event is not None and event.casefold() == "stop"
        if host == "antigravity":
            if is_stop and not has_ce_dir:
                sys.stderr.write("no-harness-runtime\n")
                print("{}")
                return 0
            print(_antigravity_fail_json(event, f"missing {HOOK_LAUNCH_PY}"))
            return 0
        if is_stop and not has_ce_dir:
            sys.stderr.write("no-harness-runtime\n")
            return 0
        sys.stderr.write(f"missing {HOOK_LAUNCH_PY}\n")
        return 2
    return int(subprocess.call([sys.executable, str(found), *args, *extra]))  # nosec B603


if __name__ == "__main__":
    raise SystemExit(main())
