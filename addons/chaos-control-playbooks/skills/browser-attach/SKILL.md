---
name: browser-attach
description: Use when attaching to an existing Chromium/Chrome DevTools browser session via ChaosControl or Playwright/SHAFT.
license: MIT
---

# Browser Live Attach

Parent router: [chaos-control-playbooks](../../SKILL.md).

## Workflow

1. Attach to loopback debugging endpoints only (`127.0.0.1` / `localhost` via `DevToolsActivePort` WebSocket when Chrome 136+ is active).
2. Inspect DOM state via `browser.dom` before calling `browser.act`; keep navigation explicit with `browser.navigate`.
3. Close only handles opened by the session (`browser.close`) and never expose remote debugging ports on `0.0.0.0`.
4. Prefer `tool.py mcp add playwright --preset playwright` for clean headless runs and `chaos-control` for already-authenticated live tabs.
