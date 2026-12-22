# Playwright

`@playwright/test` is the runner. One concern per fixture. The test file holds the scenario and the assertions.

## Runner

- Fixtures build the isolated `BrowserContext`. Tests do not share a context.
- Auth belongs to a setup project that writes `storageState`. Dependent projects consume that file. A test does not log in through the UI unless the scenario is the login.
- Assertions are web-first and auto-retrying (`expect(locator)...`). A bare `assert` on a one-shot `textContent()` is a race.
- `APIRequestContext` drives HTTP setup and teardown. Do not click through the UI to seed data.
- `trace: "on-first-retry"` in the config. A green run does not need a trace archive.
- Shard with the runner's `--shard` and merge CI shards (`blob` reporter + `npx playwright merge-reports`). Projects are browsers, brands, or the setup project, not copies of the same test.
- `toHaveScreenshot`: pin OS and browser, disable animations, and mask dynamic nodes (clocks, ads, user names). A screenshot is support. Geometry and the viewport x theme matrix stay in `references/ui-delivery.md`.
- `page.clock` installs a fake clock. Do not `waitForTimeout` for a minute the product would tick. A sleep needs a reason a clock, a locator, or a response cannot express.

## Portal & Container E2E Parity (#946)

- **Zero-CLS Dual-Theme SVGs:** Prefer paired static light/dark `<img>` tags with explicit `width`, `height`, and `aspect-ratio` toggled purely via CSS `[data-theme='dark']` selectors (`CLS = 0.000`) over client-hydrated `@theme/ThemedImage` (`CLS = 0.060`).
- **All-Workflow `vars.*` Parity:** Assert identical public feature/auth `vars.*` injection across `deploy.yml`, `pr-build.yml`, `a11y-nightly.yml`, and `update-sitemap.yml` (plus edge Worker build env, never hardcoded in `wrangler.toml`) so nightly `axe-core` WCAG 2.2 AA scans test the live production component tree.
- **Managed Playwright in Container Sandboxes:** Export `NODE_OPTIONS="--dns-result-order=ipv4first"` and `PLAYWRIGHT_BROWSERS_PATH=<tmp>/pw-browsers` so Playwright runs its managed browser instead of policy-locked system `/usr/bin/chromium` (`ERR_BLOCKED_BY_ADMINISTRATOR` on `127.0.0.1`), scrub `BASH_ENV`/`PWD`, and reap preview servers (`docusaurus serve`) + `<tmp>` worktrees in `finally:`.

## Agents and CLI

ChaosEngine prefers CLI over MCP. Use `playwright-cli` and the upstream Playwright skill (`playwright-cli install --skills` or `--skills=agents` for cross-host agent discovery): snapshots are files, `snapshot "#main"` accepts `--depth`, and `find` searches the file. Zero MCP schema on every turn.

`@playwright/mcp` is only for a host with no shell.

Playwright Test Agents:

| Agent | Role |
| --- | --- |
| `planner` | Proposes scenarios. A human or the test author accepts the list. |
| `generator` | Drafts a test from an accepted scenario. |
| `healer` | Repairs a locator or a wait inside the existing contract. |

A healer that skips, deletes, or weakens a test has changed the contract. That change does not auto-merge. Treat it as a test edit and review it.
