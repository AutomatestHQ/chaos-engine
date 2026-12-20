---
name: desktop-live
description: Use when automating live Windows, macOS, or Linux desktop windows via ChaosControl or SHAFT Appium/desktop drivers.
license: MIT
---

# Desktop Live Automation

Parent router: [chaos-control](../../SKILL.md).

## Workflow

1. Probe readiness first (`desktop.readiness`, `desktop.window_list`) before issuing input actions.
2. Prefer background actions (`desktop.act_background`) when supported; call `desktop.focus_window` only when foreground input is required.
3. On Windows check UIPI elevation parity (`HWND` / `appTopLevelWindow`); on macOS verify TCC Accessibility/Screen Recording grants; on Linux verify AT-SPI2 / Wayland Portal availability.
4. Keep campaign actions under the upfront execution lease (`MAX_APPROVALS = 1`) and record unexpected dialogs in `unexpected_findings[]` instead of mid-run prompting.
