# Local Zero-Dependency CI/CD Scheduler Hub & Blue Ocean Pattern

Reference architecture for self-hosted / airgapped / mobile-device environments where cloud runners (Azure DevOps / GitHub Actions) cannot access local emulators or restricted client networks (#870).

## Core Architecture

1. **Zero-Dependency Local JDK HTTP + Scheduler JAR (`--release 17 -Xlint:all -Werror`)**
   - Build on standard `com.sun.net.httpserver.HttpServer` with zero external runtime frameworks.
   - Split concerns cleanly: `ScheduleExecutionEngine` owns test execution, preflight checks, Allure report branding, and digest generation; `ScheduleManager` owns thread-safe schedule state, cron evaluation, and FIFO queue coordination.
   - Mirror Blue Ocean-style stage telemetry, live SSE/polling logs, and per-pipeline `autoPruneKeep` (`0..100`) retention policies.

2. **Single-Process Mutual Exclusion & Crash-Safe FIFO Queue**
   - Enforce atomic mutual exclusion (`tryReserveTestRun`) for heavy Maven/Appium/Selenium runs so overlapping manual or cron triggers never thrash shared simulators or ports.
   - Enqueue overlapping triggers in a bounded, deduplicated FIFO `pendingQueue` persisted across dashboard restarts, with `dequeuePending` API and UI pill controls.
   - Persist a top-level `schedulerPaused` maintenance flag plus offline `POST /api/schedules/preflight` readiness verification before dispatching long suites.

3. **Multi-Process Store Sync & Corruption Quarantine**
   - Standalone CLI `--run-schedule <id>` invocations (launched by OS `crontab`, `systemd --user`, `launchd`, or Windows `schtasks`) mutate `schedules.json` outside any running UI daemon.
   - Track file `mtime` (`lastLoadedMtimeMs`) under lock and reload external changes before saving so CLI runs are neither overwritten nor hidden.
   - Quarantine unreadable or corrupt JSON stores to timestamped backup files with an explicit UI warning instead of crashing or silently resetting state.

4. **Zero-Secret Run Digests & Batch Allure Aggregation**
   - Emit per-pipeline Markdown digests (`target/scheduled-reports/<id>-latest.md`) containing only status, duration, pass/fail/broken/skipped counts, stage timings, and archive IDs—never credentials, env vars, or session tokens.
   - Support merged single-file Allure reports across archived `allure-results` folders cleanly.

5. **Loopback Security & Cross-Platform Build Hygiene**
   - Bind strictly to `127.0.0.1`, enforce `Host` header allowlisting against DNS rebinding, and require a constant-time per-session CSRF token on all state-changing `POST` endpoints.
   - Include an in-process `--self-test` HTTP/API verification suite in repo self-checks and enforce zero empty `catch` blocks via unit/guard tests.
   - On Windows PowerShell 5.1, when writing `@argfile` source lists (`javac @sources.txt`), never use `Set-Content -Encoding UTF8` (which writes a BOM that breaks `javac` on the first path); write with `[System.IO.File]::WriteAllLines($path, $lines, [System.Text.UTF8Encoding]::new($false))` and pair `build.ps1` with a parity `test.ps1` verifier.
