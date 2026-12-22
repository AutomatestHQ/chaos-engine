# Maven Surefire & Failsafe (3.5+ / Parallel / AspectJ / Surefire-Watch)

Load when configuring `pom.xml` Surefire/Failsafe execution, JVM forks, `@{argLine}` weaving (Allure/JaCoCo), selective test filtering, or ChaosEngine Java pack integration.

## 1. Surefire vs Failsafe & Forking

| Plugin | Phase | Naming Convention | Use Case |
| --- | --- | --- | --- |
| `maven-surefire-plugin` | `test` | `*Test.java`, `Test*.java`, `*Tests.java` | Fast unit tests & suite XML runs |
| `maven-failsafe-plugin` | `integration-test` + `verify` | `*IT.java`, `IT*.java` | Live/container/E2E checks keeping `verify` exit codes |

- Configure `forkCount=1C` + `reuseForks=true` for stateless suites (or `reuseForks=false` only when native/static isolation fails).
- **Preserve `@{argLine}`!** When combining `jacoco-maven-plugin` (`prepare-agent`) and Allure AspectJ (`aspectjweaver`), always keep `<argLine>@{argLine} -javaagent:...</argLine>` in `pom.xml` so JaCoCo doesn't silently drop coverage or AspectJ weaving doesn't disappear. For fast local Tier-1 loops (`<30s`), pass `-Djacoco.skip=true` on the CLI (`mvn test -Dtest=... -Djacoco.skip=true`) instead of editing `pom.xml`.

## 2. Suites, Filters & Retries

```bash
mvn test -Dtest=CheckoutTest#shouldCompleteOrder
mvn test -Dgroups=smoke -Dsurefire.suiteXmlFiles=smoke.xml
mvn test -Dsurefire.rerunFailingTestsCount=1
```

- Pass `<properties>` explicitly or `-DargLine=...` carefully—don't overwrite `pom.xml` `argLine` unless `@{argLine}` is kept intact.
- Coordinate with [harness/packs/java/pack.md](../../../packs/java/pack.md) (`maven_tools.py` `surefire-watch` / `--same-root-limit`): stop early when identical root-cause failures repeat (`exiting 5` with `Resume at:` guidance) instead of burning minutes on cascaded browser/grid failures.

## Linked Skills

- [testng.md](testng.md) | [junit.md](junit.md) | [allure-reporting.md](allure-reporting.md) | [pack.md](../../../packs/java/pack.md)
