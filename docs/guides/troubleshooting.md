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

Windows 11 Smart App Control (SAC) and App Control / WDAC policies can block unsigned Python child processes even when the interpreter launches. The installer reports `CE-OS-APP-CONTROL-BLOCKED` with full probe evidence in `.chaos-engine-state/install-trace.json`, `doctor-failure.json`, and `failure-report.txt`. Do **not** loop on `repair --component`: install signed python.org CPython 3.14, set `$env:UV_PYTHON_PREFERENCE = "only-system"`, and verify `py -3.14 -m pip --version` before rerunning `install.ps1`. Note that GitHub `windows-latest` runners do not enforce SAC, so release sign-off requires a manual check on a real Windows 11 host.
