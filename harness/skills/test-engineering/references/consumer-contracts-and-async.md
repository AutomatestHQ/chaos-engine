# Consumer Contracts and Async Event Testing

Verify producer/consumer compatibility across HTTP, webhooks, and message brokers without brittle whole-mesh environments.

## Consumer-Driven Contracts (Pact / OpenAPI)
- Consumer tests declare minimal request expectations and field matchers (`like()`, `term()`) — avoid exact timestamp/UUID assertions.
- Publish pacts tagged by branch/version and verify on provider CI against real controller serialization and middleware; run `can-i-deploy` before production promotion.
- Supplement Pact with breaking-change OpenAPI diffs (`oasdiff`) blocking removed fields or tightened enums without API version bump.

## Async Brokers, Queues, and Webhooks
- **Schema & Envelope:** Validate CloudEvents / AsyncAPI payload structure, `correlationId`, and schema registry compatibility (`BACKWARD`).
- **Idempotency & Redelivery:** Replay duplicate events with the same `idempotencyKey`/`messageId` and assert single side-effect persistence.
- **DLQ & Poison Pills:** Inject malformed payloads and verify bounded retry + Dead-Letter Queue routing without blocking consumer partitions.
- Wait deterministically on queue depth, outbox row, or webhook receiver callback rather than `sleep()` polling.
