"""Layered mcp-cli config. Stdlib only. No proxy and no secret logging."""
from __future__ import annotations
import ipaddress
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
from runtime import atomic_io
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
def chaos_control_live_preset() -> dict:
    preset = chaos_control_preset()
    preset["liveDesktop"] = True
    return preset
def _local_node_tool_preset(binary: str, project_root: str = ".") -> dict:
    return {
        "transport": "stdio",
        "command": binary,
        "args": ["mcp", "--cwd", project_root],
        "mode": "stateful",
        "compact": True,
        "idleTimeoutSec": 300,
        "callTimeoutSec": 60,
        "startupTimeoutSec": 30,
    }
BUILTIN_PRESETS = {
    "playwright": playwright_preset,
    "chaos-control": chaos_control_preset,
    "chaos-control-live": chaos_control_live_preset,
    "shaft-mcp": shaft_mcp_preset,
    "fast-anything": lambda: _local_node_tool_preset("fast-anything"),
    "shrink-anything": lambda: _local_node_tool_preset("shrink-anything"),
}
TOOL_SELECTOR_MACROS = frozenset({"@all", "@read-only", "@write", "@destructive"})
AUTH_ROLES = frozenset({"consumption", "admin"})
CAPABILITY_SCHEMA_VERSION = 1
WELL_KNOWN_PATHS = ("/.well-known/mcp.json", "/.well-known/agent-card.json", "/v1/capabilities")
_NON_LOOPBACK_FLAGS = frozenset({"--http", "--host", "--bind"})
_HOST_TOKEN_RE = re.compile(r"^[A-Za-z0-9._:\[\]-]+$")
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
    return {str(name): tool_selector_aliases(dict(entry)) for name, entry in raw.items() if isinstance(entry, dict)}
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
    if transport not in {"stdio", "http", "sse", "streamable-http"}:
        return [f"refused transport {transport or 'unset'}; stdio and http/sse/streamable-http only"]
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
def _parse_host_only(h: str) -> str:
    raw = str(h or "").strip()
    if not raw or any(c.isspace() or c in ",@/" for c in raw) or not _HOST_TOKEN_RE.fullmatch(raw):
        return ""
    if raw.startswith("["):
        return raw[1 : raw.find("]")].casefold() if "]" in raw[2:] else ""
    return (raw.rsplit(":", 1)[0] if raw.count(":") == 1 else raw).casefold()
def host_allowed(host_header: str, entry: dict) -> bool:
    """DNS-rebinding Host allowlist: loopback always allowed; LAN/Tailscale must be listed."""
    host = _parse_host_only(host_header)
    if not host:
        return False
    if _is_loopback_host(host):
        return True
    return any((p := _parse_host_only(str(x))) and (p == host or (p.startswith("*.") and host.endswith(p[1:]) and len(host) > len(p) - 1)) for x in (entry.get("allowedHosts") or ()))
def _macro_match(macro: str, tool: dict) -> bool:
    a = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}
    return True if macro == "@all" else (a.get("readOnlyHint") is True if macro == "@read-only" else (a.get("destructiveHint") is True if macro == "@destructive" else a.get("readOnlyHint") is not True))
def resolve_tool_selector(selector: object, tools: list[dict]) -> set[str]:
    """Expand selector fail-closed; unknown literal tool names raise ValueError."""
    if not selector:
        return set()
    by_name = {str(t.get("name") or ""): t for t in tools if isinstance(t, dict) and t.get("name")}
    out: set[str] = set()
    for raw in selector if isinstance(selector, (list, tuple, set, frozenset)) else ():
        tok = str(raw or "").strip()
        if not tok:
            raise ValueError("empty tool selector entry")
        if tok.startswith("@"):
            if tok not in TOOL_SELECTOR_MACROS:
                raise ValueError(f"unknown tool selector macro {tok!r}")
            out.update(n for n, t in by_name.items() if _macro_match(tok, t))
        elif tok in by_name:
            out.add(tok)
        else:
            raise ValueError(f"unknown tool {tok!r} in selector (fail-closed)")
    return out
def validate_tool_selectors(entry: dict, tools: list[dict]) -> dict[str, set[str]]:
    return {k: resolve_tool_selector(entry.get(k), tools) for k in ("enableTools", "disableTools", "requireApprovalForTools")}
