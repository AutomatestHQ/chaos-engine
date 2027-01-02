# ADR-MOB-INS: Narrow-PTY, Stage-Meta v1 & Reporter Channels
Status: Accepted (`Wave MOB-INS`, `[MOB-INS-ARCH-CE-E2]`, parent `#1586`, deps `#1587` `S1`, `#1588` `S2`).

- **ADR-MOB-ARCH-001 (15-Cell Narrow-PTY & `tmux` Matrix):** `NarrowPtyGeometryGate` checks `brand_lines` and `InstallReporter` across `{44,54,69,80,120}` cols x `{live_cursor_tty,tmux_log_tty,pipe_non_tty}`. `brand_lines` fits within column width; commit SHA survives every cell (12-hex live TTY, 40-hex log/pipe). `--strict-wave-mob-ins` checks `<= width-1` in `tmux_log_tty` and `\r\x1b[2K` erase in `live_cursor_tty`.
- **ADR-MOB-ARCH-002 (`.ce-stage-meta.json` v1 & Trampolines):** `StageMetaV1Validator` reads metadata via `O_NOFOLLOW` regular-file (`<= 8192` B), validating `repository`, `ref`, 40-hex `commit`, 64-hex `tarball_sha256`. Checks `sh -n`, curl stall-timeout flags, and `--emit-manifest` SHA-256 digests for `AutomatestHQ/docs` sync.
- **ADR-MOB-ARCH-003 (Channel Separation):** `ReporterChannelContract` separates transient substeps (`probing hooks:...`, `fetching...`) from terminal `DONE` scrollback.
