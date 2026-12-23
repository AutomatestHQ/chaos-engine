# Compatibility

This package is chaos-engine 2.20261223.22.

`bin/chaos-engine.pyz` bundles `tool.py` and the portable `runtimeFiles` from `distributions.json`. It needs the `python` command on CPython 3.10+. It does not bundle SHAFT `scripts/agents` modules. Native client load is not claimed; validate in the client first.

| Client | Discovery |
| --- | --- |
| Codex | `.codex-plugin/plugin.json` and `.mcp.json` |
| Claude Code | `.claude-plugin/plugin.json` |
| Cursor | `.cursor-plugin/plugin.json` |
| Antigravity | `agy plugin` |
| Vercel `skills` / Context7 `ctx7` | skill folders |
| Managed agents | `.agents` workspace repo mount |
