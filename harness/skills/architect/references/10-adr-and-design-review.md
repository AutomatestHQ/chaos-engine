# 10. ADR and Design Review

Hard-to-reverse choices get a 10-line ADR.

## ADR template

```
# ADR-NNN: title
Status: proposed|accepted|superseded
Context: problem and forces
Decision: what we chose
Consequences: trade-offs accepted
```

## Design review

- Review order: design > correctness > tests > clarity.
- Severity: blocker/major/minor/nit.
- Every comment actionable or question.
- Approve only when blockers resolved.

## Failure modes

- ADR written after the fact (no decision captured).
- Review bikeshedding style.
- No owner for follow-ups.

## Phase 0: Dependency-compatibility gate

Before introducing or upgrading a dependency, record a single-copy lockfile check:

| What | Evidence |
| --- | --- |
| Package + version | Exact lockfile pin (one version across repo) |
| License / runtime floor | Verified SPDX + supported OS/runtime version |
| Transitive conflicts | Lockfile resolution output (`0` duplicate majors) |

## Departure ADRs

Any temporary departure or waiver from an architecture rule or layer boundary must name an explicit `remove_when` trigger and owner in the ADR. Never land an open-ended waiver.

## Checklist

- [ ] Phase 0 `What | Evidence` table attached for new/upgraded dependencies
- [ ] ADR for hard-to-reverse choice (with `remove_when` trigger for departures)
- [ ] Reviewer named
- [ ] Action items tracked
- [ ] Supersession path clear
