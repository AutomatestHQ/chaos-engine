# Layered Properties Configuration & Precedence

Load when designing or debugging `.properties` / `.env` runtime configuration for Java/TestNG/JUnit suites or multi-environment test harnesses.

## 1. Strict Five-Layer Precedence (Highest Wins)

Resolve every configuration key through one documented order:

1. **CLI / JVM System Properties:** `-Dbase.url=...` (`System.getProperty`)
2. **Environment Variables:** `BASE_URL` / `TEST_ENV` (`System.getenv`)
3. **Gitignored Local Override:** `local.properties` (developer machine tweaks, never committed)
4. **Environment Profile:** `<env>.properties` (e.g. `staging.properties` selected by `test.env`)
5. **Committed Defaults:** `default.properties` (non-secret baseline defaults)

## 2. Typed Facade & Encoding Discipline

- Wrap raw lookups inside one typed `TestConfig` interface/class (`baseUrl()`, `headless()`, `timeout() -> Duration`), eliminating raw string keys scattered across tests.
- Load `.properties` with `InputStreamReader(stream, StandardCharsets.UTF_8)` (legacy `Properties.load(InputStream)` defaults to ISO-8859-1 and silently corrupts Unicode!).
- **Fail fast at startup:** validate required keys (`Objects.requireNonNull` / URI syntax check) before launching browsers or pools, naming the missing key and layer checked.

## 3. Secrets & Diagnostic Safety

- Keep `local.properties` and `.env` in `.gitignore`; commit `.env.example` / `default.properties` with empty placeholders only.
- When dumping active config on test failure, mask keys matching `token`, `secret`, `password`, `key`, `auth`.

## Linked Skills

- [json-test-data.md](json-test-data.md) | [java-coding.md](../../engineering-craft/references/java-coding.md) | [cross-os-portability.md](../../engineering-craft/references/cross-os-portability.md)
