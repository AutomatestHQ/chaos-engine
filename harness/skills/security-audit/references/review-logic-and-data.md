# Security Review: Business Logic & Data Lifecycle (Delta)

Use alongside [security-pyramid.md](security-pyramid.md) (API1 BOLA, API6 business flows, authorization matrix). This card adds only code-reading checks not already covered by [oracles.md](../../test-engineering/references/oracles.md) (idempotency, one row/charge/event), [coverage-matrix.md](../../test-engineering/references/coverage-matrix.md), [04-data-and-storage.md](../../architect/references/04-data-and-storage.md), [05-api-and-contracts.md](../../architect/references/05-api-and-contracts.md), and [06-frontend-and-client.md](../../architect/references/06-frontend-and-client.md).

## 1. Business-Logic Delta (API6, CWE-840)

- **Payment & external event binding:** On webhooks, callbacks, and checkout confirmations, verify the code binds the event to the stored order using **all** of: verified raw-body signature with replay/timestamp check, provider account/merchant id, external event id (idempotency), currency, and exact minor-unit amount. Checking only signature or status `"paid"` allows cross-order or amount mismatches.
- **Out-of-order & skipped workflow steps:** Trace multi-step state machines (signup -> verify -> approve -> payout; cart -> quote -> pay -> fulfill). Confirm each transition checks the exact allowed predecessor state inside an atomic DB transaction or conditional `UPDATE ... WHERE state = ?`. Reject skipped steps and replays of terminal states.

## 2. Data-Lifecycle & Tenant-Isolation Delta (API1, CWE-639)

- **Tenant filter by layer:** Follow `tenant_id` / `org_id` from request auth through service methods, ORM scopes, raw SQL queries, and async workers. Background jobs and batch exports frequently drop the tenant predicate that the HTTP handler enforced.
- **Shared keys without tenant scope:** Inspect cache keys (`redis.get`), rate-limit buckets, distributed locks, message-queue subjects, and object-storage paths. Any key built solely from a non-unique user input, slug, or numeric local id without `tenant_id` leaks or collides across tenants.
- **Derived copies & projections:** Check search indexes, CSV/PDF exports, analytics sinks, logs, and thumbnail caches. Confirm derived stores inherit the source ACL/tenant boundary and strip fields the caller cannot read.
- **Revoke & delete propagation:** When a user is removed, a role is downgraded, or a token/record is deleted, trace whether active sessions, refresh tokens, cached auth decisions, search documents, and replica/derived rows are invalidated or purged within the stated SLA.

## 3. Recording Candidates

Quote both the entry point (`file:line`) and the missing binding or tenant/state check (`file:line`), then pass to an independent verifier under `classify()` in [verify.py](../verify.py).
