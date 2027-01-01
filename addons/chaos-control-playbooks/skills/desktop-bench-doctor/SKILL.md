---
name: desktop-bench-doctor
description: Use when checking desktop automation readiness, VRAM/thermal ceilings, SPDX model allowlists, or 10-host MCP wiring before live runs.
license: MIT
---

# Desktop Bench Doctor

Parent: [chaos-control-playbooks](../../SKILL.md). Pair: [desktop-live](../desktop-live/SKILL.md).

1. Run `chaos_ctl.py doctor --json` and `validate-bind`.
2. Verify OS gates: Windows UIPI (no blind `LLMHF_INJECTED` drop), macOS TCC, Linux AT-SPI2/Wayland Portal.
3. GPU ceiling: single-model mutex, `<= 4,740 MiB` VRAM, pause `90C`, abort `95C`.
4. SPDX allowlist: `OsPredicate`, `OculiX 4.0`, `Tess4J`, `Dexter-1-0.8B`, `Qwen3-VL-2B-Instruct`, `OmniParser-v2.0 icon_detect_v3`.
5. Validate changed presets offline before persisting; keep fallback on failure.
6. Smoke-check read-only tools via `tool.py mcp verify <server> --contract <json>`.
7. Relay/queue check: verify `# X-ChaosControl-Managed: v4` unit, `GET /health` `drive_worker_configured: true` & `drive_owner_hash_salt_missing: false`, and Linux `gi` (AT-SPI2) importable.
