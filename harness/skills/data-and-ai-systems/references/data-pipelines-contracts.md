# Data Pipelines and Contracts

Reliable data flow.

## Rules

- Schema registry + versioned contracts.
- Idempotent ingestion; exactly-once or at-least-once with dedup.
- Backfill strategy; late-arriving data handled.
- Data quality checks before serving.
- Lineage tracked.

## Failure modes

- Schema drift breaks downstream.
- Duplicate events.
- Silent data loss.

## Checklist

- [ ] Contract versioned
- [ ] Quality checks
- [ ] Backfill plan
- [ ] Lineage present
