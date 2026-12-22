# TestNG Automation Architecture (7.10+ / Parallel / Listeners)

Load when structuring Java TestNG suites, `testng.xml` parallel execution, `@DataProvider`, `@SharedScreen` lifecycle guards, listeners, or retries.

## 1. Annotation Lifecycle & Guardrails

```text
@BeforeSuite -> @BeforeTest -> @BeforeClass -> [@BeforeMethod -> @Test -> @AfterMethod] -> @AfterClass -> @AfterTest -> @AfterSuite
```

- Always mark teardown hooks `alwaysRun = true` (`@AfterMethod(alwaysRun = true)`) so failed setup/assertions never leak WebDriver or `ThreadLocal` sessions.
- Use `groups` (`smoke`, `regression`, `api`) cleanly; never depend on implicit alphabetical execution order (`dependsOnMethods` only for genuine multi-step setup when single-test isolation isn't practical).

## 2. Stateful `@SharedScreen`, Group-Filter Pruning & Fixture Package Isolation

- **Group-Filter Anchor Pruning (`ITestContext.getExcludedMethods()`):** When `smoke.xml` or group filters exclude a `@SharedScreen` anchor or leave orphaned `dependsOnMethods` chains, inspect `context.getExcludedMethods()` in `IMethodInterceptor` / `@BeforeClass` and prune or cascade-skip dependent steps cleanly via an `abortedSharedAnchors` registry so filtered runs never fail mid-screen or leak half-initialized state.
- **Ban `@DataProvider` + `@SharedScreen`:** Never combine `@DataProvider` with `@SharedScreen`—multi-row parameter iteration mutates the shared screen invariant across iterations.
- **Fixture Subclass Package Isolation (`toolingfixtures.*`):** Never place test-harness or listener verification fixture subclasses inside `testPackage.*` when `testng.xml` or Maven Surefire scans `<package name="testPackage.*"/>` (causes `SurefireBooterForkException` on synthetic inner/filtered harnesses); isolate test-tooling fixtures in a disjoint `toolingfixtures.*` package.

## 3. `@DataProvider` & `testng.xml` Parallelism

- Set `parallel = true` on `@DataProvider(name = "...", parallel = true)` and configure thread pool sizing cleanly via `data-provider-thread-count="4"` in `testng.xml`.
- `testng.xml` parallel modes: `parallel="methods"` for stateless independent tests; `parallel="classes"` when `@BeforeClass` shares heavy setup; inject env config cleanly via `<parameter>` + `@Optional("chrome")`.
- Never use static mutable `SoftAssert`—instantiate a fresh `new SoftAssert()` inside each `@Test` (or `ThreadLocal<SoftAssert>`) and always call `softAssert.assertAll()`.

## 4. Listeners & Pre-Driver Fast-Skip (`preClassSkipReason` / `preSkipReason`)

- Evaluate `preClassSkipReason` and `preSkipReason` inside `IInvokedMethodListener.beforeInvocation` **before** `@BeforeMethod` creates a local emulator or cloud Appium/BrowserStack driver so platform-gated, audience-missing, or remote-config `TEMPORARILY UNAVAILABLE` (`Blocked`) tests skip in `< 3s` without session spin-up; reserve `SkipException` strictly for pre-driver environment/config blocks, never page-object missing-landmark failures.
- Attach `ITestListener` (or `ISuiteListener`) via `testng.xml` `<listeners>` or `META-INF/services/org.testng.ITestNGListener` for Allure attachments/metrics.
- Cap `IRetryAnalyzer` strictly (`maxRetries <= 1` in CI) and tag retried failures (`@Flaky` / status `FLAKY`)—never hide chronic flakiness silently.

## Linked Skills

- [maven-surefire.md](maven-surefire.md) | [allure-reporting.md](allure-reporting.md) | [json-test-data.md](json-test-data.md) | [browserstack.md](../../test-env-setup/references/browserstack.md) | [java-coding.md](../../engineering-craft/references/java-coding.md)
