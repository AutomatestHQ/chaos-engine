---
name: shaft-on-demand
description: Use when a web, desktop-web, API, or mobile automation ask needs a missing SHAFT CLI, MCP, or skills; install what is missing, then load one specialist.
---

# SHAFT on-demand route

Use this route when an automation ask names a web page, a desktop browser page, an API, or a mobile app, and the SHAFT CLI, MCP, or skills are missing. Install what is missing, then load exactly one specialist. A native desktop app (a window, Notepad) and a non-automation ask do not select this route and install nothing.

## Installer contract

Verified at SHAFT commit `41ce1ff76d5cbdf951d217c1076f2b56e9762a98`.

- Linux and macOS: `scripts/mcp/install-shaft-agentic-tools.sh`.
- Windows: `scripts/mcp/install-shaft-agentic-tools.ps1`.
- Flags that exist there: `--install-shaft-cli`, `--install-shaft-skills`, `--version` (default `LATEST`), and `--client`.
- MCP is the default install and needs no extra flag; `--client` selects the target. `grok` is an installer target. Do not invent a different flag.
- This is instruction text, not a live installer. Do not run the SHAFT installer.

## Catalog boundary

The default catalog, the owned server list, and the published `.mcp.json` do not gain `shaft-mcp` or `shaft_mcp`. A consumer-installed `shaft-mcp` entry stays: do not add a doctor row that deletes it.

## Route by domain

- Web and desktop-web: select the launcher with `--install-shaft-cli` and `--install-shaft-skills`, then load `shaft-developer` and `shaft-web-actions`.
- API: select the same launcher with `--install-shaft-cli` and `--install-shaft-skills`, then load `shaft-api-testing`.
- Mobile: select the same launcher with `--install-shaft-cli` and `--install-shaft-skills`, then load `shaft-mobile-actions`. Load `shaft-mobile-env` only after the mobile specialist reports a missing JDK, Appium, SDK, or emulator.
- A mobile web page opened in a desktop browser is web, not mobile.
- A docs ask and a native desktop ask (desktop app, window, Notepad) do not select the launcher and do not load `shaft-web-actions`.
- Load one specialist at a time. Do not start BrowserStack.

## Healthy pair and version pin

If `shaft` is already on PATH, omit `--install-shaft-cli`. If `shaft-developer` is already loadable, omit `--install-shaft-skills`. Do not reinstall a healthy pair. An add-on receipt tag is the `--version` value; otherwise it is `LATEST`.

## Non-interactive and failed runs

CI, no TTY, and offline print the launcher command and do not install. A failed install prints the command and must not mark `shaft-mcp` as a ChaosEngine-owned server.

## Report

Prefer CLI over MCP when both exist. Emit one short status line. Do not write cookies, storage-state files, or keyring material.

## Automatic provisioning in SHAFT projects

When ChaosEngine detects a SHAFT project via `harness/packs/shaft/detect.py` (`pom.xml`, `build.gradle`, `build.gradle.kts`, `gradle/libs.versions.toml`) during either installer execution (project, user, or both scopes) or the first user-scoped `chaos-engine` command / `SessionStart` in that project (excluding CI without `CHAOS_ENGINE_SHAFT_AUTO_TOOLS=1`, `--skip-tools`, `--skip-pack-post-install`, `--without-shaft-engine-users`, `CHAOS_ENGINE_NO_AUTO_ADDONS=1`, `CHAOS_ENGINE_SHAFT_AUTO_TOOLS=0`, protected `#6239` checkouts during hooks/CLI, and offline runs), `harness/packs/shaft/provision.py` delta-syncs SHAFT skills (into `.chaos-engine/addons/` or the shared user cache `~/.local/share/chaos-engine/cache/shaft/`) using ETag/`If-None-Match` and blob digests, invokes commit-verified `scripts/mcp/install_shaft_agentic_tools.py` (`--skip-shaft-skills` + pinned tag) for `shaft-cli`, `shaft-mcp`, and runtime Maven dependencies, and records an atomic per-project sentinel (`shaft-provision.json`) so subsequent runs skip in O(1). Non-SHAFT repositories remain zero-touch.
