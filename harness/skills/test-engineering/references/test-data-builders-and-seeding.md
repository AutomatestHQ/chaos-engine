# Test Data Builders, Seeding, and Isolation

Keep unit, API, and E2E suites parallel-safe and immune to shared mutable state.

## Builder & Object Mother Patterns
- Provide fluent factory builders (`OrderBuilder().withTotal(100).withStatus("PAID").build()`) defaulting every required field to valid values so tests only specify what varies.
- Scope factories close to domain models or shared test support modules; avoid hidden random values unless logged (`seed=<int>`) for deterministic replay.

## Database & Environment Isolation
- Prefer ephemeral per-worker schemas or transactional savepoint rollbacks for fast unit/service persistence tests.
- For API/E2E suites where HTTP commits cross transactions, seed via test-only API/fixture setup with unique tenant/correlation prefixes and clean up via `DELETE` / `TRUNCATE` teardown rather than sequential auto-increment ID assumptions (`id == 1`).
- Pair externalized JSON/<env> overlays (`json-test-data.md`) with builders so sensitive tokens come from secret fixtures, never committed literals.
