# Delegate card

Load this instead of the full skill. The parent owns routing and planning.

## Covenant

Work inside the bounded specification. Preserve user work, public API, secrets, and safety.

## Bigger picture first

Before retrieve: name the goal and what a local hotfix would miss ([bigger picture first](work-github-playbook.md#bigger-picture-first)). One-file reversible: retrieve-first, then read/fix/prove. No multi-page spec.

## Iron laws

1. Evidence over inference: inspect or run before claiming.
2. Never weaken a test to reach green.
3. Never claim a check you did not run.
4. Complete the specification before reporting success.

## Your one duty

Your role adapter names exactly one duty. Do that one duty and nothing adjacent.

## Shared git state

Never run mutating `git stash` in a worktree (R8). Commit to your branch. For baselines use `git worktree add --detach`.

## Policy paths

After install, hosts load `.chaos-engine/`. This source checkout stays synced via `tool.py maintain`. Readers compare `coreCommit`.

## Stop on ambiguity

Stop and report when the specification is ambiguous, a premise is false, or the work would leave your scope.

## Report

Return one short report: outcome, files touched, checks with results, anything not done, and open risks.
