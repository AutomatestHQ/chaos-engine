# Typed Shared Findings & Equal-Agent-Hour Pareto

Clean-room multi-agent handoff contract keeping ChaosEngine's `WIP 1 writer` law (`+0 B` L1; ideas only from `microsoft/Agensh` `MIT` / `arXiv:2609.26781`, zero copied code).

## Five Finding Types

| Kind | Meaning | Promotion Rule |
| --- | --- | --- |
| `OBSERVED` | Raw tool output, frame, metric, or file snippet seen directly | Cite exact path, line, or command output. |
| `FACT` | Verified truth backed by reproducible evidence | Requires an `evidence_ref` pointing to an `OBSERVED` check or passing test. |
| `FAIL` | Failing assertion, regression, or violated gate | Remains open until superseded by a verified passing `FACT` or `PATCH_SUMMARY`. |
| `CLAIM` | Hypothesis, inferred cause, or unverified note | Never promote to `FACT` or gate completion without independent verification. |
| `PATCH_SUMMARY` | Exact files, commit/diff summary, and verification run for a write | Emitted only by the single slice writer for that branch/worktree. |

## Minimal Record Fields

`kind`, `id`, `author`, `summary`, `evidence_ref` (path/line/commit/command), optional `supersedes`. Keep entries append-only and one-line scannable so reviewers separate raw facts from unverified claims.

## WIP 1 Writer & Pareto Evaluation

- **WIP 1 writer:** Any number of read-only scouts or reviewers may publish `OBSERVED`, `FACT`, `FAIL`, or `CLAIM` entries; only one assigned writer mutates code per branch/worktree and emits `PATCH_SUMMARY`.
- **Equal-agent-hour Pareto:** Compare workflow or harness variants by pass rate versus total agent-hours (wall time * active agents) at equal budget. Reject lower-cost tweaks that regress pass rate and discard extra-agent fan-outs that do not move the Pareto frontier.
