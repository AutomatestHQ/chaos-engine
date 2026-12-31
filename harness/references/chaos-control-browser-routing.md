---
description: Automatic user-profile-first browser and native OS UI control routing via ChaosControl when no host browser MCP is active (#1489).
---

# ChaosControl Browser & Native OS UI Routing

When a task needs browser or desktop UI interaction (authenticated portals, GitHub `user-attachments` video uploads, OAuth apps, native file pickers) and no host-native browser MCP tool is active, detect and route through `chaos-control` automatically.

## 1. Capability Discovery (Read-Only Phase 0)

1. Locate `chaos-control` (`which chaos-control`, `~/.local/bin/chaos-control`, `~/.local/share/chaos-control/chaos-control`) or inspect `tool.py doctor --json` (`chaosControl`).
2. Run read-only probes with clean AT-SPI2 Python resolution (Linux: ensure `/usr/bin` or ChaosControl's `.venv/bin` precedes ChaosEngine's managed Python shim so `gi.repository.Atspi` imports cleanly):
   - `chaos-control doctor --json` -> check `systemd_service` (`pass`), `readiness.live_browser_attach_ready`, and active desktop nickname.
   - `chaos-control devices` -> confirm `[desktop] <nick> (<platform>) ... status=active`.

## 2. User-Profile-First Browser Control Ladder

1. **Mode 1 (`live_attach`):** When `live_browser_attach_ready == true`, open via `browser.open` with `mode: "live_attach"`, `tab_policy: "new_tab"` in the user's running profile.
2. **Mode 2 (`native-os`, default when `live_attach == false`):**
   - Open the URL in the user's existing default browser profile via `app.deeplink` (`xdg-open` on Linux, `open` on macOS, `FileProtocolHandler` on Windows).
   - Focus and inspect with `desktop.focus_window`, `desktop.window_list`, `desktop.observe`, and `ui.tree`.
   - Drive web UI and native OS file pickers (e.g., GitHub `user-attachments` uploads) via `desktop.act_background`, `ui.replace_text`, `ui.key`, `ui.drag`, and `clipboard.set` under a signed `CampaignApprovalLease`:
     1. `chaos-control campaign investigate --target <nick> ...`
     2. `chaos-control campaign seal-lease ...` (ADR-003/ADR-005 `MAX_APPROVALS = 1`)
     3. `chaos-control campaign execute --lease <lease-id>`
   - **Never** launch a fresh isolated profile when the workflow relies on the user's authenticated session.
3. **Mode 3 (`isolated`):** Use ONLY for unauthenticated public pages, clean-state QA/visual tests, or when explicitly requested by the user.

## 3. Hard Security & Safety Boundaries

- **Zero cookie/credential export (`LIVE_PROFILE_COOKIE_EXPORT_FORBIDDEN`):** Never export or read browser cookies, storage state, or profile databases from a live user profile.
- **Strict auth & CAPTCHA handoff (`AUTH_OR_CAPTCHA_HANDOFF_REQUIRED`):** If the live user profile is signed out, hits 2FA, or hits a CAPTCHA / Cloudflare Turnstile / anti-bot gate, STOP immediately and ask the user to complete it in the visible browser. Never attempt to solve or bypass it.
- **Respect `blocked_apps.json` and `CHAOS_ENGINE_PROTECTED_CHECKOUTS` unconditionally.**
- **Restore prior focus / leave browser tidy** after foreground UI actions.
