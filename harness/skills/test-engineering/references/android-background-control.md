# Android Background Screen Control (`ChaosControl` Route 0, Route A & Route B)

Off-screen Android 12+ `VirtualDisplay` control that keeps the user's `displayId=0` untouched.

## 1. Route Selection Matrix

| Route | When to use | Transport & Runtime |
| --- | --- | --- |
| **Route 0 (`ChaosControl` Relay + Task Queue Bus)** | **Default** for remote/cloud sandbox agents with a paired phone and no local PC/ADB | Outbound TLS 1.3 + HMAC-SHA256 WebSocket relay (`wss://<relay-host>/ws`) + atomic queue bus; `org.automatest.chaoscontrol` (Shizuku `uid 2000` `UserService`) |
| **Fast Path (`adb shell` / `shaft-cli mobile deeplink`)** | Local ADB attached; one-shot launch or deeplink verification | Direct local `adb` / `shaft-cli` |
| **Route A (`scripts/android_bg_ctl.py`)** | Local PC/ADB attached; deterministic off-screen `VirtualDisplay` actions | `scripts/android_bg_ctl.py` + `BgDisplayHelper.java` |
| **Route B (`shaft-cli` / `shaft-mcp`)** | Persistent multi-test headless Appium/SHAFT session | `shaft-cli` / `shaft-mcp` |

## 2. Asynchronous Background Worker & Irreversible Action Gates

1. **Zero-Prompt Batching & Untainted Workers:** Dispatch a single self-contained batch task via the Route 0 queue bus (or delegate multi-step API work to an untainted background worker) rather than issuing per-step shell HTTP calls from a tainted chat turn.
2. **Mandatory Display Self-Teardown (`90s` Watchdog) & v3.2 Multi-Batch Guard:** Relay defaults `"stop_bg_on_complete": true` (backed by `CHAOS_IDLE_BG_TIMEOUT_S=90`, `active_runs == 0` guard, `/healthz`). For v3.2.0 (`versionCode=34`) multi-device `MAX_APPROVALS = 1` Phase 0–3 batches, pass explicit `"stop_bg_on_complete": false` on intermediate calls and tear down with `stop_bg` in `finally:` -> [chaos-control-multidevice-v3.md](chaos-control-multidevice-v3.md).
3. **Irreversible Commit Gate:** Always set `"require_confirm_before_commit": true` (`require_user_confirmation`) and pause before commit prior to payments, transfers, outbound messages/posts, destructive deletions, or OS security/permission changes.
4. **Single-Instance Android Task Focus Check:** Verify the target package does not currently hold foreground focus on `displayId=0` (`"force_move": false`) before moving or launching it onto an off-screen `VirtualDisplay`.

## 3. Route 0 Workflow & Context-Budget Rules

### Outbound TLS WebSocket Relay

- `ChaosControl` maintains an outbound TLS 1.3 + HMAC-SHA256 WebSocket tunnel (`wss://<relay-host>/ws`) with RFC 6455 multi-fragment frame reassembly to `chaos-control-relay` (`POST /rpc`, `POST /batch`, `POST /goal`, and background queue worker).

### Atomic At-Most-Once Queue Lifecycle

1. **Enqueue:** Write `task-<task_id>.json` into `<queue-folder-id>` with `task_id`, `goal`, `steps`, `max_steps`, `require_confirm_before_commit: true`, and `stop_bg_on_complete: true`.
2. **Execute (at-most-once):** The relay worker polls every `3s` while `phone_connected` is `true`, atomically renames `task-<task_id>.json` -> `DONE_task-<task_id>.json` before execution (preventing duplicate runs), executes deterministic `steps` or a server-side `gemini-2.5-flash` tool loop, runs `stop_bg` on completion (backed by the `90s` idle watchdog), and writes `result-<task_id>.json` to `<results-folder-id>`.
3. **Read Result:** Read `result-<task_id>.json` (`status`, `summary`, `steps_executed`, `output`).

### Context-Budget & Supported `steps` Commands

- **Structured `tree` over pixels:** Prefer structured accessibility `tree` JSON (`text`, `desc`, `id`, `bounds`, `center`) capped at `max_nodes` `60–100` (~35 KB JSON budget) rather than raw `screenshot` pixel dumps.
- **Supported `steps` commands:**
  - Lifecycle: `ping`, `start_bg`, `stop_bg`
  - Navigation: `launch` (`package`, `force_move`), `deeplink` (`uri`, optional `package`), `wait_ms` (`ms`)
  - Inspection: `tree` (`max_nodes`)
  - Input: `tap` (`x`, `y`), `swipe` (`x1`, `y1`, `x2`, `y2`, `duration_ms`), `type` (`text` full Unicode)
  - Keys: `key` (`BACK`, `ENTER`, `DEL`, `APP_SWITCH`, `TAB`, `ESCAPE`, `SEARCH`; **never** `HOME` on isolated virtual displays)
