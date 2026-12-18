# Web E2E automation

Abstract rules first. Locator order: accessible role and name, then label, then test id, then one CSS attribute. Auto-wait on that condition. Do not sleep. Check the accessibility tree for WCAG 2.2 keyboard, name, and contrast signals before any screenshot. Seed data through [e2e-scenario-orchestration](e2e-scenario-orchestration.md), then act in the browser. Playwright and Selenium BiDi stay in one L2 card below.

Load exactly one L2 reference per turn. Keep other references unloaded.

| Turn is about | Load |
| --- | --- |
| Shadow DOM, frames, virtual lists, canvas, locator hierarchy, ARIA snapshots | [locators-dom.md](locators-dom.md) |
| Route mocking, fault injection, HAR, GraphQL, BiDi intercept completion, console/network failure bundles | [network-console.md](network-console.md) |
| Playwright Test fixtures, `storageState`, traces, clock, `playwright-cli` vs MCP, Test Agents healer gate | [playwright.md](playwright.md) |
| Selenium 4.54 WebDriver BiDi modules, CDP retirement boundary, browser matrix | [selenium-bidi.md](selenium-bidi.md) |
| Selenium 4 + Manager + Grid 4 topologies, `LocalFileDetector`, `/graphql` | [selenium-grid.md](selenium-grid.md) |
| Guided product walkthrough video, VTT/SRT captions, & illustrated Markdown docs | [guided-video-docs.md](guided-video-docs.md) |

## Deferred

Visual viewport x theme matrix, geometry checks, and red-then-green UI proof stay in [ui-delivery.md](../../../references/ui-delivery.md). Do not copy that contract here.
Portal zero-CLS dual-theme SVGs, 4-workflow `vars.*` parity, and container Playwright escapes: [playwright.md](playwright.md#portal--container-e2e-parity-946).

A project with an installed automation pack uses that pack's router. Do not embed pack product tokens in this skill.
