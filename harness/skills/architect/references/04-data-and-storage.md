# 4. Data and Storage

One writer per fact. Migrations are code.

## Rules

- Expand/contract for schema changes; never break old readers in one step.
- One writer per aggregate; readers use projections.
- Backups tested by restore; RPO/RTO stated.
- Index by query shape; measure p99.

## Storage choice

| Need | Pick |
| --- | --- |
| ACID transactions | Relational |
| Flexible schema, doc | Document store |
| High write throughput, wide rows | Wide-column |
| Cache, session | Key-value + TTL |
| Search | Search engine (rebuildable) |

## Failure modes

- Dual write (DB + event) without outbox.
- Migration locks table (no online DDL).
- Hot partition (poor key).
- Unbounded table growth (no retention).

## Checklist

- [ ] Migration reversible or forward-only documented
- [ ] Backup restore tested
- [ ] Query plan checked
- [ ] Retention policy set

## Single-writer state

`StateStore` writes use `expected_version` CAS and do not delete. CQRS `StateView` reads committed `version > 0` rows and `after_seq` watermarks. Journal, outbox, and tool effect receipts commit in one transaction. Do not rewrite unbounded single-row JSON history.
