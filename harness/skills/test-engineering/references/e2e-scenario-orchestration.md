# E2E scenario orchestration

On demand. Load this when one realistic journey crosses more than one surface: web, mobile, API, or database. Load a surface skill for that surface's locator or protocol rules. Do not paste those rules here.

Delegate pack syntax through `route(pack_kind, addon_present, denied)` in [route.py](../route.py).

## Load one

| Question | Load |
| --- | --- |
| Given/When/Then, hybrid seed, clocks, non-functional budgets | [journeys.md](journeys.md) |
| Web locators | [web-e2e-automation](web-e2e-automation.md) |
| Mobile lifecycle | [mobile-testing](mobile-testing.md) |
| API or contract | [api-integration-testing](api-integration-testing.md) |
| Database oracle | [database-testing](database-testing.md) |
| JSON data, `.properties` config, Allure 3 | [json](json-test-data.md), [props](properties-config.md), [allure](allure-reporting.md) |
| Grid 4, BrowserStack, LambdaTest | [grid](selenium-grid.md), [browserstack](../../test-env-setup/references/browserstack.md), [lambdatest](../../test-env-setup/references/lambdatest.md) |
| Final-stage passive E2E security posture (headers, cookies, CORS, storage, authz matrix) | [e2e-security-gate](../../../../addons/secure-by-design/skills/e2e-security-gate/SKILL.md) |

## Rules

- Write the journey as Given/When/Then. One behavior per scenario.
- Hybrid pattern: seed through the API or the database, act through the GUI, assert the UI and the API and the database.
- Test data is synthetic and free of PII. Clocks are injected. No wall clock and no production URL.
- Non-functional checks name the ISO/IEC 25010:2023 characteristic: interaction capability (WCAG 2.2), performance efficiency, reliability, or security (OWASP ASVS 5.0, API Top 10, MASVS). Name the bar. Do not turn it into an attack procedure.
- Tail stage: after functional journeys pass, run the passive [e2e-security-gate](../../../../addons/secure-by-design/skills/e2e-security-gate/SKILL.md) against captured HAR, browser JSON bundles, and declarative role/authz status matrices.
