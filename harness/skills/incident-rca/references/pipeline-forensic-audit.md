# End-to-End Multi-Layer Forensic Pipeline Auditing

Load when a failure is intermittent, env-specific, or recurring. Trace all five layers before patching.

## 1. Trace All Five Layers Before Patching

| Layer | What Can Break Silently | Audit Question |
| --- | --- | --- |
| 1. Config & registration | Unmatched globs, stale matchers, wrong precedence | Does the host invoke the entrypoint for every variant? |
| 2. Entry & fast-path | Early-exit caches, missing env/cwd fallback, worktrees | Does fast-path skip setup or read stale state? |
| 3. Normalization | Tool-name folding, `\` vs `/`, `--k=v` vs `--k v` | Are equivalent inputs canonicalized once? |
| 4. Guard / logic | Check-order inversion, catch-22 self-blocks, wrong TTL | Does rule A block the recovery command for rule B? |
| 5. CLI / UI presentation | Tight banners, JSON-vs-text, log clipping | Can the caller read the full actionable command? |

## 2. Catch-22, Parity & TUI Lifecycle Checks

- **Self-blocking gates:** verify recovery/receipt/ack commands pass across POSIX (`&&`, `;`), PowerShell, `cmd.exe`, and `py -3` while denying chained commands.
- **State-root & L2 parity:** verify linked worktree roots (`git-common-dir`), 100% L2 `references/*.md` coverage in `harness-index.json`, and 1:1 `launch.js` == `launch.py` parity.
- **4-Edge Frozen-Pane Docking:** reserve floating windows for `plan.pane_mode="window"`; dock live plans inside the terminal (`bottom` default, or `top`/`right`/`left`) via native splits or stdlib Split-PTY VT compositor (`TIOCSWINSZ` + `SIGWINCH`), SGR mouse drag/wheel (`\033[?1000h\033[?1006h` restored on exit), and scrollable viewports.
- **TUI & Stream Isolation:** verify `\033[?1049h`/`l`, cursor restore, `term_lines - 1` clamping, `SIGWINCH` redraw, `SIGHUP`/`SIGBREAK` cleanup, and `ce-plan` reopen; child processes must never write raw stdout/stderr beneath live frames (`note()`/`detail` only).
- **Executable-vs-State Asymmetry:** resolve executables via `project -> git_main_root -> active_user_payload`, anchoring mutable stores/receipts strictly to `project`.
- **Presentation limits:** keep required error flags within the first 200-240 chars.

## 3. Escalation Rule

After two failed localized patches, halt edits, map every caller/callee edge, write one end-to-end regression test, and fix the architectural seam.
