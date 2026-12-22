---
description: Use when CLI and MCP both fit the same job; prefer the CLI, and gh when it is configured.
---

# Prefer CLI over MCP

`<python>` is `py -3` on Windows and `python3` on Linux/macOS.

One owner per job. A configured CLI beats its MCP twin: schemas tax every
turn; CLIs compose with `jq` / `rg`.

## GitHub

Use `gh` when it exists and authenticates (`gh auth status`). GitHub MCP is
never in the default catalog and must not be added to project `.mcp.json`.
Do not call GitHub MCP while `gh` is healthy.

Doctor/repair probes `gh auth status`:

- Healthy → strip GitHub MCP ids from user-host MCP files
  (`mcp_policy.user_mcp_paths`).
- Missing or unauthenticated → leave existing GitHub MCP.
- Project overlay never publishes GitHub MCP.

## Graphify

Use the Graphify CLI only. A Graphify MCP server is a uniqueness conflict.

## Docs lookup

Prefer the configured Context7 CLI (`npx ctx7@latest`); no user-home
`find-docs` skill. No docs MCP lease, or it returns 429/5xx/refused: send
`Accept: text/markdown`, follow a `Link rel="llms-txt"` / `X-Llms-Txt` header,
then `/llms.txt` -> one `.md` page (never `llms-full.txt` whole). Never commit
a vendor docs MCP to `.mcp.json`.

## Stateless API CLIs

Project with `--jq` / `--format json`; `--dry-run` before paid or mutating
calls; `--stdin` vs `--body` explicit; `whoami` when `*_API_KEY` may shadow
the keychain. Never print `--schema`, `--usage`, or base64 media: write files,
emit paths.

## User-home skills

No colliding user-home skills (`~/.claude/skills`, `~/.agents/skills`,
`~/.codex/skills`, `~/.grok/skills`); only the `.chaos-engine/` overlay is
honored.

## Grok bundled skills and session GitHub MCP

Grok bundles (pdf, pptx, imagine, game-*) and session GitHub MCP cannot be
deleted from the Grok install and are not vendored. Doctor disables user
GitHub MCP when `gh` is healthy and reports `GAP-GROK-BUNDLED`.

## Chrome DevTools MCP

Optional host MCP only (`chrome-devtools-mcp`). Off by default; opt in with
`install --with-mcp` (or the with-mcp marker / `CHAOS_ENGINE_WITH_MCP=1`).
When published, launch args must include a pinned package version and
`--no-usage-statistics` (and prefer `--no-performance-crux`). Use it for live
CMS or harness debug in real Chrome. It does **not** replace regression,
Playwright/WebDriver, or `box-desktop` suites. Never in the default catalog.

## Pack tool servers

Tracked `.mcp.json` never embeds workstation-absolute paths. A pack server
publishes `.chaos-engine/tool.py <server>` (resolves the shared cache at
runtime); Docker mode may publish a portable image ref. Pack specifics: [java pack](../packs/java/pack.md).

## Plugins

Enable only `chaos-engine`, `caveman`, and `ponytail`. Doctor heals or fails
extra enabled plugins / marketplace auto-install of non-CE plugins. Do not
rewrite `marketplace.json` without an overlay content change.

See [eliminate-waste](eliminate-waste.md) and [no-proxy](no-proxy.md).
