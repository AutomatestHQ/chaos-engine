# Test design

One card for choosing a technique. Each check may carry `technique` plus `partition` or `boundary`. An input-bearing criterion still needs one invalid partition or one boundary check (`missing-negative-check` in `runtime/sdlc_flows.py`).

## Equivalence partitioning
Use when many inputs behave the same; one representative stands for the class. Valid class: a supported currency code. Invalid class: an empty code. One check per class.

## Boundary value analysis
Use when behavior changes at a limit (length, count, range, capacity). Check minimum, just below minimum, and just above maximum. Tag `boundary`; a missing edge is `missing-negative-check` when the criterion takes input.

## Decision table
Use when two or more conditions combine and each combination changes the result. Conditions are columns; each rule is a row. Include one impossible or rejected row with its action; leave no pair implicit.

## State transition
Use when outcome depends on current state plus event. Name states and event; cover one legal transition and one illegal event from that state. Record starting state; a table is enough.

## Pairwise
Use when many factors exist and faults come from pairs. Pick factors and levels, cover each pair once (no full cartesian product), and keep one explicit invalid pair.

## Metamorphic
Use when no single expected value exists, but an input change yields a known output relation (e.g., reversing a reversible op returns the original). Fail if the relation fails; never invent an oracle.

## Scenario
Use when a goal crosses steps and risk is the journey. State actor, first step, and last observable result. One scenario is one path; alternate and error paths are separate scenarios.

## Error guessing
Use after structured techniques for mistakes history shows here. Name the guessed fault and the catching observation. Adds to — never replaces — a partition or boundary check.

## Oracle
A changed test names one oracle: specified, derived, metamorphic, differential, or human. Mobile UI oracles prove viewport geometry (clear of bottom chrome) + tap/navigation outcome rather than raw `enabled`/`isDisplayed` attributes, and fail with `AssertionError` (never `SkipException`) on missing landmarks. Three reruns that disagree are flake (`rerun-to-flake` in `runtime/sdlc_flows.py`). Completion reports keep a requirement, check, and result row.

## Harness suite failure classes
Mega tip splits (#598, #604): one root cause, one fast check. 1) Thin-router content pin — `read_text` on a split router for topic prose (`python3 scripts/ci/check_thin_router.py`, repo-only). 2) Path-constant alias — `NAME = …/execution-workflows.md` then `NAME.read_text()`. 3) Version embed desync — VERSION bump without embed/reference refresh. 4) Snapshot and banner drift. 5) Push before the local subset — thin-router check before first push of a split. Router `is_file`, link-index, and direct `workflows/*.md` reads stay valid.

## Quality gates & A/B changes
- Every quality gate ships with an executable negative (failing-case) test proving it goes red on a known-bad fixture. Never ship constant-True placeholder gates or per-item bypass flags.
- Separate proven **input-limited warnings** (source-input defect infeasible to fix downstream, emitted with upstream feedback) from blocking processing failures; never loosen thresholds to turn red green.
- Compare only two options per A/B round (successive head-to-head rounds for 3+ candidates); replace a verified dependency only after a passing A/B test.

## Investigation
A failing test flags an area for investigation. It does not change desired, agreed product behavior. If the failure is the desirable behavior showing up, fix or change the test — never strip agreed product behavior so an older assertion goes green.

## Records
[test-plan.md](workflows/12-windows-mobile-start.md#test-plan), [completion-report.md](workflows/12-windows-mobile-start.md#completion-report), [incident-report.md](workflows/12-windows-mobile-start.md#incident-report).
