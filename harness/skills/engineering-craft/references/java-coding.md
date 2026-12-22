# Java Coding Standards (17 / 21+ LTS)

Load when writing Java production, test framework, or automation code on Java 17 or 21+ LTS.

## 1. Modern Java Language Features

- **Value types (`record`):** model DTOs, API payloads, test data rows, and `TestConfig` slices as immutable `record`s.
- **Explicit hierarchies (`sealed`):** constrain polymorphic states (`sealed interface AuthResult permits Ok, Expired, Denied`) and pair with pattern matching `switch`.
- **Safe time & HTTP:** always use `java.time.Duration` / `Instant` (never raw millisecond `long` without unit suffix) and `java.net.http.HttpClient` or typed clients.
- **Resource & encoding hygiene:** wrap streams/connections in `try-with-resources`; always specify `StandardCharsets.UTF_8` explicitly when reading files or properties.

## 2. Thread-Safety & Test Isolation

- **Zero mutable `static` state:** tests running in parallel break immediately on shared `static WebDriver` or `static Properties`.
- **Guarded `ThreadLocal`:** when holding per-thread drivers/clients:
  - Initialize lazily via `ThreadLocal.withInitial(...)` or set explicitly before each test.
  - Always clean up in `@AfterMethod(alwaysRun = true)` (TestNG) or `AfterEachCallback` (JUnit) via `DRIVER.get().quit(); DRIVER.remove();`—omitting `.remove()` leaks pooled threads.

## 3. Logging, Exceptions & Quality Gates

- Use SLF4J (`log.info("...", arg)`)—never `System.out.println` or bare `e.printStackTrace()`.
- Never catch broad `Exception`/`Throwable` silently; preserve cause chaining (`throw new IllegalStateException("...", e)`).
- Enforce Checkstyle / SpotBugs / PMD cleanly; keep cyclomatic complexity low via cohesive helpers.

## Linked Skills

- [oop-principles.md](oop-principles.md) | [maven-surefire.md](../../test-engineering/references/maven-surefire.md) | [testng.md](../../test-engineering/references/testng.md) | [junit.md](../../test-engineering/references/junit.md)
