# Worktree Approvals, VM Isolation, and Pruning

1. **Approvals:** Set `worktree_inherits_main_approvals = false`; isolate untrusted branches in `--sandbox strict` or a VM.
2. **Worktrees vs. VMs:** Worktrees for 2-4 disjoint slices; VMs + merge queue when sharing ports/DBs/files. Prune retired worktrees via `git worktree list`.
