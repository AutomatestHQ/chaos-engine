# Allure Reporting (3.0.0+ Java / Playwright / Trends)

Load when setting up rich failure diagnostics, suite categorization, AspectJ `@Step`/`@Attachment` weaving, or CI trend history with Allure.

## 1. Allure Java 3.0.0+ Dependency & Agent Wiring

Use `io.qameta.allure:allure-bom` (Allure 3.0.0+ targeting Java 17+, TestNG 7.10+, or JUnit 5.10+) and bind AspectJ `-javaagent` inside Maven Surefire `@{argLine}`:

```xml
<dependencyManagement>
  <dependencies>
    <dependency>
      <groupId>io.qameta.allure</groupId>
      <artifactId>allure-bom</artifactId>
      <version>3.0.0</version>
      <type>pom</type>
      <scope>import</scope>
    </dependency>
  </dependencies>
</dependencyManagement>
```

In Allure Java `3.x`, legacy `allure-junit5` is removed—depend on `io.qameta.allure:allure-jupiter` (test scope) alongside `allure-java-commons` (compile scope if reusable helper/bot classes carry `@Step`). Without `-javaagent:${settings.localRepository}/org/aspectj/aspectjweaver/.../aspectjweaver.jar`, `@Step` and `@Attachment` methods silently omit trace entries!

## 2. Annotations & Failure Attachments

- **Hierarchy & Triage:** `@Epic`, `@Feature`, `@Story`, `@Severity`, `@Owner`, `@Issue`, `@TmsLink`, `@Flaky`, `@Muted`.
- **On failure:** attach failure screenshot PNG, console errors, and HTTP request/response pairs (`Allure.addAttachment("...", "image/png", stream, "png")`) inside listener/extension `onTestFailure` hooks—never flood passing steps with full DOM dumps.

## 3. Configuration & CI Trend History

- `allure.properties`: pin `allure.results.directory=target/allure-results` and issue/TMS link patterns.
- `environment.properties`: emit runtime OS, browser/version, JDK, and base env label (scrubbed of secrets!).
- `categories.json`: bucket infrastructure failures (`TimeoutException`, `WebDriverException`) separately from product defects (`AssertionError`).
- **Portable Single-File CI Artifacts (Allure 3 CLI):** install `allure` (`npm install -g allure`) and run `allure awesome target/allure-results --single-file -o target/allure-report` (fallback `allure generate ... --single-file`) to emit a self-contained `target/allure-report/index.html` artifact per OS/browser matrix leg.
- **Trends:** preserve prior `allure-report/history/` into the next `allure-results/history/` in CI before running multi-file trend builds.

## Linked Skills

- [test-report-flake.md](test-report-flake.md) | [maven-surefire.md](maven-surefire.md) | [mobile-automation-patterns.md](mobile-automation-patterns.md)
