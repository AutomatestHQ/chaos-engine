# Recovery Evidence & Unknowns

Use when analyzing a legacy system, undocumented service, or authorized target without trustworthy docs. Separate facts, inferences, and unknowns per DP3 in [ethical-conduct.md](../../../references/ethical-conduct.md) and EC1 in [router-contract.md](../../../references/router-contract.md).

## 1. Start Block (Required Before Inspection)

Record at the top of the recovery note:
- **Target:** repo, binary, package, or URL.
- **Authority basis:** `owned` | `licensed` | `written permission` (stop and run [owner-consult](../../owner-consult/SKILL.md) if unstated; see consent table in [ethical-conduct.md](../../../references/ethical-conduct.md)).
- **Observation mode:** `read-only` (source/artifacts) | `controlled-run` (synthetic inputs we generate) | `instrumented` (explicit owner approval required).
- **Allowed outputs:** map, unknowns ledger, behavior spec, or tests.

## 2. Claim Labels & Negative Results

Every claim line must carry a label, source/how obtained, and coverage scope (an unsourced claim is a hypothesis):
- `observed` — directly read at `file:line` or measured from a captured run.
- `derived` — computed deterministically from `observed` facts.
- `inferred` — judgment about intent, naming, or unexecuted paths.

**Negative results:** Name exact patterns, directories, and share covered; "no caller found" is only a lead until search scope and coverage are stated (see coverage honesty in [change-review-method.md](../../engineering-craft/references/change-review-method.md)).

## 3. Feature Trace, Constants & Unknowns Ledger

- **Feature trace order:** `trigger` -> `entry point` -> `data touched` -> `boundary crossed` -> `visible result`.
- **Constants & business rules:** record `name`, `value`, `unit`, `where found`, and `observed | estimated`.
- **Predict, then verify:** write the expected result before running any probe (`tool.py reflection receipt`, [retrieve-first.md](../../../references/retrieve-first.md)).
- **Unknowns ledger columns:** `question`, `why it matters`, `domain`, `status` (`open`, `investigating`, `blocked`, `contradicted`, `resolved`), `probe` (test/command to settle it), `evidence for`, `evidence against`.

## 4. Output & Observer/Implementer Barrier

End with the recovered map, unknowns ledger, and hand-off summary stating `observation mode`, `authority basis`, and `coverage limits`.

**Authorized rebuilds (observer / implementer split):** the session operating or observing the target writes only a behavior specification; a separate clean-context session writing code never operates the target. Declaring a mode is a process rule, not OS containment—keep the barrier by session separation.
