---
name: mobile-terminal-ux-patterns
description: >-
  Use when designing mobile terminal UX: soft-wrap unbroken copy, persistent
  custom session naming, SIGWINCH-free overlay HUDs, chained modifiers, or
  one-line agentic setup prompts.
license: MIT
---

# Mobile Terminal UX & Agentic Onboarding Patterns

## 1. Soft-Wrap-Aware Unbroken Multi-Line Copy
Copying wrapped code, commands, or URLs from narrow mobile viewports breaks lines if physical screen rows are joined with `\n`:
- Track logical-line wrap flags (`DECAWM` soft-wrap vs explicit `\n`) or offer a line-range selector with live preview.
- Default to **Strip line breaks (join unbroken)** so multi-row commands, hashes, and URLs paste cleanly as one unbroken string, with a secondary **With Line Breaks** action for literal multi-line blocks.

## 2. Persistent Custom Session Naming
Raw `tmux` window IDs and generic agent process names are indistinguishable when running multiple concurrent agents:
- Allow inline rename from both the active top bar and session drawer (with one-tap reset to default).
- Persist custom names locally keyed by stable session ID and render them consistently across the top bar, session drawer (showing the underlying tmux/agent title as subtitle), watch settings, and OS notifications.

## 3. Resize-Free Overlay HUDs & Deterministic Viewport
- **Zero `SIGWINCH` Storms:** Render keyboard accessory docks, modifier bars, and floating controls as overlays or cached-geometry panels instead of resizing the PTY on every transient focus/IME toggle; arbitrate passive mobile attachment so a narrow phone never crushes a wide desktop `tmux` layout.
- **Chained Modifier State Machine:** Support sticky/chained `Ctrl`/`Alt`/`Shift` toggles on the IME dock (single-shot arm, double-tap lock, auto-release after key send) plus a 4-layer large-paste pipeline (`>=64KB` chunked bracketed paste).
- **Two-Phase Reflow & Scroll Determinism:** Virtualize large scrollback buffers (`20k+` lines) with `<1ms` visible-window reflow first and background history reflow second; preserve pinned-to-bottom state across updates.

## 4. One-Line Minified Agentic Onboarding Prompts
When users must configure host prerequisites, OAuth clients, and hardware-locked builds, provide a **single-line minified copyable markdown prompt** in `README.md` that instructs the user's local coding agent to:
1. Auto-discover local host parameters (OS, runtime, network) via read-only commands.
2. Guide the user step-by-step through external console setup (e.g., OAuth client ID) while asking only for genuinely missing inputs.
3. Run the local sealing/signing script, verify checksums, and validate service health without leaking secrets into git.
