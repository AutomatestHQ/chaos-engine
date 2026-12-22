#!/usr/bin/env python3
"""Unified host-exclusive adapter matrix for hookless and newly-hooked bots."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from runtime import aider_host
from runtime import grok_bot_host
from runtime import openbot_host

ALL_HOSTS = ("openbot", "aider", "grok-bot", "muse-cloud", "muse-code", "crush", "goose", "junie", "windsurf", "zed", "cline", "roo")
MCP = {"command": "python3", "args": [".chaos-engine/tool.py", "mcp-gate-serve"]}
PTR = "Read `.chaos-engine/references/bot-entry.md` and call `chaos_bootstrap` before mutating tools.\n"
def _launch(host: str) -> str:
    return f"python3 .chaos-engine/hooks/launch.py {host}"

def _w(p: Path, content: str | dict) -> str:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(content, indent=2) + "\n" if isinstance(content, dict) else content, encoding="utf-8")
    return str(p)

def emit_adapters(project: Path, target: str) -> list[str]:
    root, out = Path(project), []
    for h in (ALL_HOSTS if target == "all-hookless" else (target,)):
        if h == "openbot":
            out.extend(openbot_host.emit_openbot_bundle(root))
        elif h == "aider":
            out.extend(aider_host.emit_aider_bundle(root))
        elif h == "grok-bot":
            out.extend(grok_bot_host.emit_grok_bot_bundle(root))
        elif h == "muse-code":
            _w(root / ".muse/hooks.json", {"hooks": {"PreToolUse": [{"command": _launch("muse-code"), "permissionDecision": "deny"}]}}); out.append(".muse/hooks.json")
        elif h == "muse-cloud":
            _w(root / ".chaos-engine/manifests/muse-cloud-mcp.json", {"name": "chaos-engine-gate", "transport": "streamable-http", "url": "http://127.0.0.1:8765/mcp"}); out.append(".chaos-engine/manifests/muse-cloud-mcp.json")
        elif h == "crush":
            c = _launch("crush")
            _w(root / ".crush.json", {"hooks": {"SessionStart": c, "PreToolUse": {"command": c, "on_error": "deny"}, "PreCompact": c, "PostCompact": c}, "mcp": {"chaos-engine-gate": MCP}})
            _w(root / "CRUSH.md", PTR); out.extend([".crush.json", "CRUSH.md"])
        elif h == "goose":
            _w(root / ".goose/plugins/chaos-engine/hooks/hooks.json", {"PreToolUse": [{"command": _launch("goose"), "on_failure": "block"}]})
            _w(root / ".goosehints", PTR); out.extend([".goose/plugins/chaos-engine/hooks/hooks.json", ".goosehints"])
        elif h == "junie":
            _w(root / ".junie/AGENTS.md", PTR); _w(root / ".junie/mcp/mcp.json", {"mcpServers": {"chaos-engine-gate": MCP}}); out.extend([".junie/AGENTS.md", ".junie/mcp/mcp.json"])
        elif h == "windsurf":
            _w(root / ".windsurf/rules/chaos-engine.md", "---\ntrigger: always_on\n---\n" + PTR)
            ws = [{"command": _launch("windsurf") + " PreToolUse", "show_output": True}]
            _w(root / ".windsurf/hooks.json", {"hooks": {k: ws for k in ("pre_write_code", "pre_run_command", "pre_mcp_tool_use")}}); out.extend([".windsurf/rules/chaos-engine.md", ".windsurf/hooks.json"])
        elif h == "zed":
            _w(root / ".rules", "@AGENTS.md\n" + PTR); out.append(".rules")
        elif h == "cline":
            _w(root / ".clinerules", PTR); out.append(".clinerules")
        elif h == "roo":
            _w(root / ".roo/rules/chaos-engine.md", PTR); out.append(".roo/rules/chaos-engine.md")
        else:
            raise ValueError(f"unsupported adapter host: {h}")
    return out

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--emit", required=True, choices=(*ALL_HOSTS, "all-hookless"))
    ap.add_argument("--project", type=Path, default=Path.cwd())
    a = ap.parse_args(argv)
    print(json.dumps({"emitted": emit_adapters(a.project, a.emit)}))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
