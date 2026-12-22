# Bug-Hunt Checklist (Delta)

Delta checks for unknown defects not already covered by [test-design.md](../../../references/test-design.md) (state transitions, boundaries), [concurrency-and-perf.md](concurrency-and-perf.md) (races, timeouts, bounds), [code-review-standards.md](code-review-standards.md), and [incident-rca](../../incident-rca/SKILL.md) (known failures).

## 1. Units, Scales & Off-by-One Conversions

- Mixed time units (`ms` vs `s` vs `ns`, ISO-8601 vs epoch seconds) between caller, config, and library APIs.
- Mixed money/quantity scales (minor units/cents vs decimal, bytes vs KiB, UTC vs local timezone, 0-based vs 1-based page/index offsets).
- Integer truncation or float rounding in thresholds, percentages, and billing/quota arithmetic.

## 2. Cascades, Retries & Fan-Out

- Nested retry loops multiplying attempts (`outer_retries * inner_retries`) past caller deadlines or rate limits.
- Unbounded fan-out (`Promise.all`, thread pools, batch queries) triggered by caller-controlled list size without chunking or concurrency caps.
- Missing idempotency keys on retried side-effecting calls (charges, emails, webhook deliveries).

## 3. Guards That Pass While Production Fails

- Assertions or loops over collections that succeed vacuously when the input collection is empty (`all(...)` on `[]`).
- Test-only env defaults or overly permissive mocks masking missing required config in production startup.
- Code branching on `CI` or test environment variables that alters product behavior instead of test harness setup.

## 4. AI-Written-Code Hazards

- Nonexistent imports, flags, CLI options, or SDK methods invented from memory instead of verified against installed/locked packages.
- Hardcoded success stubs (`return True`, empty catch blocks) or dropped validation/auth checks added to turn a failing test green.
- Newly added package names that do not exist in the lockfile/registry or resemble popular packages by one character (typosquatting).

After confirming any defect here, check for siblings with [variant-search.md](../../incident-rca/references/variant-search.md).
