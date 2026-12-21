"""Doctor checks for host docs, MCP names, and marketplace sources."""
from __future__ import annotations
import json
from pathlib import Path
DOC_CAP = 32768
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
