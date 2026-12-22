# CI Triage and Runner Quotas

Keep multi-platform CI fast, deterministic, and within hosted runner quotas.

## Hosted macOS & Concurrency Budgeting

- Keep concurrent hosted macOS VM jobs `<= 2` per workflow matrix; batch related installer/contract cells (`--batch`) onto a warm VM rather than fanning out single-cell macOS runners.
- Use `concurrency: group` + `cancel-in-progress: true` on non-release PR workflows to reclaim stale runs quickly.

## Triage & Verification Invariants

- Distinguish runner reclaim/timeout infrastructure errors from deterministic code regressions before retrying.
- Always run `python3 scripts/ci/run_test_shard.py --total 6 --verify-no-stranded-tests` (repo-only) so no new or moved test file sits outside sharded execution.
- Eliminate `xdist` flakiness via isolated `CHAOS_ENGINE_STATE_DIR`, unique `session_id` per test, mocked ambient host CLIs, and monotonic/injected clocks.
