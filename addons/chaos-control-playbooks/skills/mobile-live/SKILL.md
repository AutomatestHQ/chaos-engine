---
name: mobile-live
description: Use when attaching to live Android or iOS sessions without resetting app state via ChaosControl or Appium.
license: MIT
---

# Mobile Live Automation

Parent router: [chaos-control-playbooks](../../SKILL.md).

## Workflow

1. Read `device.capabilities` and pick the target surface explicitly (`Display-0` foreground vs Shizuku `VirtualDisplay` background on Android; WDA session URL reuse on iOS).
2. Use `attachMode=LIVE` so existing sessions, logins, and app data stay intact (no uninstall/reset).
3. Use `ui.wait_tree_settle` / `ui.observe_state` between actions and cap retries cleanly.
4. Never commit device UDIDs, pairing keys, or SPKI pins into tracked files.
