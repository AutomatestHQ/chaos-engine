# Database testing

On demand. Load this for schema and constraints, expand-contract migrations, rollbacks, ACID, concurrency, idempotency, query-plan or N+1 checks, and database oracles on an end-to-end journey.

Delegate client syntax through `route(pack_kind, addon_present, denied)` in [route.py](../route.py). No dialect cookbook lives here.

## Load one

| Question | Load |
| --- | --- |
| Schema, migrations, concurrency, plans, oracles | [oracles.md](oracles.md) |
| Journey that also touches UI or API | [e2e-scenario-orchestration](e2e-scenario-orchestration.md) |

## Rules

- A constraint test must be able to fail when the constraint is dropped.
- Expand, then migrate readers, then contract. Prove the rollback of the expand before the contract step.
- A concurrency test names the isolation and the expected winner. A second run with the same key is the idempotency check.
- A query-plan check fails when a new sequential scan or an N+1 appears on the named query. Do not paste the whole plan into the report.
- End-to-end database asserts read committed rows. They do not trust the UI alone.
- Synthetic data only. No production connection string and no live PII.
