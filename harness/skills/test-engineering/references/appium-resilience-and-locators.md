# Appium / BrowserStack Resilience, Write Shields & Locator Patterns

Field-proven dual-platform (Android Compose/XML + iOS XCUITest/SwiftUI) mobile UI automation patterns (#872).

## Locator Strategy & Ratchets

1. **Centralized Dual-Platform Locator Factories (`Locators.java`)**
   - Replace scattered raw `By.xpath` strings with tested shared factories (`firstA11y`, `firstByName`, `a11yOrTexts`, `byText`, `firstTextOrLabel`, `anyAttrContains`, `firstText`, `a11yOrViewCard`, `iosButton`, `firstA11yOrTextsEnabled`, `STEP_PROGRESS_TEXT`).
   - Preserve exact platform attribute semantics (Compose `content-desc` / `resource-id` vs XCUITest `name` / `label` / `value`) and watch `contains()` / `[1]` indexing edge cases.
   - Track raw `By.xpath` counts with a monotonically ratcheted ceiling enforced in repo tests.

## Error Resilience & Fail-Closed Live Write Shields

2. **Full-Journey HTTP `404` / `500` Mock Resilience Parity**
   - Maintain explicit endpoint parity between happy-path replace mocks and HTTP `500` / `404` negative resilience suites (`ServiceResilienceMockedTest`), including guest/unauthenticated browsing flows.
   - Pair mocked negative coverage with `WriteInterceptGuard.requireLive(scenarioId)` fail-closed checks on state-mutating `POST` actions.

3. **Method-Aware Fail-Closed Proxy Write Shield (`NEVER_FORWARD_WRITE_PREFIXES`)**
   - When REST collection endpoints share a URL for safe reads (`GET /complaints/`, `GET /friendly-settlements/`) and state mutations (`POST /complaints/...`), guard both exact write paths (`NEVER_FORWARD_WRITES`) and prefix rules by checking `flow.request.method != "GET"` (allow `GET`, kill `POST`/`PUT`/`PATCH`/`DELETE`), verified with explicit proxy unit tests.

4. **Standalone `STOP-BEFORE` Coverage & Exception Hygiene**
   - Expand thin coverage with standalone read-only / `STOP-BEFORE` `@Test` methods calling existing Page Object helpers rather than fragile `dependsOnMethods` shared-screen chains.
   - Narrow overly broad `catch (Exception)` handlers in Page Objects to `RuntimeException` (never swallowing assertions or interruption signals).

5. **CLI & Log Secret Hygiene (`SEC-001`)**
   - Never embed unescaped markdown backticks inside double-quoted shell strings (`gh issue create --body "..."`); use `--body-file` written via heredocs or file tools.
   - Treat gitignored test session JSONs and mobile debug logcats as secret-bearing even when APK/IPA binaries are tracked.
