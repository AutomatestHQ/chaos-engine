---
name: git-cleanup
description: "Clean dirty worktrees or stray branches (ask first)."
permissions:
  - bash
  - read
  - write
---

# Git cleanup

One checkout on the configured default branch. `HEAD` equals that remote tip. `git status` is clean.

## When

The worktree is dirty, or another local branch or linked worktree exists.

Attended: ask first, and explain this procedure before changing anything.
Unattended: default to task scope; run unattended repository-scope cleanup only when the owner already authorized repository-scope cleanup.

## Procedure

Name the configured default branch from the remote HEAD or the selected profile. Do not hardcode a repository branch name. This is the repository-scope recipe in cleanup-scopes. Do not fork a second policy.

1. Fetch and prune the configured upstream. Inventory dirty and untracked paths, extra local branches, linked worktrees, locks, and unique commits before mutation.
2. Classify each dirty or untracked path as land (commit, push, pull request, merge), delete, or gitignore. Halt on a locked or concurrently owned worktree.
3. Check out the configured default branch in the primary checkout and fast-forward it so `HEAD` equals the remote tip and `git status` is clean.
4. Remove extra linked worktrees only after that classification, and only when they are clean, unlocked, and not concurrently owned. Then remove a recreated local branch only when `git branch -r --contains` shows that exact tip on an origin ref. Also remove extra local branches that are fully merged into the remote tip, or whose unique commits were explicitly authorized for discard.
5. Check out the configured default branch and fast-forward it. Write the verification transcript in the same process, after that fast-forward. Do not check out another branch afterward.

## Post-merge session close

- **Remote-first PR routing (#881):** before running `gh pr create` or `gh pr merge`, inspect `git remote get-url origin` (e.g., Azure DevOps `dev.azure.com` vs GitHub) and check repo-local PR helpers first; do not assume GitHub or invoke `gh` against non-GitHub remotes.
- On `merge_queue` base branches, never pass `-d` / `--delete-branch` to `gh pr merge` (enqueue without `--delete-branch` and clean up after merge). When a session ends with a merged PR, removing temporary worktrees and local branches created for that delivery (`git worktree remove <path>` and `git branch -d <branch>` after verifying `git branch --merged origin/<default>`) is mandatory and pre-authorized without pausing for delete confirmation. Strict boundaries: never delete worktrees or branches created by other sessions, never use `git branch -D` on unmerged commits, and never touch dirty user files in the primary checkout.

## Done

One checkout, only the configured default branch, `HEAD` equals that remote tip, and `git status` is clean.

## Limits

Multi-repo consolidation with binary bloat & secret preflight: [repo-consolidation-with-history.md](references/repo-consolidation-with-history.md). Worktree approvals & VMs: [worktree-approval-and-vm-isolation.md](references/worktree-approval-and-vm-isolation.md).

Do not stash. Do not `reset --hard`. Do not force-push. Do not use `--force-with-lease`. Do not delete remote branches. Do not rewrite remote history. Do not discard unique commits without explicit authorization. Do not commit generated plugin directories. The pre-rebase guard exits `2`, prints only the offending path list on stderr (never printing file contents), and refuses deleting `.gitignore` or adding `secrets.properties`, `login.json`, `*.apk`, `*.ipa`, or `*.aab`. Under `fetch-depth: 0` + gitleaks, if a pushed commit poisoned remote branch history with a secret, rotate the secret first, then get explicit owner approval before force-pushing rewritten history or deleting the poisoned remote branch and reopening from a clean branch.
