# Async 4-Hook Compression Controller

Clean-room pattern for non-blocking background context compaction handoff (`+0 B` L1; ideas only from `ComputerUseAgent/AutoCua` `MIT`, zero copied code).

## Lifecycle Hooks

| Hook | Timing | Contract |
| --- | --- | --- |
| `reset()` | Session start / hard clear | Cancel any in-flight compression job, drop stale pending summaries, reset watermark counters. |
| `maybe_trigger(state)` | Post-turn when budget crosses threshold | Snapshot an immutable slice of older turns and launch one background summarization task if none is active. Never block the active turn. |
| `apply_pending(state)` | Safe turn boundary (before next prompt build) | If a background job finished cleanly for the matching snapshot generation, atomically swap the summarized prefix into active context and advance the generation marker. |
| `finish_run()` | Session / task teardown | Drain or cancel any still-running worker cleanly, discard uncommitted output if canceled, and leave no orphan threads or temp files. |

## Safety Invariants

- **Single flight:** At most one compression job runs per session; duplicate triggers while active are no-ops.
- **Generation guard:** Stamp every job with `(session_id, base_seq)`. If the live history diverges or `reset()` ran, discard the late summary rather than corrupting state.
- **Fail-open to intact history:** Timeouts, parser errors, or worker failures log once and leave the original uncompressed context untouched.
- **Boundary-only mutation:** Never rewrite messages mid-tool-call; swap only inside `apply_pending()` so tool-call / tool-result pairing stays valid.
- **Pinned invariants survive:** Preserve active objective, owner decisions, file paths, and open failures outside the compressed prefix.
