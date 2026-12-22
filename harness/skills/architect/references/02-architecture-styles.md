# 2. Architecture Styles

Pick by forces, not fashion.

| Style | Best when | Cost |
| --- | --- | --- |
| Monolith | Small team, fast iteration, unclear boundaries | Deploy coupling |
| Modular monolith | Need module boundaries, single deploy | Discipline required |
| Microservices | Independent scale/teams, clear domains | Ops complexity |
| Event-driven | Async workflows, decoupling | Debugging, ordering |
| Serverless | Spiky load, short tasks | Cold start, vendor lock |

## Decision rules

- Start modular monolith; split only on proven need.
- A service owns one data store; no shared DB.
- Sync calls across services only for user-facing latency; prefer async.
- Measure: deploy frequency, lead time, MTTR before/after split.

## Failure modes

- Distributed monolith (services coupled by sync calls).
- Premature microservices (no clear boundaries).
- Shared library version hell.
- Chatty cross-service calls.

## Checklist

- [ ] Style matches team size and deploy cadence
- [ ] Data ownership explicit
- [ ] Failure isolation tested
- [ ] Rollback path exists
