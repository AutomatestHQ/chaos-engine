# Troubleshooting

Quick fixes for installer, Windows app-control, terminal plan pane, and offline retrieval issues.

## Reopen a closed or missing plan window (`ce-plan`)

If you close the live Plan TUI window with `[X]` or detach over SSH, force-reopen it anytime without disturbing running tasks:

```bash
ce-plan                                   # Sticky bottom dock (native split or Split-PTY Frozen-Pane Dock)
ce-plan --position right --size 42        # Pin to bottom (default), top, right, or left
ce-plan move top && ce-plan resize +4     # Live-switch edge (Alt+M) or resize (drag divider / Alt+Up/Down)
eval "$(ce-plan --shell-init)"            # Auto-wrap agy/claude/codex/grok/gemini/opencode; --window for popup
```

Live pane heartbeats expire automatically within 12 seconds (and validate live PIDs cross-OS via Win32/POSIX probes), so closed windows never leave stuck sentinel locks. Use `--no-alt-screen` if you explicitly want scrollback captured into your terminal buffer.

## Self-healing host receipt or anchor drift

If an interrupted upgrade leaves missing `.chaos-engine-state/hosts.active-*` anchors or CRLF adapter hash mismatches (`CE-INSTALL-FAILED`), re-run repair or upgrade:

```bash
python3 .chaos-engine/tool.py upgrade --yes
```

Drifting host receipts are quarantined cleanly while preserving existing user MCP server entries.

## Linux `noexec /tmp` or corporate proxy TLS errors

- **`Permission denied` running extracted helpers from `/tmp`:** `install.sh` automatically relocates temporary binaries to `${XDG_CACHE_HOME:-$HOME/.cache}/chaos-engine/tmp`. Verify `TMPDIR` points to an executable filesystem.
- **Custom root CAs:** Export `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, and `HTTPS_PROXY` before running `install.sh` / `install.ps1`; the installer forwards them to child Python and `uv` processes.

## Windows Smart App Control and WDAC (`CE-OS-APP-CONTROL-BLOCKED`)

Windows 11 Smart App Control (SAC) and App Control / WDAC policies can block both unsigned Python child processes and unsigned native extension DLLs (`.pyd` wheels such as `grpc._cython.cygrpc` / `chromadb` inside `uv` tool venvs) even when a signed python.org CPython interpreter is active. The installer runs a SAC preflight check, falls back to the pure-Python stdlib `sqlite_exact` MemPalace store when native extension DLLs are blocked during `mempalace init` so core installation succeeds without rolling back, and records `CE-OS-APP-CONTROL-BLOCKED` evidence in `.chaos-engine-state/install-trace.json`, `doctor-failure.json`, and `failure-report.txt`. Do **not** loop on `repair --component`: install signed python.org CPython 3.14, set `$env:UV_PYTHON_PREFERENCE = "only-system"`, or pass `--without-mempalace` / `-WithoutMempalace`, and verify `py -3.14 -m pip --version` before rerunning `install.ps1`.

### Release Checklist — Windows 11 Smart App Control (SAC-ON) Verification

GitHub `windows-latest` runners do not enforce Windows 11 Smart App Control (`VerifiedAndReputablePolicyState == 1`), so release sign-off requires a manual check on a real Windows 11 host. Before closing any Windows Smart App Control installer issue (including `#1552`) or cutting a release:
1. Run the documented one-line PowerShell install command from `main` on a real Windows 11 host with Smart App Control **On** (Evaluation/Enforced).
2. Confirm signed CPython 3.14 is selected, native extension DLL blocks (e.g., `cygrpc`) degrade cleanly to stdlib `sqlite_exact` without aborting core installation, and `doctor` exits cleanly.
3. Record the verified commit SHA in the tracking issue before closing.
