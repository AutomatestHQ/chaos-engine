# Write-back

At the end of a session, save one drawer and one to three triples when the decision, incident, or cross-room dependency will matter again. Add one tunnel when two subsystems now depend on each other.

When nothing durable changed, record that and skip the write.

For incident root causes, prefer `brain_bridge.record_causal_root_cause()` with a canonical `path::Symbol` anchor, validated `fault_side`, optional `memory_mode` (`missed-write`, `state-staleness`, `overgeneralization`, `rationale-erosion`, `pollution`, `redundancy`, `missed-read`, `following-failure`, `subagent-handoff-loss`), and privacy-scrubbed cause/mitigation text. Query affected code via `query_causal_blast_radius()` (`EXTRACTED` edges ranked ahead of `INFERRED`).
