# Kanban board, pull rule, and Definition of Done

Detailed rules for [kanban](../SKILL.md).

## Board JSON & WIP

One JSON board in session state (never tracked): `{"wip": {"doing": 1, "review": 2}, "cards": [{"id": "T1", "title": "...", "column": "ready", "acceptance": ["..."], "proof": "...", "evidence": null, "pr": null}]}`.

- `ready`: acceptance criteria + proof command.
- `doing`: WIP **1 writer**/stream (cross-stream fan-out capped at 4 file-disjoint implementers, 3 on constrained hosts; [execution workflows](../../../references/execution-workflows.md)).
- `review`: WIP **2**. Open-PR advisory defaults to review WIP × 1 stream unless `hooks/open-pr-advisory.json` sets `streams`.

## Pull rule & Definition of Done

Drain right to left (`review`/open PRs with auto-merge off -> `doing` -> red default branch) before pulling `ready` when `review` has capacity (CI wait = idle). Group related cards into minimal safe PRs, land dependencies in order, merge base once before final push, and close superseded PRs immediately when opening a mega PR.

1. Acceptance criteria met + proof attached; new tests red first, then green.
2. Required checks green after one blocking wait/push (`gh pr checks --watch --fail-fast` or `gh run watch`; retry once, stop and report; never re-verify passed checks).
3. Every finding and static-analysis/code-quality thread resolved before merge/handoff (pending check ≠ success); clean worktree and reload harness after CE merges.
4. **Findings policy:** every finding ends **fixed** in current delivery or **filed** as an issue (outside scope and non-critical/blocker/high); list all in final report.
5. **Waste checklist:** drop partial work, extra process, extra features, task switching, waiting, contextless handoffs, and downstream defects before each pull.
