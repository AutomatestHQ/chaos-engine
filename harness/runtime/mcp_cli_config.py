"""Layered mcp-cli config. Stdlib only. No proxy and no secret logging."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

DEFAULTS = {
    "mode": "stateless",
    "idleTimeoutSec": 120,
    "callTimeoutSec": 30,
    "startupTimeoutSec": 20,
}
SECRET_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])(?i:Bearer)(?:\s+|\\(?:[tnrf]|u000b|u00a0))+(?!\$\{[A-Za-z_][A-Za-z0-9_]*\}(?:\"|$))\S+|(?<![A-Za-z0-9_])(?:sk-[A-Za-z0-9]|xoxb-|ghp_))"
)
SPKI_PIN_RE = re.compile(r"^sha256/[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$")
ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
PROXY_MARKERS = ("proxy", "host-invoke", "host_invoke", "ft launch")


def playwright_preset() -> dict:
    version = os.environ.get("CHAOS_ENGINE_PLAYWRIGHT_MCP_VERSION", "0.0.28")
    return {
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", f"@playwright/mcp@{version}", "--headless"],
        "mode": "stateful",
        "idleTimeoutSec": 300,
        "callTimeoutSec": 60,
        "startupTimeoutSec": 30,
    }


def chaos_control_preset() -> dict:
    http_url = os.environ.get("CHAOS_CONTROL_HTTP_URL", "").strip()
    if http_url:
        return {
            "transport": "http",
            "url": http_url,
            "headers": {"Authorization": "Bearer ${CHAOS_MCP_BEARER_TOKEN}"},
            "mode": "stateful",
            "loopbackOnly": True,
            "idleTimeoutSec": 300,
            "callTimeoutSec": 60,
            "startupTimeoutSec": 30,
        }
    return {
        "transport": "stdio",
        "command": "python3",
        "args": ["-m", "chaos_control.mcp_server"],
        "mode": "stateful",
        "loopbackOnly": True,
        "idleTimeoutSec": 300,
        "callTimeoutSec": 60,
        "startupTimeoutSec": 30,
    }


def shaft_mcp_preset() -> dict:
    return {
        "transport": "stdio",
        "command": "shaft-mcp",
        "args": [],
        "env": {"SHAFT_MCP_TOOLSETS": "gateway"},
        "mode": "stateful",
        "loopbackOnly": True,
        "idleTimeoutSec": 300,
        "callTimeoutSec": 60,
        "startupTimeoutSec": 30,
    }


BUILTIN_PRESETS = {
    "playwright": playwright_preset,
    "chaos-control": chaos_control_preset,
    "shaft-mcp": shaft_mcp_preset,
}
_NON_LOOPBACK_FLAGS = frozenset({"--http", "--host", "--bind"})


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must be a JSON object")
    return data


def _servers_from(path: Path) -> dict[str, dict]:
    raw = _read_json(path).get("mcpServers") or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} mcpServers must be an object")
    return {str(name): dict(entry) for name, entry in raw.items() if isinstance(entry, dict)}


def _active_packs(project: Path) -> list[str]:
    manifest = _read_json(project / ".chaos-engine" / "manifest.json")
    packs = manifest.get("packs") or manifest.get("activePacks") or []
    if isinstance(packs, dict):
        packs = [name for name, on in packs.items() if on]
    return [str(item) for item in packs]


def _normalize(entry: dict) -> dict:
    merged = dict(DEFAULTS)
    merged.update(entry)
    if merged.get("url") and not entry.get("transport"):
        merged["transport"] = "http"
    merged.setdefault("transport", "stdio")
    for key in ("idleTimeoutSec", "callTimeoutSec", "startupTimeoutSec"):
        merged[key] = int(merged[key])
    merged["mode"] = str(merged.get("mode") or "stateless")
    return merged


def load_merged_servers(project: Path) -> dict[str, dict]:
    """Pack, then project, then user. Later layers win."""
    project = Path(project)
    merged: dict[str, dict] = {}
    pack_roots = [
        project / ".chaos-engine" / "packs",
        project / "harness" / "packs",
        project / "packs",
    ]
    for pack in _active_packs(project):
        for root in pack_roots:
            merged.update(_servers_from(root / pack / "mcp-cli.json"))
    merged.update(_servers_from(project / ".chaos-engine" / "mcp-cli.json"))
    merged.update(_servers_from(project / ".chaos-engine-user" / "mcp-cli.json"))
    return {name: _normalize(entry) for name, entry in merged.items()}


def server_entry_scope(project: Path, name: str) -> str:
    """Effective origin scope matching load_merged_servers() precedence."""
    project = Path(project)
    if name in _servers_from(project / ".chaos-engine-user" / "mcp-cli.json"):
        return "user"
    return "project"


def expand_env_vars(obj, env=None):
    env = os.environ if env is None else env

    def walk(value):
        if isinstance(value, str):
            missing = [name for name in ENV_RE.findall(value) if name not in env or env[name] == ""]
            if missing:
                raise ValueError(f"missing env var: {missing[0]}")
            return ENV_RE.sub(lambda match: env[match.group(1)], value)
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        return value

    return walk(obj)


def _proxy_errors(entry: dict) -> list[str]:
    transport = str(entry.get("transport") or "")
    if transport not in {"stdio", "http"}:
        return [f"refused transport {transport or 'unset'}; stdio and http only"]
    blob = " ".join(
        [
            str(entry.get("command") or ""),
            " ".join(str(arg) for arg in (entry.get("args") or [])),
            str(entry.get("url") or ""),
        ]
    ).casefold()
    if any(marker in blob for marker in PROXY_MARKERS):
        return ["refused proxy or host-invoke shape"]
    if entry.get("wrap") or entry.get("proxy"):
        return ["refused proxy or host-invoke shape"]
    return []


def _is_loopback_host(host: str) -> bool:
    h = host.strip().casefold().strip("[]")
    if h == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped.is_loopback
    return ip.is_loopback


def _check_bind_target(
    raw_target: str,
    spki_pin: str,
    label: str,
    *,
    allowed_schemes: frozenset[str] = frozenset({"http", "https", "ws", "wss"}),
    require_scheme: bool = False,
) -> list[str]:
    if require_scheme and "://" not in raw_target:
        return [f"invalid {label}: URL scheme required ({raw_target or 'unset'})"]
    candidate = raw_target
    if "://" not in raw_target:
        try:
            bare_ip = ipaddress.ip_address(raw_target.strip().strip("[]"))
        except ValueError:
            bare_ip = None
        if bare_ip is not None:
            candidate = f"http://[{bare_ip}]" if bare_ip.version == 6 else f"http://{bare_ip}"
        else:
            candidate = f"http://{raw_target}"
    try:
        parsed = urllib.parse.urlparse(candidate)
        host = (parsed.hostname or "").strip().casefold()
    except ValueError:
        return [f"invalid {label}: {raw_target}"]
    if not host:
        return [f"invalid {label}: {raw_target or 'unset'}"]
    if parsed.username is not None or parsed.password is not None:
        return [f"URL userinfo refused in {label}"]
    if parsed.scheme not in allowed_schemes:
        return [f"unsupported {label} scheme {parsed.scheme!r}: {raw_target}"]
    if parsed.scheme in {"http", "ws"}:
        if not _is_loopback_host(host):
            return [f"non-loopback HTTP/WS {label} refused without TLS/SPKI: {raw_target}"]
        return []
    if parsed.scheme in {"https", "wss"}:
        if not _is_loopback_host(host) and not SPKI_PIN_RE.fullmatch(spki_pin):
            return [f"non-loopback HTTPS/WSS {label} requires valid spkiPin (sha256/<44-char-b64>): {raw_target}"]
        return []
    return [f"unsupported {label} scheme {parsed.scheme!r}: {raw_target}"]


def _loopback_and_bearer_errors(name: str, entry: dict, *, scope: str) -> list[str]:
    errs: list[str] = []
    guarded = entry.get("loopbackOnly") is True or str(name).strip().casefold() in {
        "chaos-control",
        "chaos_control",
        "shaft-mcp",
        "shaft_mcp",
    }
    if not guarded:
        return errs
    spki_pin = str(entry.get("spkiPin") or "").strip()
    if spki_pin and not SPKI_PIN_RE.fullmatch(spki_pin):
        errs.append("spkiPin must match sha256/<44-char-base64>")
    args = [str(a) for a in (entry.get("args") or [])]
    for idx, tok in enumerate(args):
        flag, eq, val = tok.partition("=")
        if flag in _NON_LOOPBACK_FLAGS:
            raw_target = val if eq else (args[idx + 1] if idx + 1 < len(args) else "")
            if raw_target and not raw_target.startswith("-"):
                errs.extend(_check_bind_target(raw_target, spki_pin, "bind"))
    if str(entry.get("transport") or ("http" if entry.get("url") else "stdio")) in {"http", "https"}:
        url = str(entry.get("url") or "").strip()
        errs.extend(
            _check_bind_target(
                url,
                spki_pin,
                "endpoint",
                allowed_schemes=frozenset({"http", "https"}),
                require_scheme=True,
            )
        )
        headers = entry.get("headers") if isinstance(entry.get("headers"), dict) else {}
        auth_vals = [str(v).strip() for k, v in headers.items() if str(k).strip().casefold() == "authorization"]
        if len(auth_vals) > 1:
            errs.append("duplicate Authorization headers refused")
        elif not auth_vals or not auth_vals[0].startswith("Bearer "):
            errs.append("HTTP chaos-control/shaft-mcp endpoint requires Authorization: Bearer header")
        else:
            tok = auth_vals[0][7:].strip()
            if not ENV_RE.fullmatch(tok) and (scope == "project" or len(tok) < 16):
                errs.append("Bearer token must be ${ENV} or >= 16 chars (user scope only)")
    return errs


def validate_server_entry(name: str, entry: dict, *, scope: str) -> list[str]:
    errors = _proxy_errors(entry)
    errors.extend(_loopback_and_bearer_errors(name, entry, scope=scope))
    try:
        from runtime import mcp_policy as policy
    except ImportError:
        policy = None
    if policy is not None:
        owned = {alias.casefold() for aliases in policy.CLI_OWNED_MCP.values() for alias in aliases}
        if str(name).casefold() in owned or str(name).casefold() in policy.GITHUB_MCP_IDS:
            errors.append(f"refused CLI-owned server {name}")
    mode = str(entry.get("mode") or "stateless")
    if mode not in {"stateless", "stateful"}:
        errors.append("mode must be stateless or stateful")
    bounds = {
        "callTimeoutSec": (1, 600),
        "idleTimeoutSec": (10, 3600),
        "startupTimeoutSec": (5, 120),
    }
    for key, (low, high) in bounds.items():
        if key not in entry and key != "callTimeoutSec":
            continue
        if key not in entry:
            continue
        try:
            value = int(entry[key])
        except (TypeError, ValueError):
            errors.append(f"{key} must be an integer")
            continue
        if value < low or value > high:
            errors.append(f"{key} out of range {low}..{high}")
    if scope == "project":
        text = json.dumps(entry)
        if SECRET_RE.search(text):
            errors.append("project mcp-cli.json rejects literal secrets; use ${ENV}")
        for arg in [entry.get("command"), *(entry.get("args") or [])]:
            raw = str(arg or "")
            if raw.endswith(".jar") and Path(raw).is_absolute():
                errors.append("project mcp-cli.json rejects workstation-absolute jar paths")
    if "maxToolOutputBytes" in entry:
        val = entry["maxToolOutputBytes"]
        if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
            errors.append("maxToolOutputBytes must be a positive integer")
    if "flattenStructuredContent" in entry and not isinstance(entry["flattenStructuredContent"], bool):
        errors.append("flattenStructuredContent must be a boolean")
    if "descriptionOverrides" in entry:
        ov = entry["descriptionOverrides"]
        if not isinstance(ov, dict) or any(
            not isinstance(k, str)
            or not k.strip()
            or not isinstance(v, dict)
            or set(v.keys()) != {"paths"}
            or not isinstance(v["paths"], list)
            or not v["paths"]
            or not all(isinstance(p, str) and p.strip() and all(s.strip() for s in p.split(".")) for p in v["paths"])
            for k, v in ov.items()
        ):
            errors.append("descriptionOverrides must map tool names to {paths: [non-empty dotted strings]}")
    return errors


def _scope_path(project: Path, scope: str) -> Path:
    if scope == "project":
        return project / ".chaos-engine" / "mcp-cli.json"
    if scope == "user":
        return project / ".chaos-engine-user" / "mcp-cli.json"
    raise ValueError("scope must be user or project")


def _write(path: Path, servers: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"mcpServers": servers}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def save_server_entry(project: Path, name: str, entry: dict, *, scope: str = "user") -> Path:
    errors = validate_server_entry(name, entry, scope=scope)
    if errors:
        raise ValueError("; ".join(errors))
    path = _scope_path(Path(project), scope)
    servers = _servers_from(path)
    servers[name] = entry
    _write(path, servers)
    return path


def remove_server_entry(project: Path, name: str, *, scope: str = "user") -> bool:
    path = _scope_path(Path(project), scope)
    servers = _servers_from(path)
    if name not in servers:
        return False
    del servers[name]
    _write(path, servers)
    return True


def resolve_command(entry: dict) -> list[str]:
    command = str(entry.get("command") or "")
    if command in {"python3", "python", "py"}:
        command = sys.executable
    args = [str(arg) for arg in (entry.get("args") or [])]
    if not command:
        raise ValueError("stdio server requires command")
    return [command, *args]