MCP_TOOL_DISABLED = "MCP_TOOL_DISABLED_BY_POLICY"
OVERRIDE_DESC_MAX = 160
_INJECT_RE = re.compile(r"(?i)(ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|other)|disregard\b|you\s+must\b|always\s+(?:call|use|run|invoke|prefer)\b|never\s+(?:tell|reveal|mention|ask)\b|do\s+not\s+(?:tell|reveal|mention|ask|inform)\b|system\s+prompt|<\s*/?\s*(?:important|system|instructions?)\s*>|\bimportant\s*:)")
def sanitize_tool_description(text: object, max_chars: int = OVERRIDE_DESC_MAX) -> str:
    """Drop imperative/injection sentences, collapse whitespace, cap length."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", re.sub(r"(?is)<\s*(important|system|instructions?)\s*>.*?<\s*/\s*\1\s*>", " ", str(text or "")))
    out = " ".join(" ".join(p for p in parts if p.strip() and not _INJECT_RE.search(p)).split())
    return out if len(out) <= max_chars else out[: max_chars - 3].rstrip() + "..."
def tool_disabled_by_policy(entry: dict, tool: str, sel: dict[str, set[str]]) -> bool:
    en = "enableTools" in entry and entry["enableTools"] is not None
    return (en and tool not in sel["enableTools"]) or tool in sel["disableTools"]
def tool_policy_view(entry: dict, tools: list[dict]) -> list[dict]:
    """tools/list side of the dual gate: hide disabled tools, apply sanitized toolsOverride."""
    sel = validate_tool_selectors(entry, tools)
    ov = entry.get("toolsOverride") or entry.get("tools_override") or {}
    out: list[dict] = []
    for t in tools:
        n = str(t.get("name") or "")
        if tool_disabled_by_policy(entry, n, sel):
            continue
        o = ov.get(n) if isinstance(ov, dict) else None
        if isinstance(o, dict):
            ann = dict(t["annotations"]) if isinstance(t.get("annotations"), dict) else {}
            if isinstance(o.get("readOnlyHint"), bool):
                ann["readOnlyHint"] = o["readOnlyHint"]
            if isinstance(o.get("destructiveHint"), bool):
                ann["destructiveHint"] = o["destructiveHint"] or ann.get("destructiveHint") is True
            t = {**t, "description": sanitize_tool_description(o.get("description") or t.get("description")), "annotations": ann}
        out.append(t)
    return out
def is_admin_tool(entry: dict, tool_name: str, annotations: dict | None = None) -> bool:
    return (isinstance(annotations, dict) and annotations.get("destructiveHint") is True) or tool_name in (entry.get("adminTools") or ())
def assert_tool_role_allowed(entry: dict, tool_name: str, annotations: dict | None = None) -> None:
    role = str(entry.get("authRole") or "consumption").strip().casefold()
    if role != "admin" and is_admin_tool(entry, tool_name, annotations):
        raise PermissionError(f"admin tool {tool_name!r} refused under authRole={role!r}")
def normalize_capabilities_doc(doc: dict) -> dict:
    if not isinstance(doc, dict):
        raise ValueError("capabilities descriptor must be a JSON object")
    lst = lambda k: [str(x) for x in (doc.get(k) or ())] if isinstance(doc.get(k), (list, tuple)) else []
    flags = doc.get("flags")
    return {"schemaVersion": CAPABILITY_SCHEMA_VERSION, "modes": lst("modes"), "platforms": lst("platforms"), "resourceGuides": lst("resourceGuides"), "flags": {str(k): bool(v) for k, v in flags.items()} if isinstance(flags, dict) else {}, "clientBindingHeader": "X-Client-Id", "authSplit": {"consumption": "read/non-destructive", "admin": "destructive/management"}}
def bind_client_profile(project: Path, client_id: str, profile: str, *, server: str | None = None) -> Path:
    cid, prof = str(client_id or "").strip(), str(profile or "").strip()
    if not cid or not prof:
        raise ValueError("client_id and profile must be non-empty")
    path = _scope_path(Path(project), "user")
    data = _read_json(path)
    bindings = data.get("clientBindings") if isinstance(data.get("clientBindings"), dict) else {}
    bindings[cid] = {"profile": prof, **({"server": server} if server else {})}
    data["clientBindings"] = bindings
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_io.atomic_write_json(path, data, indent=2, sort_keys=True)
    return path
def resolve_client_profile(project: Path, client_id: str) -> dict | None:
    b = _read_json(_scope_path(Path(project), "user")).get("clientBindings")
    return dict(b[client_id]) if isinstance(b, dict) and isinstance(b.get(client_id), dict) else None
def _extra_policy_errors(entry: dict) -> list[str]:
    errs = [f"{k} must be a positive integer" for k in ("maxInlineTokens", "maxTotalInlineTokens") if k in entry and (isinstance(entry[k], bool) or not isinstance(entry[k], int) or entry[k] <= 0)]
    for k in ("enableTools", "disableTools", "requireApprovalForTools", "adminTools", "allowedHosts"):
        if k in entry:
            v = entry[k]
            if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
                errs.append(f"{k} must be a list of non-empty strings")
            elif k in {"enableTools", "disableTools", "requireApprovalForTools"} and any(x.startswith("@") and x not in TOOL_SELECTOR_MACROS for x in v):
                errs.append(f"{k} has unknown macro")
    if "authRole" in entry and str(entry["authRole"]).casefold() not in AUTH_ROLES:
        errs.append("authRole must be consumption or admin")
    if "clientId" in entry and (not isinstance(entry["clientId"], str) or not entry["clientId"].strip()):
        errs.append("clientId must be a non-empty string")
    return errs
def validate_server_entry(name: str, entry: dict, *, scope: str) -> list[str]:
    errors = _proxy_errors(entry)
    errors.extend(_loopback_and_bearer_errors(name, entry, scope=scope))
    errors.extend(_extra_policy_errors(entry))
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
    for k in ("toolsOverride", "tools_override"):
        ov = entry.get(k)
        if ov is not None and (not isinstance(ov, dict) or any(not isinstance(v, dict) or set(v) - {"description", "readOnlyHint", "destructiveHint"} or not isinstance(v.get("description", ""), str) or any(h in v and not isinstance(v[h], bool) for h in ("readOnlyHint", "destructiveHint")) for v in ov.values())):
            errors.append(f"{k} must map tool names to {{description, readOnlyHint, destructiveHint}}")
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
    servers[name] = tool_selector_aliases(entry)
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
def tool_selector_aliases(entry: dict) -> dict:
    out = dict(entry)
    if "enabled_tools" in out and "enableTools" not in out:
        out["enableTools"] = out["enabled_tools"]
    if "disabled_tools" in out and "disableTools" not in out:
        out["disableTools"] = out["disabled_tools"]
    return out
