# ChaosControl Multi-Device Contract (Federated Pointer)

Canonical contract ownership moved to `AutomatestHQ/chaos-control` and the local add-on router `addons/chaos-control-playbooks/SKILL.md` to eliminate static v3.2 snapshot drift.

## Key Invariants

- **Single upfront approval (`MAX_APPROVALS = 1`):** Phase 0 read-only pre-flight, Phase 1 single approval, Phase 2 `POST /batch` (`stop_bg_on_complete: false` on intermediate calls, `90s` idle watchdog), Phase 3 `finally:` `stop_bg` teardown.
- **Irreversible-commit carve-out:** Keep `require_confirm_before_commit: true` before payments, outbound messages, destructive deletions, or permission changes; see [android-background-control.md](android-background-control.md#2-asynchronous-background-worker--irreversible-action-gates).
- **Zero PII:** Keep relay hosts, tokens, and device IDs parameterized via env/config.
