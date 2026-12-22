# Feature Flags and Zero-Downtime Migrations

Verify schema evolution and dark-launched features before, during, and after rollouts.

## Expand-and-Contract Migrations
- Never rename/drop a live column in one release while old application pods still read/write it:
  1. **Expand:** Add nullable column/table + dual-write in new code + backfill script.
  2. **Switch:** Verify old & new app versions against N-1/N schemas; shift reads to new column.
  3. **Contract:** Drop legacy column only after previous release is retired.
- Run CI migration up -> seed data -> migrate down (rollback) -> re-up checks against disposable DB containers.

## Feature Flag Testing Matrices
- Avoid combinatorial explosion (`2^N`): test **all critical flags ON**, **all OFF**, plus targeted toggles for changed workflows.
- Assert clean 404/feature-disabled behavior when flag is OFF and ensure toggle cleanup PRs accompany general availability rollout.
- Pair blue/green or canary rollouts with synthetic smoke probes and automated error-budget rollback triggers.
