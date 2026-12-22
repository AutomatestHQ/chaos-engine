---
description: Use when a hop, retry, or duplicate tool does not change the next decision and should be dropped.
---

# Eliminate waste

Permanent. Learned 2026-09-09. Token optimization is the objective. The method is Kanban: eliminate waste.

Waste is any token, retry, duplicate tool, proxy hop, or retry-the-same-search that does not change the next decision.

## Do

- One store, one bounded retrieve, then act.
- One owned path. No second MCP for the same job. See [prefer CLI over MCP](prefer-cli-over-mcp.md).
- Drop work that does not change the delivery. Do not re-implement a removed path.
- Keep the original issue intent and details. Ignore only the part that is waste (a traffic proxy). Do not rewrite the rest into a new program.
- Prefer a smaller diff that removes a hop over a larger diff that adds a wrapper.

## Do not

- Never install a traffic proxy. See [no-proxy](no-proxy.md).
- Do not enforce a proxy as install health.
- Do not duplicate Caveman bodies into host guidance.
- Do not spend a second research pass when the first receipt already names the next edit.
- Do not run two adversarial reviews of one change in parallel. The second starts after the first review's findings are developed, tested, and accepted. Parallel reviews duplicate findings.
- Do not poll `gh pr checks` and a monitor in the same turn. One watch is the status channel. Fetch installer logs once, only when a job is RED.
- A retrieve denial is not a shell dump.
- Re-running a green contract test is not a way to wait on CI.
- Do not paste a raw check rollup into context. Read the `watch_pr_checks.py --digest` line ([CI status economy](execution-workflows.md#ci-status-economy)).
- One status channel per PR: a live watch lease silences scheduled status routines and parent re-narration.
- Do not block a model turn on CI. Arm `watch_pr_checks.py` and end the turn. A goal sentence that says "wait until the watcher reports" is that watch, not a foreground sleep.
- Do not re-read product source from a primary checkout that is behind the fetched default branch. Read the feature worktree.
- Do not print a full workflow selector. A class-selection check prints a match count.
- A fresh triage receipt skips a repeat. `python3 scripts/agents/nightly_triage_receipt.py` (repo-only).
- Offline coverage that only extends one already-selected test class ships as one pull request until that class diff exceeds 400 lines or the local class run exceeds 2 minutes. Further cases stay one unpushed commit while that pull request is open.
- Do not push one tip per micro-fix. Run [tip-churn preflight](workflows/10-pr-scope-check-h-pr-scope.md#tip-churn-preflight-batch-micro-fixes) first.

Checked-in memory: `.memory/memory/constraints/token-optimization-is-eliminate-waste.md`.

## Named assertion fix

When the specification already names the file, the method, and the
assertion that must fail when a specific line is deleted, edit that
assertion and run that test. Do not rediscover the repository first.
A dispatch for a named assertion fix must include the file path and
the test command. Stop when that test is red for the deletion and
green for the fix. Hundreds of tool calls with a clean worktree
against a precise spec is a miss (Yagni; small CLs).

## Mega-PR orchestrator

Learned on the 2026-11-29 issue 435 delivery. The goal counter was
1,531,823 tokens at 2h17m and 1,949,301 at 3h33m. Seven compaction
checkpoints reloaded the plan and the tool record. That reload was
the largest spend. There is no per-cause token bill beyond those
counters.

- Keep the root transcript to decisions, paths, and exit codes. Do not paste writer transcripts, full diffs, or a green log back into the orchestrator.
- Regenerate `references/harness-map.md`, the catalogs, and the inventory in the same turn as the edit that changes them. Run the freshness test, then one full pytest. A second full suite is only for a new red test.
- Before the first push, run the CI markdown link walk and the repo-only `python3 scripts/ci/docs_drift.py --links`. The installed-overlay scanner skips `docs/`, so a deleted guide link can stay green locally and fail `Offline structure and syntax checks`.
- After deleting a test, every module named in `evals/harness-suite/manifest.json` must still exist and execute the harness.
- Run the tracked-size check after each edit that adds bytes. The cap is 12 MiB plus 128 KiB (`12 * 1024 * 1024 + 128 * 1024`). origin/main had 2072 bytes of slack under the old 12 MiB cap, and the release-label plus ceremony modules did not fit.
- Run git and pytest from the feature worktree. The dirty main checkout is not the branch.
