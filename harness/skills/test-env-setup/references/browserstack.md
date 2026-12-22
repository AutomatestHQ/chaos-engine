# BrowserStack Automate & App Automate Cloud Grid

Load when running Selenium, Playwright, Appium, or Espresso/XCUITest suites on BrowserStack cloud devices or behind a private network tunnel.

## 1. SDK Config & Capabilities (`browserstack.yml` / `bstack:options`)

Prefer the official **`browserstack.yml` SDK** for TestNG/JUnit/Playwright suites (zero invasive driver factory rewrites) or explicit W3C `bstack:options` capabilities:

```yaml
userName: ${BROWSERSTACK_USERNAME}
accessKey: ${BROWSERSTACK_ACCESS_KEY}
platforms:
  - os: Windows
    osVersion: 11
    browserName: Chrome
    browserVersion: latest
parallelsPerPlatform: 2
buildName: ${BUILD_NAME:-local-ci}
browserstackLocal: false
```

Always read `BROWSERSTACK_USERNAME` and `BROWSERSTACK_ACCESS_KEY` from CI secrets/environment—never commit credentials.

## 2. Two-Tier Pre-Session Preflight & Capability Hygiene (`< 3s` Fast-Skip)

Never boot a 60–300s cloud device session before running cheap in-process preflight checks:

- **Tier-1 Pre-Driver Skip Hooks (`preClassSkipReason` / `preSkipReason`):** Evaluate platform-unsupported capabilities (e.g. iOS cloud airplane-mode toggles `BS-AIRPLANE`), missing test-profile audiences, and live remote-config feature flags (`TEMPORARILY UNAVAILABLE` / `tag_temporary_unavailable` -> map to `Blocked`, never false fail or silent pass) inside listener hooks **before** `@BeforeMethod` / `@BeforeClass` instantiates `RemoteWebDriver` so gated tests skip in `< 3s`.
- **Tier-2 Cross-Platform Capability Isolation:**
  - Set `browserStack.local=false` (`bstack:options.local=false`) for public/UAT live suites without an active tunnel binary to prevent `300s` `[BROWSERSTACK_LOCAL_CONNECTION_FAILED]` timeouts.
  - Strip Android-only keys (`appium:appPackage`, `appium:appActivity`) when targeting iOS (`XCUITest`), verify target OS matches the uploaded `bs://` binary (`IPA` vs `APK`), and never mix local `http://127.0.0.1:4723` endpoints with cloud `bs://` app capabilities.
- **Auth Token Refresh (`> 30 min` Suites):** Refresh short-lived backend/OAuth bearer seeds periodically (every `< 30 min`) so long mobile suites do not fail mid-run on 45-minute token expiry.

## 3. BrowserStack Local Tunnel (`BrowserStackLocal`)

When testing staging/localhost apps behind CI firewalls:
- Enable `local: true` in `bstack:options` **and** pass a unique per-job **`localIdentifier`** (`--local-identifier "$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"`) so concurrent PR jobs never collide on one tunnel.
- Prefer SDK-managed local tunneling when supported, or start/stop the standalone `BrowserStackLocal` binary in a guaranteed CI `if: always()` cleanup block.

## 4. App Automate (`bs://` App Upload) & Status Marking

- Upload IPA/APK artifacts via REST (`POST /app-automate/upload`) to obtain a `bs://<app-hash>` URL; pass as `appium:app`.
- Always mark session status (`passed` / `failed` + reason) via JS executor or SDK listener at teardown so BrowserStack dashboards reflect exact assertions rather than timeouts.

## Linked Skills

- [lambdatest.md](lambdatest.md) | [env-matrix.md](env-matrix.md) | [mobile-devices-emulators.md](../../test-engineering/references/mobile-devices-emulators.md) | [testng.md](../../test-engineering/references/testng.md) | [selenium-grid.md](../../test-engineering/references/selenium-grid.md) | [github-actions-workflows.md](../../ci-cd/references/github-actions-workflows.md)
