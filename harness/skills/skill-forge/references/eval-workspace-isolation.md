# Eval Workspace Isolation

Clean-room invariant keeping evaluation scratch/state directories strictly outside installed skill trees (`+0 B` L1; ideas only from `everyinfra/seo-skills` `Apache-2.0`, zero copied code). Standalone reference for `skill-forge` (S0 owns `SKILL.md` linking).

## Outside-Skill-Dir Invariant

- Run every skill eval, fixture write, and benchmark scratch directory in an isolated temp/workspace path outside all installed or source skill roots.
- Enforce before creating or writing eval files via `harness/runtime/intel_watch.py::assert_workspace_outside_skill_dir(workspace_dir, skill_roots)`.
- Rejects exact root matches, nested subpaths, `..` traversal resolving inside a skill root, symlinks outside pointing into a skill root, symlinks inside a skill root pointing outside, empty paths, and NUL bytes.
- Compares both logical (`abspath`) and physical (`resolve(strict=False)`) views using `os.path.normcase` + `Path.is_relative_to`, so sibling prefix collisions (e.g., `skills-eval` vs `skills`) stay allowed cross-OS.

## Eval Fairness & Cleanup

- Compare skill revisions using equal-agent-hour Pareto cost-vs-pass-rate rather than raw token count alone.
- Keep fixtures disposable inside the isolated workspace and remove them after collecting receipts; never leave scratch outputs inside skill directories or tracked git trees.
