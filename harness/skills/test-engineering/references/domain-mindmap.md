# Testing & Engineering Skills Map (19 Domains)

Load when selecting one L2 domain card across runners, reporting, test data, Web/Mobile drivers, cloud grids, languages, IDEs, or CI/CD workflows.

## Ecosystem Mindmap

```mermaid
mindmap
  root["ChaosEngine Testing & Engineering Skills"]
    hub_test["test-engineering (Master Testing Hub)"]
      spoke_web["web-e2e-automation"]
        w_sel["Selenium WebDriver (4.x, BiDi, Grid 4)"]
        w_pw["Playwright (Test, CLI, Agents)"]
        w_loc["Element Identification (Web & Mobile Locators)"]
      spoke_mob["mobile-testing"]
        m_app["Appium 2/3/4 (Server, Drivers, Ports)"]
        m_dev["Android AVD & iOS Simulator (Headed/Headless)"]
        m_pat["Mobile Patterns & W3C Gestures"]
      spoke_env["test-env-setup (env_doctor.py)"]
        e_mat["Cross-OS Setup Matrix"]
        e_bs["BrowserStack (SDK, Automate, App Automate, Local)"]
        e_lt["LambdaTest (Web/App, Tunnel, HyperExecute)"]
      spoke_run["Runners & Reporting"]
        r_tng["TestNG"]
        r_ju["JUnit 5/6"]
        r_sur["Surefire"]
        r_all["Allure 3"]
      spoke_data["Test Data & Config"]
        d_json["JSON Overlays"]
        d_prop["Properties"]
        d_seed["Builders & Seeding"]
      spoke_nft["non-functional (k6/WCAG/Visual/Chaos)"]
    hub_craft["engineering-craft"]
      c_oop["OOP / SOLID"]
      c_java["Java 17/21"]
      c_ts["TypeScript"]
      c_vsc["VS Code"]
      c_ij["IntelliJ MCP"]
    hub_cicd["ci-cd"]
      ci_gha["GitHub Actions"]
```

## Runners, Build, Reporting & Data Cards (This Hub)

| Domain | Load |
| --- | --- |
| TestNG annotations, XML parallel, listeners | [testng.md](testng.md) |
| JUnit 5/6 parallel properties, extensions | [junit.md](junit.md) |
| Maven Surefire, `forkCount`, `surefire-watch` | [maven-surefire.md](maven-surefire.md) |
| Allure 3, AspectJ `-javaagent`, `categories.json` | [allure-reporting.md](allure-reporting.md) |
| Layered JSON data (`base` + `<env>`), schemas | [json-test-data.md](json-test-data.md) |
| `.properties` precedence, typed facade, secrets | [properties-config.md](properties-config.md) |
| Builders, seeding & transactional DB isolation | [test-data-builders-and-seeding.md](test-data-builders-and-seeding.md) |

## Peer Hub Cards

- **Web:** [locators-dom.md](locators-dom.md), [playwright.md](playwright.md), [selenium-bidi.md](selenium-bidi.md), [selenium-grid.md](selenium-grid.md)
- **Mobile:** [appium-server-drivers.md](appium-server-drivers.md), [mobile-devices-emulators.md](mobile-devices-emulators.md), [mobile-automation-patterns.md](mobile-automation-patterns.md)
- **Grids:** [env-matrix.md](../../test-env-setup/references/env-matrix.md), [browserstack.md](../../test-env-setup/references/browserstack.md), [lambdatest.md](../../test-env-setup/references/lambdatest.md)
- **Craft:** [oop-principles.md](../../engineering-craft/references/oop-principles.md), [java-coding.md](../../engineering-craft/references/java-coding.md), [typescript-coding.md](../../engineering-craft/references/typescript-coding.md), [vscode.md](../../engineering-craft/references/vscode.md), [intellij-idea-mcp.md](../../engineering-craft/references/intellij-idea-mcp.md)
- **CI/CD:** [github-actions-workflows.md](../../ci-cd/references/github-actions-workflows.md), [feature-flags-and-migrations.md](../../ci-cd/references/feature-flags-and-migrations.md)
- **Non-Functional:** [performance-and-load.md](performance-and-load.md), [accessibility-wcag.md](accessibility-wcag.md), [visual-regression.md](visual-regression.md), [chaos-and-fault-injection.md](chaos-and-fault-injection.md)
- **API/Sec:** [consumer-contracts-and-async.md](consumer-contracts-and-async.md), [dast-and-fuzzing.md](../../security-audit/references/dast-and-fuzzing.md)
