# Architecture Decision Records (ADRs) & Trade-Off Analysis

Load before committing to any hard-to-reverse schema, protocol, persistence format, API boundary, or cross-module architectural shift.

## 1. Reversibility Gate

| Tier | Examples | Required Rigor |
| --- | --- | --- |
| Type 1 (Hard to reverse) | Public API contracts, wire/storage formats, auth boundaries, data migrations | Written ADR + 2+ rejected alternatives + rollback/migration path |
| Type 2 (Reversible) | Internal helpers, module splits, non-public flags | Inline design note or brief trade-off bullet |

## 2. Lightweight ADR Template

Keep each ADR concise (15-40 lines) and co-located with code or `docs/adr/`:

```markdown
# ADR-NNN: <Short Noun Phrase>
Status: Proposed | Accepted | Superseded by ADR-MMM
Reversibility: Type 1 (Hard) | Type 2 (Reversible)

## Context
- Problem, non-functional constraints (latency, budget, OS/runtime limits), and cited `file:line` evidence.

## Decision
- Concrete architectural choice and boundary ownership.

## Alternatives Considered & Rejected
1. **Option A:** <Why rejected — measured cost, coupling, lock-in, or failure mode>.
2. **Option B:** <Why rejected>.

## Consequences & Migration
- **Gains:** <Quantified benefit>.
- **Costs / Debt:** <Explicit trade-offs accepted>.
- **Rollout / Rollback:** <Expand-and-contract or flag-gated revert steps>.
```

## 3. Review Checklist

- Does the Context cite measured numbers or live code anchors instead of speculation?
- Are at least two realistic alternatives compared on the same axes (cost, failure mode, operational load)?
- Are compatibility and rollback paths explicit for Type 1 changes?
