# 1. Problem Framing and DDD

Frame before design. Separate problem from solution.

## Problem framing

- State the user/system outcome in one sentence.
- List 3 non-goals.
- Define measurable acceptance (tests, SLO, latency).
- Identify the riskiest assumption; name cheapest experiment.

## Trade-off table

| Lens | Ask |
| --- | --- |
| Value | Who benefits, how measured? |
| Cost | Effort, infra, ops burden |
| Reversibility | Can we undo in one release? |
| Risk | Worst credible failure |

## DDD

- One bounded context per model. No shared mutable model across contexts.
- Ubiquitous language: code names == domain words.
- Aggregates: one transactional consistency boundary; reference by ID only.
- Domain events for cross-context facts; eventual consistency explicit.
- Anti-corruption layer at external boundaries.

## Failure modes

- Anemic domain model (logic in services).
- Shared database coupling contexts.
- Leaking infra types into domain.
- "God" aggregate locking everything.

## Checklist

- [ ] Outcome measurable
- [ ] Non-goals written
- [ ] Context map drawn
- [ ] Aggregate invariants named
- [ ] Failure mode per invariant
