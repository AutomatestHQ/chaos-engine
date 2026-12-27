"""Doctor checks for host docs, MCP names, marketplace sources, and ops tuning."""
from __future__ import annotations
import json
import math
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
DOC_CAP = 32768
_GIT_EXT4_RECOMMENDED: tuple[tuple[str, str], ...] = (
    ("feature.manyFiles", "true"),
    ("core.untrackedCache", "true"),
    ("index.threads", "true"),
    ("fetch.parallel", "0"),
    ("core.commitGraph", "true"),
    ("fetch.writeCommitGraph", "true"),
)
FAN_HOLD_FILENAME = "orchestrator-fan-hold.json"
def doctor_issues(root: Path) -> list[str]:
    root = Path(root)
    issues: list[str] = []
    override = root / "AGENTS.override.md"
    if override.is_file() and not override.read_text(encoding="utf-8").strip():
        issues.append("empty AGENTS.override.md shadows AGENTS.md")
    total = 0
    cursor = root.resolve()
    chain = [cursor, *cursor.parents]
    for directory in chain:
        override_path = directory / "AGENTS.override.md"
        agents_path = directory / "AGENTS.md"
        if override_path.is_file() and override_path.read_text(encoding="utf-8").strip():
            total += override_path.stat().st_size
        elif agents_path.is_file():
            total += agents_path.stat().st_size
        if directory == Path(directory.anchor):
            break
    if total > DOC_CAP:
        issues.append(f"AGENTS.md chain is {total} B; cap is {DOC_CAP} B")
    mcp = root / ".mcp.json"
    if mcp.is_file():
        try:
            doc = json.loads(mcp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        servers = doc.get("mcpServers") or doc.get("servers") or {}
        if isinstance(servers, dict):
            for name, entry in servers.items():
                if "_" in str(name):
                    issues.append(f"MCP server name contains underscore: {name}")
                if isinstance(entry, dict):
                    blocked = mcp_browser_lint(entry)
                    if blocked:
                        issues.append(f"{name}: {blocked}")
    market = root / ".agents" / "plugins" / "marketplace.json"
    if market.is_file():
        try:
            data = json.loads(market.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        for plugin in data.get("plugins") or []:
            src = plugin.get("source") if isinstance(plugin, dict) else None
            kind = ""
            if isinstance(src, dict):
                kind = str(src.get("source") or src.get("type") or "")
            elif isinstance(src, str):
                kind = src
            if kind and kind not in {"local", "git", "url"} and not str(kind).startswith("git"):
                issues.append(f"marketplace source not local/git: {kind}")
    return issues
def mcp_browser_lint(entry: dict) -> str:
    blob = json.dumps(entry, sort_keys=True)
    args = " ".join(str(a) for a in (entry.get("args") or []))
    text = blob + " " + args
    if "--allowed-hosts" in text and "*" in text:
        return "blocked --allowed-hosts *"
    if "--host" in text and "0.0.0.0" in text:
        return "blocked --host 0.0.0.0"
    if "browser_run_code_unsafe" in text:
        return "blocked browser_run_code_unsafe"
    return ""


def _finite_opt(val: object) -> float | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"expected finite number, got {type(val).__name__}")
    f = float(val)
    if not math.isfinite(f):
        raise ValueError("non-finite numeric value")
    return f


def _read_git_config(root: Path, key: str) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(root), "config", "--get", key],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3, check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def jdk_javac_hint(root: Path, *, environ: Mapping[str, str] | None = None, platform: str | None = None) -> str | None:
    e = os.environ if environ is None else environ
    w = (platform if platform is not None else sys.platform).strip().lower().startswith("win")
    jn = "javac.exe" if w else "javac"
    vh = 'Test-Path "$env:JAVA_HOME\\bin\\javac.exe"' if w else 'test -x "$JAVA_HOME/bin/javac"'
    jh = str(e.get("JAVA_HOME") or "").strip()
    if jh:
        jc = Path(jh) / "bin" / jn
        try: ok = jc.is_file() and (w or os.access(jc, os.X_OK))
        except OSError: ok = False
        return None if ok else f"JAVA_HOME ({jh}) missing bin/{jn} (JRE-only); verify `{vh}`"
    return f"JAVA_HOME unset; set JDK and verify `{vh}`" if any((Path(root) / m).exists() for m in ("gradlew", "mvnw", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "pom.xml")) else None
