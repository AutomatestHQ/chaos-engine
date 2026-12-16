# Recovery Evidence & Unknowns

Use when analyzing a legacy system, undocumented service, or authorized target without trustworthy docs. Separate facts, inferences, and unknowns per DP3 in [ethical-conduct.md](../../../references/ethical-conduct.md) and [delivery-cycle.md](../../../references/delivery-cycle.md).

## 1. Start Block (Required Before Inspection)

Record at the top of the recovery note:
- **Target:** repo, binary, package, or URL.
- **Authority basis:** `owned` | `licensed` | `written permission` (stop and run [owner-consult](../../owner-consult/SKILL.md) if unstated; see consent table in [ethical-conduct.md](../../../references/ethical-conduct.md)).
- **Observation mode:** `read-only` (source/artifacts) | `controlled-run` (synthetic inputs we generate) | `instrumented` (explicit owner approval required).
- **Allowed outputs:** map, unknowns ledger, behavior spec, or tests.

## 2. Claim Labels & Negative Results

Every claim line needs a label, source/how obtained, and coverage scope:
- `observed` — directly read at `file:line` or captured from a run.
- `derived` — computed deterministically from `observed` facts.
- `inferred` — judgment about intent, naming, or unexecuted paths.

**Negative results:** Name exact patterns, directories, and share covered; "no caller found" is a lead until scope/coverage are stated ([change-review-method.md](../../engineering-craft/references/change-review-method.md)).

## 3. Feature Trace, Constants & Unknowns Ledger

- **Feature trace:** `trigger` -> `entry point` -> `data touched` -> `boundary crossed` -> `visible result`.
- **Constants & rules:** record `name`, `value`, `unit`, `where found`, and `observed | estimated`.
- **Predict, then verify:** state expected result before running any probe (`tool.py reflection receipt`, [retrieve-first.md](../../../references/retrieve-first.md)).
- **Unknowns ledger:** `question`, `why it matters`, `domain`, `status` (`open|investigating|blocked|contradicted|resolved`), `probe`, `evidence for/against`.

## 4. Output & Observer/Implementer Split

End with the recovered map, unknowns ledger, and hand-off summary (`observation mode`, `authority basis`, `coverage limits`). For authorized rebuilds, the observer session writes only a spec; a clean-context implementer session never operates the target.
