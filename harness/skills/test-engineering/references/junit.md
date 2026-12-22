# JUnit 5 / 6 (Platform / Jupiter) Testing Guide

Load when designing JUnit Jupiter unit, API, or E2E suites, parameterized specs, extensions, or parallel execution configs.

## 1. Lifecycle, Tagging & Extensions

- Prefer **JUnit Extensions** (`@ExtendWith(...)` / `BeforeEachCallback` / `AfterEachCallback` / `TestWatcher`) over base-class inheritance (`BaseTest`).
- Ensure `AfterEachCallback` / `@AfterEach` always cleans `ThreadLocal` resources (`DRIVER.remove()` in `finally`) even when setup throws midway.
- **Failure Capture Ordering (`AfterTestExecutionCallback` vs. `TestWatcher`):** `TestWatcher.testFailed()` runs *after* `@AfterEach`, when `ThreadLocal<WebDriver>` has already quit (`NoSuchSessionException`). Capture failure screenshots, HTML source, and browser console logs inside `AfterTestExecutionCallback` (`context.getExecutionException().isPresent()`), which executes immediately after `@Test` and before `@AfterEach`.
- Tag tests with `@Tag("smoke")`, `@Tag("integration")` and run filtered subsets cleanly via `-Dgroups=smoke` in Maven Surefire/Failsafe.

## 2. Parallel Execution (`junit-platform.properties`)

Configure parallel execution declaratively in `src/test/resources/junit-platform.properties`:

```properties
junit.jupiter.execution.parallel.enabled=true
junit.jupiter.execution.parallel.mode.default=concurrent
junit.jupiter.execution.parallel.mode.classes.default=concurrent
junit.jupiter.execution.parallel.config.strategy=dynamic
junit.jupiter.execution.parallel.config.dynamic.factor=1.0
```

- Annotate tests reading/mutating shared external state cleanly with `@Execution(ExecutionMode.SAME_THREAD)` or `@ResourceLock(value = "env-config", mode = ResourceAccessMode.READ_WRITE)`.
- Guard shared class setup with `@TestInstance(Lifecycle.PER_CLASS)` only when fixtures are immutable/thread-safe.
- **CLI-Overridable Parallelism (`-DthreadCount=N`):** wire `junit.jupiter.execution.parallel.config.strategy=fixed` with Surefire `configurationParameters` (`junit.jupiter.execution.parallel.config.fixed.parallelism = ${threadCount}`) so Linux Grid jobs run multi-threaded while single-session OS runners (such as macOS Safari) override `-DthreadCount=1 -Djunit.jupiter.execution.parallel.enabled=false` cleanly from CLI.

## 3. Parameterized Specs & Nested Grouping

- Use `@ParameterizedTest(name = "{0}")` with `@ValueSource`, `@CsvSource`, `@EnumSource`, or `@MethodSource` backed by JSON fixtures (`json-test-data.md`).
- Group related behavior cleanly using `@Nested` classes and human-readable `@DisplayName` reports for Allure integration.

## Linked Skills

- [maven-surefire.md](maven-surefire.md) | [allure-reporting.md](allure-reporting.md) | [java-coding.md](../../engineering-craft/references/java-coding.md) | [isolation.md](isolation.md)
