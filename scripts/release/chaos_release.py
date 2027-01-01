#!/usr/bin/env python3
"""Thin cross-app chaos-release orchestrator & read-only fleet doctor (D25-A / D26-A, #1547).

Invokes each target repository's own ``scripts/release/release_contract.py`` across
the 5 standard stages (preflight -> build-sealed -> verify -> publish-drive -> upgrade-local)
with zero repo-specific build or sealing internals embedded, and provides read-only
stateless ``status`` / ``fleet-doctor`` commands across all 4 Chaos apps (0 MiB idle RAM,
0 new SPOF, preserving INV-01/INV-04 and chaos-vr COPPA zero-egress isolation).
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

STAGES = ("preflight", "build-sealed", "verify", "publish-drive", "upgrade-local")
DEFAULT_REPOS = ("chaos-control", "chaos-terminal", "chaos-vr", "chaos-hub")
_APP_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_POSIX_UNIT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:-]{0,127}$")
_WIN_TASK_RE = re.compile(r"^[A-Za-z0-9\\][A-Za-z0-9 _./\\-]{0,127}$")
_SENSITIVE_TEXT_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|(?<![A-Za-z0-9])(?:ghp_|github_pat_|chp_|chci_|sk-)[A-Za-z0-9_.-]{8,}|(?i:bearer\s+[A-Za-z0-9._~+/=-]{8,})"
)
FLEET_APP_DEFAULTS: tuple[dict[str, str], ...] = (
    {
        "app": "chaos-control",
        "visibility": "public-mit",
        "isolation": "standard",
        "service": "chaos-control-desktop.service",
        "launchAgent": "org.automatest.chaos-control",
        "scheduledTask": "ChaosControl",
        "healthUrl": "",
    },
    {
        "app": "chaos-vr",
        "visibility": "public-mit",
        "isolation": "coppa-zero-egress",
        "service": "chaos-vr-companion.service",
        "launchAgent": "org.automatest.chaos-vr",
        "scheduledTask": "ChaosVR",
        "healthUrl": "",
    },
    {
        "app": "chaos-terminal",
        "visibility": "public-mit",
        "isolation": "standard",
        "service": "chaos-terminal.service",
        "launchAgent": "org.automatest.chaos-terminal",
        "scheduledTask": "ChaosTerminal",
        "healthUrl": "",
    },
    {
        "app": "chaos-hub",
        "visibility": "private-commercial",
        "isolation": "inv-01-inv-04-private",
        "service": "chaos-hub-tunnel.service",
        "launchAgent": "org.automatest.chaos-hub",
        "scheduledTask": "ChaosHub",
        "healthUrl": "",
    },
)
Runner = Callable[..., subprocess.CompletedProcess[str]]
HttpProbe = Callable[[str, int], tuple[int, str]]


def _default_runner(cmd: list[str], *, cwd: Path | None = None, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=timeout,
    )


def _redact_sensitive_text(value: object) -> str:
    text = str(value or "")
    return _SENSITIVE_TEXT_RE.sub("[REDACTED]", text)


def _is_loopback_http_url(
    url: str,
    *,
    resolver: Callable[[str], list[str]] | None = None,
) -> bool:
    raw = str(url or "").strip()
    if not raw or "\\" in raw or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in raw):
        return False
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return False
    if parsed.username is not None or parsed.password is not None or "@" in (parsed.netloc or ""):
        return False
    try:
        _ = parsed.port
    except ValueError:
        return False
    host = (parsed.hostname or "").strip().casefold()
    if not host:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if host != "localhost":
        return False
    try:
        if resolver is not None:
            addrs = resolver(host)
        else:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
            addrs = [str(info[4][0]) for info in infos if info and info[4]]
        return bool(addrs) and all(ipaddress.ip_address(addr.split("%", 1)[0]).is_loopback for addr in addrs)
    except (OSError, ValueError):
        return False


def _default_http_probe(url: str, timeout: int = 5) -> tuple[int, str]:
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(url, timeout=timeout) as resp:  # nosec B310 - validated loopback, no redirects/proxies
            raw = resp.read(16384).decode("utf-8", errors="replace")
            return int(resp.status), _redact_sensitive_text(raw)
    except urllib.error.HTTPError as exc:
        return int(exc.code), ""
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return 0, ""


def probe_os_unit(
    *,
    service: str = "",
    launch_agent: str = "",
    scheduled_task: str = "",
    platform_name: str | None = None,
    runner: Runner = _default_runner,
    which: Callable[[str], str | None] = shutil.which,
    timeout: int = 10,
) -> dict[str, object]:
    """Read-only probe of installed OS supervisor unit (systemd --user / LaunchAgent / Task Scheduler)."""
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("linux"):
        unit = str(service or "").strip()
        sc = which("systemctl")
        if not unit or not sc:
            return {"supervisor": "systemd-user", "unit": unit, "installed": False, "active": False, "enabled": None, "state": "unavailable"}
        if not _POSIX_UNIT_RE.fullmatch(unit):
            return {"supervisor": "systemd-user", "unit": unit, "installed": False, "active": False, "enabled": None, "state": "invalid-unit"}
        try:
            proc = runner(
                [sc, "--user", "show", "--property=LoadState,ActiveState,SubState,UnitFileState", "--", unit],
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            return {"supervisor": "systemd-user", "unit": unit, "installed": False, "active": False, "enabled": None, "state": "probe-error"}
        if proc.returncode != 0:
            return {"supervisor": "systemd-user", "unit": unit, "installed": False, "active": False, "enabled": None, "state": "probe-error"}
        props: dict[str, str] = {}
        for line in (proc.stdout or "").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                props[k.strip()] = v.strip()
        load_state = props.get("LoadState", "")
        active_state = props.get("ActiveState", "")
        unit_file_state = props.get("UnitFileState", "")
        installed = bool(load_state and load_state not in {"not-found", "masked"})
        active = installed and active_state == "active"
        enabled: bool | None = (
            unit_file_state in {"enabled", "enabled-runtime", "static"}
            if installed and unit_file_state and unit_file_state != "not-found"
            else None
        )
        state = load_state if load_state in {"not-found", "masked"} else (active_state or load_state or "unknown")
        return {
            "supervisor": "systemd-user",
            "unit": unit,
            "installed": installed,
            "active": active,
            "enabled": enabled,
            "state": state,
        }
    if plat == "darwin":
        label = str(launch_agent or service or "").strip()
        lc = which("launchctl")
        if not label or not lc:
            return {"supervisor": "launchd", "unit": label, "installed": False, "active": False, "enabled": None, "state": "unavailable"}
        if not _POSIX_UNIT_RE.fullmatch(label):
            return {"supervisor": "launchd", "unit": label, "installed": False, "active": False, "enabled": None, "state": "invalid-unit"}
        try:
            proc = runner([lc, "list", label], timeout=timeout)
        except (OSError, UnicodeDecodeError, subprocess.SubprocessError):
            return {"supervisor": "launchd", "unit": label, "installed": False, "active": False, "enabled": None, "state": "probe-error"}
        installed = proc.returncode == 0
        out = proc.stdout or ""
        active = installed and bool(re.search(r'"PID"\s*=\s*\d+', out))
        return {
            "supervisor": "launchd",
            "unit": label,
            "installed": installed,
            "active": active,
            "enabled": installed or None,
            "state": "running" if active else ("loaded" if installed else "not-found"),
        }
    if plat in {"win32", "cygwin", "msys"}:
        task = str(scheduled_task or service or "").strip()
        st = which("schtasks")
        if not task or not st:
            return {"supervisor": "task-scheduler", "unit": task, "installed": False, "active": False, "enabled": None, "state": "unavailable"}
        if not _WIN_TASK_RE.fullmatch(task) or task.startswith(("/", "-")) or ".." in task or not task.strip("\\"):
            return {"supervisor": "task-scheduler", "unit": task, "installed": False, "active": False, "enabled": None, "state": "invalid-unit"}
        try:
            proc = runner([st, "/Query", "/TN", task, "/FO", "LIST", "/V"], timeout=timeout)
        except (OSError, UnicodeDecodeError, subprocess.SubprocessError):
            return {"supervisor": "task-scheduler", "unit": task, "installed": False, "active": False, "enabled": None, "state": "probe-error"}
        installed = proc.returncode == 0
        out = proc.stdout or ""
        active = installed and bool(re.search(r"(?im)^status\s*:\s*running\b", out))
        disabled = installed and bool(
            re.search(r"(?im)^(?:status|scheduled\s+task\s+state)\s*:\s*disabled\b", out)
        )
        return {
            "supervisor": "task-scheduler",
            "unit": task,
            "installed": installed,
            "active": active,
            "enabled": (installed and not disabled) if installed else None,
            "state": "running" if active else ("disabled" if disabled else ("ready" if installed else "not-found")),
        }
    return {"supervisor": "unknown", "unit": str(service or ""), "installed": False, "active": False, "enabled": None, "state": "unsupported"}


def probe_local_health(
    health_url: str,
    *,
    timeout: int = 5,
    http_probe: HttpProbe = _default_http_probe,
    resolver: Callable[[str], list[str]] | None = None,
) -> dict[str, object]:
    """Read-only loopback-only local health probe with redaction (enforces COPPA zero-egress)."""
    url = str(health_url or "").strip()
    if not url:
        return {"configured": False, "loopback": True, "ok": True, "httpStatus": 0, "calver": "", "state": "unconfigured"}
    if not _is_loopback_http_url(url, resolver=resolver):
        return {
            "configured": True,
            "loopback": False,
            "ok": False,
            "httpStatus": 0,
            "calver": "",
            "state": "rejected_non_loopback",
        }
    code, body = http_probe(url, timeout)
    calver = ""
    if body:
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                raw_cv = parsed.get("calver") or parsed.get("version") or ""
                if isinstance(raw_cv, str) and len(raw_cv) <= 64:
                    calver = _redact_sensitive_text(raw_cv.strip())
        except json.JSONDecodeError:
            pass
    return {
        "configured": True,
        "loopback": True,
        "ok": code == 200,
        "httpStatus": code,
        "calver": calver,
        "state": "healthy" if code == 200 else ("unreachable" if code == 0 else f"http-{code}"),
    }


def _safe_repo_file(repo_root: Path, *rel_parts: str) -> Path | None:
    """Resolve a regular file strictly inside ``repo_root`` with zero symlinks on any path component."""
    cur = repo_root
    for part in rel_parts:
        cur = cur / part
        if cur.is_symlink():
            return None
    if not cur.is_file():
        return None
    try:
        resolved = cur.resolve()
        if not resolved.is_relative_to(repo_root):
            return None
    except OSError:
        return None
    return resolved


def _probe_repo_metadata(
    repo: Path | None,
    *,
    runner: Runner = _default_runner,
    timeout: int = 15,
) -> dict[str, object]:
    """Read-only inspection of repo release_contract.py, RELEASE_META.json, and optional fleet_doctor.py."""
    if repo is None or repo.is_symlink():
        return {"present": False, "hasReleaseContract": False, "hasFleetDoctor": False, "releaseMetaCalver": "", "delegatedOk": None}
    resolved = Path(repo).resolve()
    if not resolved.is_dir():
        return {"present": False, "hasReleaseContract": False, "hasFleetDoctor": False, "releaseMetaCalver": "", "delegatedOk": None}
    rc_script = _safe_repo_file(resolved, "scripts", "release", "release_contract.py")
    fd_script = _safe_repo_file(resolved, "scripts", "release", "fleet_doctor.py")
    has_rc = rc_script is not None
    has_fd = fd_script is not None
    meta_calver = ""
    for rel_parts in (("RELEASE_META.json",), ("dist", "sealed", "RELEASE_META.json")):
        cand = _safe_repo_file(resolved, *rel_parts)
        if cand is not None:
            try:
                doc = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and isinstance(doc.get("calver"), str):
                    meta_calver = _redact_sensitive_text(doc["calver"].strip())
                    break
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
    delegated_ok: bool | None = None
    if fd_script is not None:
        try:
            proc = runner([sys.executable, "-B", str(fd_script), "--json"], cwd=resolved, timeout=timeout)
            if proc.returncode == 0 and proc.stdout.strip():
                payload = json.loads(proc.stdout.strip().splitlines()[-1])
                delegated_ok = isinstance(payload, dict) and payload.get("ok") is True
            else:
                delegated_ok = False
        except (OSError, UnicodeDecodeError, subprocess.SubprocessError, json.JSONDecodeError):
            delegated_ok = False
    return {
        "present": True,
        "hasReleaseContract": has_rc,
        "hasFleetDoctor": has_fd,
        "releaseMetaCalver": meta_calver,
        "delegatedOk": delegated_ok,
    }


def _validate_unit_name(unit: str, *, is_win: bool) -> None:
    if is_win:
        if not unit or not _WIN_TASK_RE.fullmatch(unit) or unit.startswith(("/", "-")) or ".." in unit or not unit.strip("\\"):
            raise ValueError(f"unsafe Windows task name in --unit-override: {unit!r}")
    elif not unit or not _POSIX_UNIT_RE.fullmatch(unit):
        raise ValueError(f"unsafe unit name in --unit-override: {unit!r}")


def _parse_unit_overrides(
    raw_overrides: list[str] | None,
    *,
    platform_name: str | None = None,
) -> dict[str, str]:
    """Parse validated ``APP=UNIT`` overrides without hardcoding host-specific names."""
    plat = (platform_name or sys.platform).lower()
    is_win = plat in {"win32", "cygwin", "msys"}
    parsed: dict[str, str] = {}
    for raw in raw_overrides or []:
        text = str(raw or "")
        if "=" not in text:
            raise ValueError(f"invalid --unit-override {raw!r}: expected APP=UNIT")
        app, unit = text.split("=", 1)
        app = app.strip()
        unit = unit.strip()
        if not app or not _APP_SLUG_RE.fullmatch(app) or ".." in app:
            raise ValueError(f"unsafe fleet app identifier in --unit-override: {app!r}")
        _validate_unit_name(unit, is_win=is_win)
        parsed[app] = unit
    return parsed


def _resolve_fleet_targets(
    targets: list[dict[str, object]] | None,
    *,
    repo_root: Path | None = None,
    unit_overrides: dict[str, str] | None = None,
    platform_name: str | None = None,
) -> list[dict[str, object]]:
    by_app: dict[str, dict[str, object]] = {entry["app"]: dict(entry) for entry in FLEET_APP_DEFAULTS}
    ordered: list[str] = [entry["app"] for entry in FLEET_APP_DEFAULTS]
    for spec in targets or []:
        if not isinstance(spec, dict):
            continue
        app = str(spec.get("app") or (Path(str(spec["repo"])).name if spec.get("repo") else "")).strip()
        if not app:
            continue
        if not _APP_SLUG_RE.fullmatch(app) or ".." in app:
            raise ValueError(f"unsafe fleet app identifier: {app!r}")
        merged = dict(by_app.get(app, {"app": app, "visibility": "public-mit", "isolation": "standard"}))
        merged.update(spec)
        merged["app"] = app
        by_app[app] = merged
        if app not in ordered:
            ordered.append(app)
    plat = (platform_name or sys.platform).lower()
    is_win = plat in {"win32", "cygwin", "msys"}
    override_key = (
        "scheduledTask"
        if is_win
        else ("launchAgent" if plat == "darwin" else "service")
    )
    for app, unit in (unit_overrides or {}).items():
        if not _APP_SLUG_RE.fullmatch(app) or ".." in app:
            raise ValueError(f"unsafe fleet app identifier: {app!r}")
        _validate_unit_name(str(unit or "").strip(), is_win=is_win)
        merged = dict(by_app.get(app, {"app": app, "visibility": "public-mit", "isolation": "standard"}))
        merged[override_key] = str(unit).strip()
        by_app[app] = merged
        if app not in ordered:
            ordered.append(app)
    root_resolved = Path(repo_root).resolve() if repo_root is not None else None
    out: list[dict[str, object]] = []
    for app in ordered:
        item = dict(by_app[app])
        if not item.get("repo") and root_resolved is not None:
            cand = root_resolved / app
            if not cand.is_symlink() and cand.is_dir():
                try:
                    if cand.resolve().is_relative_to(root_resolved):
                        item["repo"] = str(cand)
                except OSError:
                    pass
        out.append(item)
    return out


def collect_fleet_status(
    targets: list[dict[str, object]] | None = None,
    *,
    repo_root: Path | None = None,
    platform_name: str | None = None,
    unit_overrides: dict[str, str] | None = None,
    runner: Runner = _default_runner,
    which: Callable[[str], str | None] = shutil.which,
    http_probe: HttpProbe = _default_http_probe,
    timeout: int = 10,
) -> dict[str, object]:
    """Read-only stateless fleet status aggregator across all 4 Chaos apps (D26-A)."""
    resolved_targets = _resolve_fleet_targets(
        targets,
        repo_root=repo_root,
        unit_overrides=unit_overrides,
        platform_name=platform_name,
    )
    apps: list[dict[str, object]] = []
    overall_ok = True
    for spec in resolved_targets:
        app = str(spec["app"])
        visibility = str(spec.get("visibility") or ("private-commercial" if app == "chaos-hub" else "public-mit"))
        isolation = str(spec.get("isolation") or ("coppa-zero-egress" if app == "chaos-vr" else "standard"))
        unit_info = probe_os_unit(
            service=str(spec.get("service") or ""),
            launch_agent=str(spec.get("launchAgent") or ""),
            scheduled_task=str(spec.get("scheduledTask") or ""),
            platform_name=platform_name,
            runner=runner,
            which=which,
            timeout=timeout,
        )
        health_info = probe_local_health(str(spec.get("healthUrl") or ""), timeout=min(timeout, 10), http_probe=http_probe)
        repo_path = Path(str(spec["repo"])) if spec.get("repo") else None
        repo_info = _probe_repo_metadata(repo_path, runner=runner, timeout=timeout)
        app_ok = bool(health_info["ok"]) and (repo_info["delegatedOk"] is not False)
        if not app_ok:
            overall_ok = False
        apps.append(
            {
                "app": app,
                "visibility": visibility,
                "isolation": isolation,
                "unit": unit_info,
                "health": health_info,
                "repo": repo_info,
                "ok": app_ok,
            }
        )
    return {
        "schemaVersion": 1,
        "mode": "status",
        "ok": overall_ok,
        "readOnly": True,
        "idleResidentRamMb": 0,
        "newSpofCount": 0,
        "platform": (platform_name or sys.platform).lower(),
        "apps": apps,
    }


def run_fleet_doctor(
    targets: list[dict[str, object]] | None = None,
    *,
    repo_root: Path | None = None,
    platform_name: str | None = None,
    unit_overrides: dict[str, str] | None = None,
    runner: Runner = _default_runner,
    which: Callable[[str], str | None] = shutil.which,
    http_probe: HttpProbe = _default_http_probe,
    timeout: int = 10,
) -> dict[str, object]:
    """Read-only fleet doctor validating OS units, loopback health, INV-01/INV-04, and COPPA zero-egress (D26-A)."""
    status = collect_fleet_status(
        targets,
        repo_root=repo_root,
        platform_name=platform_name,
        unit_overrides=unit_overrides,
        runner=runner,
        which=which,
        http_probe=http_probe,
        timeout=timeout,
    )
    findings: list[dict[str, str]] = []
    checks: list[dict[str, object]] = []
    apps = status["apps"]
    assert isinstance(apps, list)

    inv_ok = True
    coppa_ok = True
    for entry in apps:
        app = str(entry["app"])
        vis = str(entry["visibility"])
        iso = str(entry["isolation"])
        health = entry["health"]
        unit = entry["unit"]
        repo_info = entry["repo"]
        app_err = False
        if app == "chaos-hub" and vis != "private-commercial":
            inv_ok = False
            app_err = True
            findings.append({"app": app, "severity": "error", "code": "INV-01-VISIBILITY", "detail": "chaos-hub must remain private-commercial"})
        if app in {"chaos-control", "chaos-vr", "chaos-terminal"} and vis != "public-mit":
            inv_ok = False
            app_err = True
            findings.append({"app": app, "severity": "error", "code": "INV-04-VISIBILITY", "detail": f"{app} must remain public-mit"})
        if app == "chaos-vr" and (iso != "coppa-zero-egress" or health.get("loopback") is not True):
            coppa_ok = False
            app_err = True
            findings.append({"app": app, "severity": "error", "code": "COPPA-ZERO-EGRESS", "detail": "chaos-vr must stay loopback-only with coppa-zero-egress"})
        if health.get("configured") and not health.get("ok"):
            app_err = True
            findings.append({"app": app, "severity": "error", "code": "HEALTH-UNHEALTHY", "detail": f"local health probe failed ({health.get('state')})"})
        if unit.get("installed") and not unit.get("active"):
            findings.append({"app": app, "severity": "warning", "code": "UNIT-INACTIVE", "detail": f"installed unit {unit.get('unit')} is {unit.get('state')}"})
        if repo_info.get("present") and not repo_info.get("hasReleaseContract"):
            findings.append({"app": app, "severity": "warning", "code": "MISSING-RELEASE-CONTRACT", "detail": "scripts/release/release_contract.py not found in repo"})
        if repo_info.get("delegatedOk") is False:
            app_err = True
            findings.append({"app": app, "severity": "error", "code": "FLEET-DOCTOR-DELEGATE-FAIL", "detail": "repo scripts/release/fleet_doctor.py reported failure"})
        if app_err:
            entry["ok"] = False

    checks.append({"name": "stateless-zero-spof", "ok": True, "detail": "0 MiB idle RAM, 0 new SPOF"})
    checks.append({"name": "inv-01-inv-04-boundary", "ok": inv_ok, "detail": "private commercial chaos-hub vs public MIT repos"})
    checks.append({"name": "chaos-vr-coppa-zero-egress", "ok": coppa_ok, "detail": "loopback-only health checks, zero external egress"})
    has_errors = any(f["severity"] == "error" for f in findings)
    return {
        "schemaVersion": 1,
        "mode": "fleet-doctor",
        "ok": bool(status["ok"]) and inv_ok and coppa_ok and not has_errors,
        "readOnly": True,
        "idleResidentRamMb": 0,
        "newSpofCount": 0,
        "platform": status["platform"],
        "checks": checks,
        "findings": findings,
        "apps": apps,
    }


def render_fleet_markdown(report: dict[str, object]) -> str:
    """Render read-only Markdown summary table for ``status`` and ``fleet-doctor``."""
    mode = str(report.get("mode") or "status")
    lines = [
        f"# Chaos Fleet {mode.replace('-', ' ').title()}",
        "",
        f"- **Overall:** {'PASS' if report.get('ok') else 'FAIL'} (`0 MiB` idle RAM, `0` new SPOF, read-only)",
        "",
        "| App | Visibility | Isolation | Supervisor Unit | Health | Status |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for entry in report.get("apps", []):
        if not isinstance(entry, dict):
            continue
        unit = entry.get("unit") if isinstance(entry.get("unit"), dict) else {}
        health = entry.get("health") if isinstance(entry.get("health"), dict) else {}
        unit_txt = f"{unit.get('unit') or '-'} ({unit.get('state') or 'unknown'})"
        health_txt = str(health.get("state") or "unconfigured")
        if health.get("calver"):
            health_txt += f" `{health['calver']}`"
        lines.append(
            f"| `{entry.get('app')}` | `{entry.get('visibility')}` | `{entry.get('isolation')}` | {unit_txt} | {health_txt} | **{'PASS' if entry.get('ok') else 'FAIL'}** |"
        )
    findings = report.get("findings")
    if isinstance(findings, list) and findings:
        lines.extend(["", "## Findings", ""])
        for item in findings:
            if isinstance(item, dict):
                lines.append(f"- **[{item.get('severity', 'info').upper()}]** `{item.get('app')}` `{item.get('code')}`: {_redact_sensitive_text(item.get('detail'))}")
    return "\n".join(lines) + "\n"


def _stage_argv(
    contract_script: Path,
    stage: str,
    *,
    repo: Path,
    release_dir: Path,
    app_name: str,
    calver: str = "",
    remote_root: str = "",
    previous_calver: str = "",
    prior_files: list[str] | None = None,
    expected_cert_sha256: str = "",
    service_name: str = "",
    health_url: str = "",
) -> list[str]:
    base = [sys.executable, "-B", str(contract_script), stage]
    if stage == "preflight":
        return [*base, "--repo", str(repo)]
    if stage == "build-sealed":
        return [*base, "--repo", str(repo), "--release-dir", str(release_dir), "--app-name", app_name, "--calver", calver]
    if stage == "verify":
        args = [*base, "--release-dir", str(release_dir)]
        if expected_cert_sha256:
            args.extend(["--expected-cert-sha256", expected_cert_sha256])
        return args
    if stage == "publish-drive":
        args = [*base, "--release-dir", str(release_dir), "--remote-root", remote_root]
        if previous_calver:
            args.extend(["--previous-calver", previous_calver])
        for pf in prior_files or []:
            args.extend(["--prior-file", str(pf)])
        return args
    args = list(base)
    if service_name:
        args.extend(["--service", service_name])
    if health_url:
        args.extend(["--health-url", health_url])
    return args


def orchestrate_release(
    targets: list[dict[str, object]],
    *,
    stages: tuple[str, ...] = STAGES,
    runner: Runner = _default_runner,
) -> dict[str, object]:
    """Run requested stages across every configured repo, failing closed on first stage failure per repo."""
    invalid = [s for s in stages if s not in STAGES]
    if invalid:
        raise ValueError(f"unsupported stages: {', '.join(invalid)}")
    results: list[dict[str, object]] = []
    overall_ok = True

    for spec in targets:
        repo = Path(str(spec["repo"])).resolve()
        app_name = str(spec.get("app") or repo.name)
        release_dir = Path(str(spec.get("releaseDir") or (repo / "dist" / "sealed"))).resolve()
        contract_script = repo / "scripts" / "release" / "release_contract.py"
        calver = str(spec.get("calver") or "")
        remote_root = str(spec.get("remoteRoot") or f"gdrive:{app_name}")
        previous_calver = str(spec.get("previousCalver") or "")
        raw_prior = spec.get("priorFiles")
        prior_files = [str(p) for p in raw_prior] if isinstance(raw_prior, list) else []
        cert_pin = str(spec.get("expectedCertSha256") or "")
        service_name = str(spec.get("service") or "")
        health_url = str(spec.get("healthUrl") or "")

        repo_report: dict[str, object] = {
            "app": app_name,
            "repo": str(repo),
            "ok": True,
            "stages": [],
        }
        if contract_script.is_symlink() or not contract_script.is_file():
            repo_report["ok"] = False
            repo_report["error"] = f"missing or symlinked contract script: {contract_script}"
            overall_ok = False
            results.append(repo_report)
            continue

        stage_logs: list[dict[str, object]] = []
        for stage in stages:
            argv = _stage_argv(
                contract_script,
                stage,
                repo=repo,
                release_dir=release_dir,
                app_name=app_name,
                calver=calver,
                remote_root=remote_root,
                previous_calver=previous_calver,
                prior_files=prior_files,
                expected_cert_sha256=cert_pin,
                service_name=service_name,
                health_url=health_url,
            )
            proc = runner(argv, cwd=repo, timeout=600)
            parsed: dict[str, object] = {}
            if proc.stdout.strip():
                try:
                    loaded = json.loads(proc.stdout.strip().splitlines()[-1])
                    if isinstance(loaded, dict):
                        parsed = loaded
                except json.JSONDecodeError:
                    parsed = {}
            stage_ok = proc.returncode == 0 and parsed.get("ok") is True
            if stage == "preflight" and not calver and isinstance(parsed.get("calver"), str):
                calver = str(parsed["calver"])
            stage_logs.append(
                {
                    "stage": stage,
                    "ok": stage_ok,
                    "returncode": proc.returncode,
                    "payload": parsed,
                }
            )
            if not stage_ok:
                repo_report["ok"] = False
                overall_ok = False
                break

        repo_report["stages"] = stage_logs
        results.append(repo_report)

    return {"schemaVersion": 1, "ok": overall_ok, "repos": results}


def render_markdown_summary(report: dict[str, object]) -> str:
    """Render unified Markdown summary table consumable by D5-A."""
    lines = [
        "# Chaos Release Summary",
        "",
        "| App | Status | Stages Completed |",
        "| :--- | :--- | :--- |",
    ]
    for entry in report.get("repos", []):
        if not isinstance(entry, dict):
            continue
        app = str(entry.get("app") or "unknown")
        status = "PASS" if entry.get("ok") else "FAIL"
        stage_names = [
            f"{row.get('stage')}:{'ok' if row.get('ok') else 'fail'}"
            for row in (entry.get("stages") or [])
            if isinstance(row, dict)
        ]
        summary = ", ".join(stage_names) if stage_names else str(entry.get("error") or "none")
        lines.append(f"| `{app}` | **{status}** | {summary} |")
    return "\n".join(lines) + "\n"


def _load_optional_manifest(path: Path | None) -> list[dict[str, object]] | None:
    if path is None:
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, list):
        raise SystemExit("manifest must be a JSON list of repo target objects")
    return loaded


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0] in {"status", "fleet-doctor"}:
        mode = raw[0]
        parser = argparse.ArgumentParser(prog=f"chaos_release.py {mode}", description=__doc__)
        parser.add_argument("--manifest", type=Path, default=None, help="Optional JSON list of fleet app specs")
        parser.add_argument("--repo-root", type=Path, default=None, help="Optional parent dir containing sibling repos")
        parser.add_argument(
            "--unit-override",
            action="append",
            default=[],
            metavar="APP=UNIT",
            help="Repeatable OS supervisor unit override for an app (e.g. chaos-hub=chaos-hub-runner.service)",
        )
        parser.add_argument("--markdown-out", type=Path, default=None)
        parser.add_argument("--timeout", type=int, default=10)
        args = parser.parse_args(raw[1:])
        targets = _load_optional_manifest(args.manifest)
        try:
            overrides = _parse_unit_overrides(args.unit_override)
        except ValueError as exc:
            parser.error(str(exc))
        fn = collect_fleet_status if mode == "status" else run_fleet_doctor
        report = fn(
            targets,
            repo_root=args.repo_root,
            unit_overrides=overrides,
            timeout=max(1, min(args.timeout, 30)),
        )
        if args.markdown_out is not None:
            args.markdown_out.write_text(render_fleet_markdown(report), encoding="utf-8")
        print(json.dumps(report, sort_keys=True))
        return 0 if report["ok"] else 1

    if raw and raw[0] == "release":
        raw = raw[1:]
    parser = argparse.ArgumentParser(prog="chaos_release.py", description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="JSON list of target repo specs")
    parser.add_argument("--stages", nargs="+", default=list(STAGES), choices=STAGES)
    parser.add_argument("--markdown-out", type=Path, default=None)
    args = parser.parse_args(raw)
    targets = _load_optional_manifest(args.manifest)
    assert targets is not None
    report = orchestrate_release(targets, stages=tuple(args.stages))
    if args.markdown_out is not None:
        args.markdown_out.write_text(render_markdown_summary(report), encoding="utf-8")
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
