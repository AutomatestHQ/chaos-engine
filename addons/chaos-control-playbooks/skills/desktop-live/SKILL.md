---
name: desktop-live
description: Use when automating live Windows, macOS, or Linux desktop windows via ChaosControl or SHAFT Appium/desktop drivers.
license: MIT
---

# Desktop Live Automation

Parent router: [chaos-control-playbooks](../../SKILL.md). Siblings: [voice-duplex-session](../voice-duplex-session/SKILL.md), [desktop-bench-doctor](../desktop-bench-doctor/SKILL.md).

## Workflow

1. Probe readiness (`desktop.readiness`, `desktop.window_list`) before input; prefer `desktop.act_background` over `desktop.focus_window`.
2. Check Windows UIPI parity (no blind `LLMHF_INJECTED` filter), macOS TCC grants, Linux AT-SPI2 / Wayland Portal.
3. Wire all 10 hosts via `tool.py mcp --connect-preset chaos-control-live` (optional `--automation-read-root`/`--automation-write-root` on `.grok/config.toml`).
4. Keep actions under `MAX_APPROVALS = 1`; log unexpected dialogs in `unexpected_findings[]`.
5. VRAM/SPDX firewall (`<= 4,740 MiB`, `90C`/`95C`): default `OsPredicate`+`OculiX 4.0`+`Tess4J` (`0 MiB`); optional `Dexter-1-0.8B`/`Qwen3-VL-2B`/`OmniParser-v2.0`; reject `VLX-Decide-1.0-2B`, `Qwen2.5-VL-3B`, `LiquidAI/d1-2B`, `AGPL-3.0`.
