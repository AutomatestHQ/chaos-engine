---
name: mobile-resilience-and-anr-proofing
description: Use when eliminating mobile background-to-foreground ANRs, hardening Keystore/TLS lifecycle, self-healing HWUI shader caches, or building live WCAG Light/Dark themes.
license: MIT
---

# Mobile Resilience, ANR-Proofing & Live Theming

## 1. Main-Thread Freeze (ANR) Elimination on Resume
Background-to-foreground freezes usually stem from hidden synchronous I/O or IPC on `onStart()`/`onResume()`:
- **Off-Main-Thread Keystore/StrongBox Caching:** Hardware Keymaster/StrongBox binder IPC can stall `>500ms` (or fail transiently on wake). Prewarm and cache decrypted session/config values in memory on a background executor; catch transient `RuntimeException` without forcing sign-out.
- **Off-Main-Thread TLS Socket Teardown:** Never call `SSLSocket.close()`, `setSoTimeout()`, or reconnect handshakes on the UI thread; offload to a dedicated single-thread network executor with generation guards so stale sockets cannot clobber active sessions.
- **Lock Narrowing:** Never hold UI-shared collection locks while parsing/replaying large ANSI/stream buffers; copy a lightweight snapshot under the lock and parse outside.
- **Async Persistence:** Move all `SharedPreferences` / disk cache flushes (including `onStop()` writes) off the main thread; deduplicate redundant `onStart()`/`onResume()` watch subscriptions and window-inset redraws.

## 2. Layout, RenderThread & OS Lifecycle Crash Guards
- **Bounded `isInLayout()` Retries:** Before calling `ListView.setSelectionFromTop()` / scroll clamps on resume, check `isInLayout()`, guard null children, and defer with a bounded retry counter + `RuntimeException` guard. Prefer immutable `SpannedString` (`BufferType.NORMAL`) over mutable `SPANNABLE` on frequently updated status headers.
- **HWUI / Skia Shader Cache Self-Healing:** When "Clear cache" fixes intermittent resume crashes on modern Android (API 34-35), the culprit is often corrupt GPU shader/ART JIT state in `getCodeCacheDir()`. Purge both `getCacheDir()` and `getCodeCacheDir()` inside a crash-counting `UncaughtExceptionHandler`.
- **In-App `ApplicationExitInfo` Diagnostics:** Persist uncaught Java traces and surface `ActivityManager.getHistoricalProcessExitReasons()` in Settings so native/RenderThread/FGS kills are diagnosable without ADB.
- **Android 14/15 Foreground Service (FGS) Guards:** Wrap `startForegroundService()` / notification posts in `RuntimeException` guards (`ForegroundServiceStartNotAllowedException`), honor a persisted master Notifications On/Off toggle that stops the service and cancels active notifications immediately, and prevent OEM proportional bold font fallbacks in monospace views.

## 3. Live In-Place Light/Dark Theming
- Centralize tokens in a `ThemePalette` (System Default / Dark / Light) and apply changes **in-place** without `Activity.recreate()` so active sockets/PTY sessions never drop.
- Remap bright ANSI palette entries for WCAG AA contrast on light surfaces and synchronize status/navigation bar icon polarity (`WindowInsetsControllerCompat`).
