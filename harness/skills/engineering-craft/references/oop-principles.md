# OOP Principles for Maintainable Automation

Load when designing test suites, page/component objects, Screenplay tasks, or service helpers in Java, TypeScript, C#, or Python.

## 1. SOLID in Test Automation

| Principle | Test Automation Practice | Anti-Pattern to Reject |
| --- | --- | --- |
| Single Responsibility (SRP) | One component/page object models one cohesive region; test class owns assertions | God `BasePage` mixing clicks, DB queries, and reporting |
| Open/Closed (OCP) | Extend behavior via strategy interfaces (`AuthStrategy`, `DriverFactory`) | `switch (env)` chains copy-pasted across suites |
| Liskov Substitution (LSP) | Web/API/mobile drivers honor identical capability contracts | Subclass throwing `UnsupportedOperationException` on shared method |
| Interface Segregation (ISP) | Small role interfaces (`Clickable`, `Readable`, `Waitable`) | Fat base contract forced on API-only steps |
| Dependency Inversion (DIP) | Tests depend on injected `TestConfig` / `SessionContext` abstractions | `new ChromeDriver()` hardcoded inside `@Test` methods |

## 2. Composition Over Inheritance

- Never build deep `BaseTest -> AuthBaseTest -> FeatureBaseTest` or `BasePage` hierarchies—prefer fixtures, JUnit/TestNG extensions, or injected helper components.
- Share cross-cutting behavior (logging, retries, screenshots, API seeding) via composition or lifecycle callbacks.

## 3. Encapsulation, Law of Demeter & DAMP vs DRY

- **Hide raw locators** inside page/component objects; expose domain actions (`submitOrder(order)`) and queries (`orderStatus()`).
- **Keep assertions in tests**, not hidden inside page object action methods (except fluent `verifyLoaded()` navigation guards).
- **DAMP over DRY in test bodies:** a readable 10-line self-contained `@Test` beats clever parameterized indirection that hides setup failures.

## Linked Skills

- [java-coding.md](java-coding.md) | [typescript-coding.md](typescript-coding.md) | [modularity-and-refactoring.md](modularity-and-refactoring.md)
