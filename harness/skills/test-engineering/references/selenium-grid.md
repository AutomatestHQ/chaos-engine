# Selenium WebDriver 4 & Selenium Grid 4 Topologies

Load when scaling Selenium 4.x runs across Selenium Manager, local/CI Docker Grid, Hub-Node, or Distributed topologies.

## 1. Selenium Manager & Drivers

- Selenium 4.x bundles **Selenium Manager**, eliminating manual `chromedriver` / `geckodriver` binary management on Linux, macOS, and Windows.
- Offline or air-gapped CI: pre-seed cache and set `SE_OFFLINE=true` and `SE_CACHE_PATH`.
- Never mix old `WebDriverManager` binaries with Selenium Manager on the same classpath unless air-gapped policy dictates.

## 2. Selenium Grid 4 Topologies

| Topology | Command / Setup | Use Case |
| --- | --- | --- |
| Standalone | `java -jar selenium-server-4.x.jar standalone` | Single workstation or simple single-container CI |
| Hub & Node | `selenium-server hub` + `selenium-server node --hub http://<host>:4444` | Fixed multi-browser worker pool |
| Distributed | Event Bus + Session Map + New Session Queue + Distributor + Router + Nodes | High-throughput enterprise grid |
| Dynamic Docker Grid | `docker-grid.toml` mounting Docker socket (`selenium/node-docker`) | Ephemeral clean container per session (trusted hosts only!) |

## 3. Remote Execution, Ports & File Uploads

- **Cap management:** set `SE_NODE_MAX_SESSIONS` + `SE_NODE_OVERRIDE_MAX_SESSIONS=true` cleanly on nodes matching CPU/RAM (`<= 1 browser session per vCPU`).
- **Uploads (`LocalFileDetector`):** always set `((RemoteWebDriver) driver).setFileDetector(new LocalFileDetector())` before `sendKeys(localPath)` on remote Grid nodes so local files stream to the container!
- **Telemetry:** poll `GET /status` (`value.ready == true` and target browser `stereotype.browserName` slot present) or query active sessions/queues via `GET /graphql`.
- **Docker Bridge vs. Native `localhost` Topology:** containers inside a Docker Compose Grid network resolve `localhost` to the browser container itself. Bind self-hosted testbeds to `0.0.0.0:<port>` with a `/health` readiness endpoint, pass `-DbaseUrl=http://<service-alias>:<port>` to remote Linux Grid runs, and pass `-DbaseUrl=http://localhost:<port>` to native Windows Edge and macOS Safari runs.

## 4. macOS `safaridriver` (WebKit) CI Determinism

Unlike Chrome, Firefox, and Edge (which isolate ephemeral profiles per session and auto-scroll on click), native `safaridriver` on hosted macOS runners requires four guards:

1. **Shared-Profile `localStorage` Reset:** `safaridriver` shares `window.localStorage` across sessions on `localhost` even when logged out; clear session and cart storage keys unconditionally on entry-page navigation rather than gating cleanup on authenticated DOM visibility.
2. **Keychain AutoFill Input Verification:** macOS AutoFill on `<input type="email|password">` and prefilled inputs can drop or corrupt `clear() + sendKeys(text)`; verify `text.equals(element.getDomProperty("value"))` after typing and synchronize via JS `value` assignment plus bubbling `input`/`change` events only on mismatch.
3. **OS AutoFill Popover & Form Submission:** native macOS Password AutoFill popovers can intercept the first pointer click on submit buttons beneath password fields, and WebKit ignores `Keys.ENTER` (`\uE007` numpad enter) for form submission; check post-click state and fall back to `HTMLFormElement.requestSubmit()` (or a cancelable bubbling `submit` event).
4. **Single-Session Lock & Clamped Viewport (`~720px`):** guard local `SafariDriver` creation with a fair `Semaphore(1, true)` plus `-DthreadCount=1`, never pass headless flags to `SafariOptions`, scroll targets to `{block: 'center'}` before clicking, and verify state transitions via zero-wait `findElements` checks (`isDisplayedNow`) with a JS `.click()` fallback when the virtual display clamps window height.

## Linked Skills

- [selenium-bidi.md](selenium-bidi.md) | [env-matrix.md](../../test-env-setup/references/env-matrix.md) | [browserstack.md](../../test-env-setup/references/browserstack.md) | [lambdatest.md](../../test-env-setup/references/lambdatest.md)
