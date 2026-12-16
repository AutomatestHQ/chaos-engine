# Variant Search After Confirmed Defects

Run after confirming a bug or security finding, before declaring the bug class closed ([postmortem-and-prevention.md](postmortem-and-prevention.md)). Do not stop at edited neighbours checked by [iteration-diff-gap-analysis.md](../../pre-done-self-review/references/iteration-diff-gap-analysis.md).

## 1. Distill the Root Cause

Describe the structural failure pattern independently of the original symbol name:

- Example: "handler takes resource id without checking `caller.tenant_id`", "path join without containment check", or "retry loop lacks deadline propagation".

## 2. Search the Repository

Run targeted searches across sibling modules, handlers, and runtimes:

1. Use Graphify (`tool.py graphify query|affected`) for callers and structurally similar modules.
2. Search with `rg` for the API, helper, sink, or missing guard pattern across routes, workers, adapters, and CLI entrypoints.
3. Query MemPalace (`tool.py retrieve --store mempalace`) for past incidents with the same mechanism.

## 3. Judge Candidates with Quoted Evidence

Classify every hit using quoted `file:line` lines:

- **Variant:** Same missing invariant or unsafe pattern; file or fix alongside the primary bug.
- **Decoy:** Guarded upstream or enforces a different invariant; cite the exact `file:line` of the guard.
- **Inconclusive:** Missing context; verify before clearing.

## 4. Report Coverage & Leave a Lasting Guard

- State every pattern searched, directories covered, and any unscanned areas (never claim "no other variants" without stating search scope).
- Add a regression test covering the bug class and, where practical, a static/lint check so the defect cannot recur silently.
