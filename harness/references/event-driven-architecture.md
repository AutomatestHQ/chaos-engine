# 16. Event-Driven Agent Architecture

Clean-room patterns (`#1058`–`#1061`).

- **Single-TX WAL journal**: commit state, `handled_events(namespace,aggregate_key,event_id)`, and UUIDv5 `derived_event_id` outbox rows inside one `BEGIN IMMEDIATE` SQLite WAL TX (no dual-write window).
- **CAS & CQRS**: fence writes via `expected_version` (`StaleVersionError`, max 5 jittered retries); serve reads with `WHERE version>0` and `commit_seq>after_seq`.
- **Effect receipts**: log `PENDING -> COMMITTED` per `(activation_id,step_seq,tool_call_sha256)`; replay committed digests, halt with `AmbiguousEffectError` on stuck `PENDING`.
- **Envelopes & lanes**: tolerant-in (`read_tolerantly`), strict-out (`validate_strict_outbound`, no implicit non-`None` defaults), `code_answers=False` -> `NoAnswerError`, credential strip (`identitytoken`, `authorization`, `cookie`, `api_key`, `access_token`, `x_api_key`), FIFO `KeyedLanes` (`max_attempts>=1`, `max_hops=8`, `quarantine.jsonl`).
- **Context & evals**: fail-closed `ceil(chars*0.478)+reserve+tools<=num_ctx`, CoT answer headroom, Pareto pruning, `<=4B`/`4,740 MiB` local strictly for extraction/classification/pairwise; holistic prompt edits; `ScriptedModelDouble` + `assert_nothing_lost`.
