# ChaosControl v3.2 Multi-Device & Single-Approval Batch Law

Remote paired Android (`versionCode=34`) + Desktop automation spec (`ChaosEnvelope v3`). Zero PII: keep relay hosts, tokens, and device IDs parameterized via env/config.

## 1. Dual-Slot Multi-Device Registry (`1 Android + 1 Desktop`)

- Manage simultaneous paired targets in `chaos-control/devices/registry.json`: Linux (`AT-SPI2`), Windows (`UIA`), and macOS (`AXUIElement`).
- **Desktop non-focus-stealing ops:** `desktop.act_background` (assert `focus_stolen: false`), `desktop.guide_annotate`, `desktop.readiness`, scoped dispatch via `cli.exec_scoped` (`shell=False`), and Wayland Portal `0600` `restore_token` persistence.

## 2. Hard Single-Upfront-Approval Law (`MAX_APPROVALS = 1`)

1. **Phase 0 (silent pre-flight):** read-only investigation only (`0` side effects, `0` background display/session mutations).
2. **Phase 1 (single approval):** one upfront user approval covering the complete action plan (`0` prompts during/after execution).
3. **Phase 2 (`POST /batch`):** untainted single-process `ChaosEnvelope v3` execution carrying `BatchApprovalLease`, `batch_preauthorized: true`, `steps_sha256` digest over `steps[]`, explicit intermediate `"stop_bg_on_complete": false` (relay defaults `stop_bg_on_complete` to `true`, backed by `CHAOS_IDLE_BG_TIMEOUT_S=90`), and `on_fail: "skip_and_record"` appending anomalies to `unexpected_findings[]`.
4. **Phase 3 (teardown):** deterministic `stop_bg` inside a `finally:` block.
5. **Irreversible-commit carve-out:** keep `"require_confirm_before_commit": true` (`require_user_confirmation`) and pause before commit prior to payments, transfers, outbound messages/posts, destructive deletions, or OS security/permission changes — see [android-background-control.md](android-background-control.md#2-asynchronous-background-worker--irreversible-action-gates).

## 3. Android v3.2 (`versionCode=34`) & 3-Layer Observation

- **Lifecycle & overlay:** warm Shizuku `IBinder` `UserService` lease; trampoline cold-start recovery (`am force-stop` + `am start -S --display <displayId>`); `90s` idle watchdog (`CHAOS_IDLE_BG_TIMEOUT_S=90`); Display-0 two-window `ChaosGuideOverlayManager`.
- **UI actions:** `ui.replace_text` (atomic UTF-8 / RTL), `ui.assert_header`, `ui.scroll_until_visible`, `ui.if_present_tap`, `ui.wait_tree_settle`, `ui.observe_state`.
- **3-layer payload:** `clocks_ms` timing telemetry, `@n1..@nK` compact semantic tree + `changed_nodes` diff, and `exclude_packages`-masked Set-of-Mark (SoM) frames.