def host_tuning_hints(
    root: Path,
    *,
    environ: Mapping[str, str] | None = None,
    git_config_reader: Callable[[Path, str], str] | None = None,
    platform: str | None = None,
) -> list[str]:
    """Advisory host tuning hints for PYTHONPYCACHEPREFIX and Linux git ext4 settings (#1264)."""
    env = os.environ if environ is None else environ
    plat = (platform if platform is not None else sys.platform).strip().lower()
    hints: list[str] = []
    if not str(env.get("PYTHONPYCACHEPREFIX") or "").strip():
        hints.append(
            "PYTHONPYCACHEPREFIX is unset; set an out-of-tree cache dir (e.g. ~/.cache/pycache) to keep worktrees free of __pycache__"
        )
    repo = Path(root)
    if plat.startswith("linux") and (repo / ".git").exists():
        reader = _read_git_config if git_config_reader is None else git_config_reader
        missing = [f"{k}={v}" for k, v in _GIT_EXT4_RECOMMENDED if not str(reader(repo, k) or "").strip()]
        if missing:
            hints.append("git ext4 tuning unset; recommend: " + ", ".join(missing))
    if (jh := jdk_javac_hint(repo, environ=env, platform=plat)):
        hints.append(jh)
    return hints


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_j = getattr(path, "is_junction", None)
        return bool(callable(is_j) and is_j())
    except OSError:
        return True


def _has_link_in_chain(path: Path, stop: Path | None = None) -> bool:
    cur = Path(os.path.abspath(str(path)))
    lim = Path(os.path.abspath(str(stop))) if stop is not None else None
    for _ in range(32):
        if lim is not None and cur == lim:
            return False
        if _is_link(cur):
            return True
        if cur.parent == cur:
            break
        cur = cur.parent
    return False


def orchestrator_fan_hold(
    state_dir: Path,
    *,
    action: str = "status",
    ttl_seconds: int = 7200,
    reason: str = "orchestrator",
    now: float | None = None,
) -> dict[str, object]:
    """Manage a non-GPU orchestrator fan-hold lease file so fan daemons do not revert full fans (#1264)."""
    sdir = Path(state_dir)
    if "\x00" in str(sdir) or _has_link_in_chain(sdir, sdir.parent):
        raise PermissionError("Refusing unsafe or symlink state_dir")
    path = sdir / FAN_HOLD_FILENAME
    if _has_link_in_chain(path, sdir.parent):
        raise PermissionError("Refusing symlink/junction fan-hold file")
    ts = _finite_opt(now)
    ts = time.time() if ts is None else ts
    act = str(action or "status").strip().lower()
    if act == "acquire":
        ttl = _finite_opt(ttl_seconds)
        if ttl is None or ttl < 60 or ttl > 86400:
            raise ValueError("ttl_seconds must be finite in 60..86400")
        sdir.mkdir(parents=True, exist_ok=True)
        if _has_link_in_chain(sdir, sdir.parent):
            raise PermissionError("Refusing symlink/junction state_dir")
        doc: dict[str, object] = {
            "schema": "ce-fan-hold/v1",
            "mode": "non-gpu-orchestrator",
            "pid": os.getpid(),
            "reason": str(reason or "orchestrator").strip()[:80],
            "acquired_at": ts,
            "expires_at": ts + ttl,
            "ttl_seconds": int(ttl),
        }
        from runtime import atomic_io
        atomic_io.atomic_write_json(path, doc, fsync=False)
        return {"active": True, "path": str(path), **doc}
    if act == "release":
        removed = False
        if path.is_file():
            path.unlink()
            removed = True
        return {"active": False, "released": removed, "path": str(path)}
    if act != "status":
        raise ValueError(f"unknown fan-hold action: {action}")
    if not path.is_file():
        return {"active": False, "path": str(path)}
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"active": False, "path": str(path)}
    try:
        exp = _finite_opt(saved.get("expires_at")) if isinstance(saved, dict) else None
    except ValueError:
        return {"active": False, "path": str(path)}
    active = bool(exp is not None and exp > ts)
    return {"active": active, "path": str(path), **(saved if isinstance(saved, dict) else {})}


def format_thermal_telemetry(
    *,
    event: str,
    loadavg: float | None = None,
    mem_avail_mb: float | None = None,
    power_profile: str = "",
    fan_rpm: str = "",
    tctl_c: float | None = None,
    edge_c: float | None = None,
    corrective_action: str = "none",
    timestamp: str = "",
) -> dict[str, object]:
    """Return structured orchestrator hardware/thermal telemetry checkpoint record (#1264)."""
    return {
        "timestamp": timestamp or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "event": str(event or "").strip()[:64],
        "loadavg": _finite_opt(loadavg),
        "mem_avail_mb": _finite_opt(mem_avail_mb),
        "power_profile": str(power_profile or "").strip()[:32],
        "fan_rpm": str(fan_rpm or "").strip()[:32],
        "Tctl": _finite_opt(tctl_c),
        "edge": _finite_opt(edge_c),
        "corrective_action": str(corrective_action or "none").strip()[:64],
    }
