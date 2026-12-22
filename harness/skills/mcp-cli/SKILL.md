---
name: mcp-cli
description: "Call MCP servers via tool.py mcp (opt-in leases)."
---

# mcp-cli

Prefer a healthy first-party CLI; no graphify MCP, no GitHub MCP while `gh` is healthy.

1. Pick stdio or http. Write secrets as `${ENV}` only.
2. Stateful only for a browser, database, or slow JVM server; else stateless ([server-modes-and-timeouts.md](references/server-modes-and-timeouts.md)).
3. Run `chaos-engine tool mcp add ...` or `mcp add --preset playwright`.
4. Call with `chaos-engine tool mcp call <server> <tool> --json '{}'`.
5. Stop a heavy lease with `chaos-engine tool mcp session stop <server>`.

`disableTools`/`enableTools` hide tools and fail `call` with `MCP_TOOL_DISABLED_BY_POLICY`; `toolsOverride` sets sanitized descriptions/hints. Errors are scrubbed. Host `.mcp.json` only for interactive OAuth; no proxy or host-invoke wrapper.

No docs MCP lease, or it returns 429/5xx/refused: follow [prefer-cli-over-mcp](../../references/prefer-cli-over-mcp.md) (`Accept: text/markdown`, `/llms.txt`, never `llms-full.txt`).
