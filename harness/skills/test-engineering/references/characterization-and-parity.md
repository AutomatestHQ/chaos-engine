# Characterization, Parity Ledger & Version Comparison

Pin existing behavior before refactoring or migrating a legacy system. Oracle names follow [test-analysis-design.md](test-analysis-design.md) (`differential`, `specified`). Validate JSON ledgers with [parity_ledger_check.py](../scripts/parity_ledger_check.py).

## 1. Characterization Capture Plan

- Run the smallest representative input set using synthetic inputs we generate, in a throwaway directory, with fixed seed/clock and tight time/output caps—never production data.
- Executing third-party or legacy code we did not write requires explicit owner approval first.
- **Per-run record:** command, input, relevant env vars, exit code, stdout/stderr, files changed, and outbound call names (never secret values).
- **Normalize, then repeat:** list volatile-field normalizers (timestamps, generated IDs, sort order, absolute paths) with the transcript. Run twice identically; any remaining diff is nondeterminism—record it as an unknown, never freeze it into a golden file.
- **Observed, not intended:** assert only what the legacy target actually does. Keep discovered bugs flagged in the transcript; fixing them is a separate owner decision.

## 2. Parity Ledger & Proof-Level Ladder

Track every migration/rebuild requirement in a parity ledger (`rows` list):
- `expectation_id`, `behavior`, `owner` (module/owner in new system)
- `case_kind`: `works` | `refuses` | `bad-input` | `cancel` | `shutdown` (`shutdown` covers failure/stop)
- `min_proof_level` & `proof_level` from the ladder below
- `verifier` (command/test id), `verifier_result` (`pass` / `fail`), `status` (`met`, `not_met`, `not_yet_testable`), `reason`

**Proof-level ladder (lowest to highest):**
`unit` < `component` < `contract` < `e2e` < `prod-like` < `outside-check`

A lower level never proves a higher requirement: a `unit` test cannot mark a runtime-only or cross-process `e2e` expectation `met`.

## 3. Version Comparison & Retirement Evidence

- **Version comparison:** compare like with like; keep ambiguous matches unmatched and listed explicitly; report an endpoint/behavior as added or removed only when both sides were fully covered.
- **Retirement evidence:** "unused" is an observation carrying `time window`, `telemetry/log source`, and `coverage` (e.g., 30-day prod ingress + worker logs).
