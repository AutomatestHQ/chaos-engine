# Code Review Standards

Review design first, then correctness, tests, clarity. Pair with [change-review-method.md](change-review-method.md) (three lenses & hazards), [finding-contract.md](finding-contract.md) (evidence & refutation), and [bug-hunt-delta.md](bug-hunt-delta.md) (units, cascades, AI-code hazards).

## Severity

- Blocker: correctness/security/data loss.
- Major: maintainability/perf.
- Minor: style.
- Nit: optional.

## Rules

- Every comment actionable or question.
- Approve when blockers resolved.
- No style debates without linter.
- Praise good work specifically.

## Failure modes

- Bikeshedding.
- Rubber-stamp approvals.
- Vague comments.

## Checklist

- [ ] Design reviewed
- [ ] Tests reviewed
- [ ] Severity assigned
- [ ] Follow-ups tracked
