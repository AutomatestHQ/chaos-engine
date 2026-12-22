# JSON Test Data Externalization & Schema Validation

Load when externalizing parameterized test payloads, environment overlays, or mock API fixtures into JSON files instead of inline test constants.

## 1. Layered File Layout (`base.json` + `<env>.json`)

Separate invariant domain fixtures from environment-specific endpoints/IDs:

```text
src/test/resources/testdata/   (or tests/fixtures/)
  checkout.base.json           # shared structural defaults
  checkout.dev.json            # optional env overrides (never secrets)
  checkout.staging.json
  schemas/checkout.schema.json # JSON Schema Draft 2020-12 contract
```

Merge `base.json` with `<env>.json` recursively at load time (array replacement or keyed object merge documented explicitly); reject unknown keys via `"additionalProperties": false` in the schema.

## 2. Runner Wiring

- **TestNG (`@DataProvider`):** stream JSON rows into `Iterator<Object[]>` reading `record` / POJO items via Jackson `ObjectMapper` (`DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES` enabled).
- **JUnit 5/6 (`@MethodSource`):** return `Stream<Arguments>` or `Stream<RecordType>` loaded from `ClassLoader.getResourceAsStream(...)` (works in both IDE and Surefire forks). Note that **Jackson 3.x** relocates its Maven coordinate and Java package namespace from `com.fasterxml.jackson.core` to `tools.jackson.core:jackson-databind` (`tools.jackson.databind.ObjectMapper`), deserializing immutable Java `record` models out of the box without annotations.
- **Playwright (`@playwright/test`):** validate JSON fixtures once at module load with `zod`/`ajv`, then iterate parameterized `test(\`...\`, ...)` cases.

## 3. Hygiene & Parallel Safety Rules

- **Never commit real secrets or PII** in testdata JSON—inject test credentials from env vars or ephemeral sandbox endpoints only.
- **Parallel-safe mutating inputs:** generate per-run unique suffixes (`uuid` / run id) at runtime rather than hardcoding `"testuser1@example.com"` across concurrent workers.

## Linked Skills

- [properties-config.md](properties-config.md) | [testng.md](testng.md) | [junit.md](junit.md) | [typescript-coding.md](../../engineering-craft/references/typescript-coding.md)
