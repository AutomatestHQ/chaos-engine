---
name: chaos-control-playbooks
description: Use when automating live desktop, mobile, browser, visual (OculiX 4.0), or full-stack API/DB/CLI sessions via ChaosControl v4.1 or SHAFT MCP gateway.
license: MIT
---

# ChaosControl Live-Session Router

Load **one** sub-skill below. Prefer CLI fast paths when healthy; use stateful MCP leases (`tool.py mcp add chaos-control --preset chaos-control` or `tool.py mcp add shaft-mcp --preset shaft-mcp` with `SHAFT_MCP_TOOLSETS=gateway`) only for persistent sessions.

## Guardrails

- **Approval ceiling (`ADR-003` / `ADR-005`):** Execution leases enforce `MAX_APPROVALS = 1` (optional discovery gate adds `MAX_DISCOVERY_GATE_APPROVALS = 1`, `TOTAL_CAMPAIGN_APPROVALS_MAX = 2`, `0` mid-run/post-run prompts). Defer unexpected UI drift to `unexpected_findings[]`.
- **Loopback default:** Keep HTTP binds on `127.0.0.1`, `localhost`, or `::1` with `Authorization: Bearer ${CHAOS_MCP_BEARER_TOKEN}` (`>= 16` chars). Non-loopback binds (`0.0.0.0`, `::`, LAN hosts) require TLS and an explicit `spkiPin`.
- **Surface isolation:** Keep Android foreground Display-0 distinct from Shizuku VirtualDisplay surfaces, and never leak tokens, UDIDs, or personal hostnames into project configs.
- **Local VLM:** Opt-in `FlatActionSchema` maps actions to `[0..1000]` coordinates; strict `PlanStep` schemas reject undeclared optional fields before a local model spends its request budget.

## Quickstart (`scripts/chaos_ctl.py`)

```bash
python3 addons/chaos-control-playbooks/scripts/chaos_ctl.py doctor --json
python3 addons/chaos-control-playbooks/scripts/chaos_ctl.py preset chaos-control
python3 addons/chaos-control-playbooks/scripts/chaos_ctl.py preset shaft-mcp
python3 addons/chaos-control-playbooks/scripts/chaos_ctl.py validate-bind --url http://127.0.0.1:8787/mcp --bearer-env CHAOS_MCP_BEARER_TOKEN
```

## Sub-Skills

- [desktop-live](skills/desktop-live/SKILL.md) — Windows UIA/WinCore, macOS AX/TCC, Linux AT-SPI2/Wayland live-window control.
- [mobile-live](skills/mobile-live/SKILL.md) — Android Display-0 / Shizuku VirtualDisplay and iOS WDA live attach (`attachMode=LIVE`).
- [browser-attach](skills/browser-attach/SKILL.md) — Chrome DevTools active-port WebSocket attach and Playwright live-session handoff.
- [visual-oculix](skills/visual-oculix/SKILL.md) — OculiX 4.0 / OCR POM grounding cascade and HiDPI-safe visual assertions.
- [fullstack-api-db-cli](skills/fullstack-api-db-cli/SKILL.md) — Stateless API/DB checks, scoped CLI execution, and `shaft.*` 4-verb gateway discovery.
- [voice-duplex-session](skills/voice-duplex-session/SKILL.md) — Duplex voice/audio loops and barge-in.
- [desktop-bench-doctor](skills/desktop-bench-doctor/SKILL.md) — Readiness, VRAM/thermal ceiling, SPDX allowlist.

## Governance Helpers

- `scripts/cross_device_continuity_governor.py` — Clean-room cross-device continuity SAS commit-reveal, capability matrix, dual-signed manifest, and keepalive planner.
- `scripts/fleet_mesh_target_router.py` — Fleet mesh target router enforcing peer/slot bounds under `MAX_APPROVALS = 1`.
- `scripts/apple_fleet_and_zeromac_ci_router.py` — Opt-in `mobile-ios` (Tier-1/Tier-2), `desktop-macos`, and Zero-Mac CI stage router (`+0 B` L1).
