---
name: agentic-cli-turn-detection
description: Use when building PTY/tmux state machines that detect agentic CLI turn completion and interactive user prompts without false positives.
license: MIT
---

# Agentic CLI Turn Detection & Notification State Machines

## 1. Core Invariant: Sub-Command Exit != Agent Turn End
An agentic CLI across all 10 ChaosEngine-supported providers (`claude`, `codex`, `grok`, `cursor`, `agy`, `copilot`, `opencode`, `gemini`, `grok-bot`, `openbot`) spawns many short-lived tool sub-commands and pauses silently during LLM reasoning. Treating `activeToolChildCount == 0` or brief stdout silence as `TASK_FINISHED` causes constant false alarms.

## 2. Positive Turn-End Gating (Once Per Turn)
For recognized agent sessions, emit `TASK_FINISHED` **at most once per turn** only when **all** conditions hold simultaneously:
1. **Genuine Prior Work:** Session entered `WORKING` via substantive viewport change (ignoring passive status-bar clock/token ticks) for at least `AGENT_MIN_WORKING_DURATION_MS` (`>=1.5s`; `>=5.0s` for raw shells; `>=3.5s` for streaming-only).
2. **Zero Active Tool Children:** `/proc` descendant scan shows `activeToolChildCount == 0` with sidecar heartbeat hysteresis (`>=5` CPU jiffies delta) and an exclusion list for persistent background daemons (`gitstatusd`, `ssh-agent`, `gpg-agent`, `dbus-daemon`, `fswatch`, `inotifywait`, `*-language-server`).
3. **Positive Idle-Prompt Match + Zero Active Indicators:** Bottom viewport matches a known idle agent input prompt (`❯`, `>`, `Type your message`, `? for shortcuts`) AND contains **zero** active-turn indicators (`esc to cancel`, `ctrl+c`, `N task(s)`, active Braille spinners, working verbs, or remote-agent active chrome).
4. **Continuous Settle Window:** The idle-prompt state remains continuously stable for `AGENT_TURN_END_SETTLE_MS` (`6s`) without reverting to working/streaming output.

## 3. Interactive Prompt (`NEEDS_INPUT`) & Noise Suppression
- **Prompt Priority:** Detect explicit approval/option prompts (`How would you like to proceed?`, `❯ 1.` option menus, `Allow once / Deny`, `[y/N]`, auth/SSH prompts) after brief quiescence (`600ms`, or `150ms` on BEL) and fire **once per prompt** (redact secret prompts from notification previews).
- **False-Match Filters:** Ignore prompt-like strings inside `--help` option listings, inline code / double-quoted spans, and static prose bullets.
- **Transient & Lifecycle Guards:**
  - `1.5s` post-resize (`SIGWINCH`) and post-bootstrap/reconnect settle guards.
  - `250ms` user-input echo guard and `1.2s` bracketed-paste echo guard.
  - Bell-storm throttle (`>5` BEL/s suppresses for `3s`), `8s` server-side `TASK_FINISHED` cooldown, and `15s` client dedup + `90s` staleness filter.
  - **Explicit Mute Preservation:** Treat an explicit empty watch list (`watchedSessionIds: []`) as an intentional mute — never fall back to "watch all" on reconnect or `WATCH_MODE_SET`.

## 4. 10-Provider Parity, Persistent MCP/LSP Sidecars & Foreground/Background `Done` Delivery
- **Persistent Harness & LSP Sidecars:** Exclude `language_server*` (both hyphen and underscore variants such as `language_server_linux_x64`) and `tool.py mcp` stdio gateway children from `activeToolChildCount` so idle interactive sessions never stay pinned in `WORKING`.
- **Wrapper Foreground PGID & Stale Hook Expiry:** Gate raw-shell foreground-PGID busy checks on `effectiveAgent == NONE` (after viewport/title/hook identification), and expire stale `hookSaysWorking` / `hookHasActiveSubagents` locks after `60s` of complete silence at a verified positive idle agent prompt with `activeToolChildCount == 0`.
- **Clear `Done` Pill & OS Notification Parity:** Render top-bar status pills as `Done` (not `Running`) on `TASK_FINISHED`, surface the foreground completion chip + confirm haptic on active tabs, and post OS notifications whenever notifications are enabled and permitted regardless of whether the background watch FGS was started.
