# Server modes and timeouts

Stateless is the default. Each `tool.py mcp call` starts the declared server, performs one MCP request, and exits. No background process remains.

Stateful mode is opt-in per server. It keeps one loopback lease until `idleTimeoutSec` (default 120, range 10–3600). Each call uses `callTimeoutSec` (default 30, range 1–600). The lease binds `127.0.0.1` and stores its token in `.chaos-engine-state/mcp-sessions/` with mode 0600. It is not a traffic proxy and it does not wrap the host.

## 4-Tool Lazy MCP Gateway & Root Confinement Pattern

When integrating multi-app suites whose individual MCP servers expose 20–35 KB of tool schemas each:
- Route through one compact 4-tool stdio gateway (`list_apps`, `find_tools`, `describe_tool`, `call_tool`, ~1.6 KB total) that lazy-starts `<app>-cli mcp` children on demand with bounded startup/list/call deadlines; when `find_tools` matches nothing, return `"tools": []` plus a `hint` naming app `command` tools (e.g. `command_list`) for `describe_tool` follow-up rather than executing command runners implicitly.
- Gate child activation on one atomic `0600` consent file (`apps.json`): removing `apps.json` causes the next tool call to stop idle children immediately and return the disabled-consent error without waiting for in-flight calls, while an in-flight call finishes and stops its child server only if consent is still disabled then. Pass `--headless` alongside explicit `--automation-read-root` / `--automation-write-root` flags whenever CLI folder confinement must hold even if an enabled GUI window (which otherwise uses its own window `agent_folders`) is open.
