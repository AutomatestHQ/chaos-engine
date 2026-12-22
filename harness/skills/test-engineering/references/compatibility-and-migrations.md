# API, Schema & CLI Backwards-Compatibility Auditing

Load when evolving REST/GraphQL/gRPC payloads, database schemas, JSON state files, or CLI flags/subcommands across versions without breaking existing callers or zero-downtime rollbacks.

## 1. Expand-and-Contract Evolution

Never mutate a live contract in one breaking jump:
1. **Expand:** add the new optional field, endpoint, table column, or CLI flag while continuing to read/write the legacy form.
2. **Migrate & verify:** backfill/dual-read consumers, ship clients using the new contract, and log deprecation warnings when the old path is hit.
3. **Contract:** remove the legacy field/flag only after a full release deprecation window with zero observed active callers.

## 2. Additive-First Compatibility Rules

| Surface | Safe (Backwards-Compatible) | Breaking (Requires Major Bump / Expand-Contract) |
| --- | --- | --- |
| JSON / REST responses | Adding optional fields; relaxing constraints | Renaming/removing keys, changing field types, tightening response enums |
| Request / schema inputs | Accepting new optional params with defaults; `--flag v` and `--flag=v` | Making an optional param required; changing default semantics |
| CLI interfaces | Adding subcommands/optional flags; preserving stable JSON keys | Removing subcommands, changing exit-code semantics, renaming existing flags |
| Protobuf / gRPC | Adding fields with unused tags | Reusing tag numbers, changing field types, deleting `required` semantics |
| State & receipt files | Incrementing `schemaVersion` additively; ignoring unknown forward keys cleanly | Rejecting newer versions on downgrade without clear recovery |

## 3. Verification Checklist

- Keep **golden contract fixtures** of previous-version requests, receipts, and responses in unit tests; assert current code still parses and migrates N-1 artifacts cleanly.
- Test **downgrade / rollback safety:** confirm N-1 binaries or scripts do not corrupt N state files.
- Cross-link wire/protocol contract tests in [protocols.md](protocols.md) and architecture trade-offs in [adr-and-tradeoffs.md](../../architect/references/adr-and-tradeoffs.md).
