# Multi-Repo History Consolidation, Bloat Firewall & Restore Proof

Plan and verify consolidating multiple source repositories into subdirectories without secret leaks or large-binary history bloat.

## 5-Stage Consolidation Gate (`tool.py git-consolidate-plan`)

1. **Mirror-Clone:** Clone each source with `--mirror` so source branches/tags remain untouched until verified.
2. **Full-History Secret Scan:** Scan all history/trees for credentials, PEM blocks, and `runtime.client_name_scrub` denylist hits.
3. **Pre-Rewrite Binary Bloat Quarantine (`> 1 MiB`):** Scan `git rev-list --objects --all` + `git cat-file --batch-check`. Quarantine blobs exceeding `--max-blob-bytes` (`1048576` B) to GitHub Releases or Git LFS BEFORE `git filter-repo --to-subdirectory-filter`.
4. **Issues & PR Archive:** Archive metadata/comments into `issues-archive/<repo>/issues.json`.
5. **Verified Restore Proof & Human Token:** Verify remote fetch/list matches expected refs and require an explicit `--confirm-token` human guard token before retiring sources.


## Single-Repo Import Into An Existing Brain

- **Verified backup first:** a `git bundle create --all`, the mirror clone, and an export of issues, PRs, comments, and releases, all in a dated backup folder with `SHA256SUMS.txt`. Verify the bundle and restore it once into a scratch clone.
- **Rewrite and merge:** `git filter-repo --to-subdirectory-filter <folder>` on a fresh mirror, merged with `--allow-unrelated-histories` on a `ChaosEngine/` branch by pull request. Prove unmerged branches are included with `git merge-base --is-ancestor`.
- **File-by-file manifest:** one table of every tracked file (old path, new path, status, blob id) plus untracked local files beside the checkout (migrated or dropped, with the reason). Totals must show 0 unmapped and 0 mismatches; compare blob ids or sha256, not only names.
- **Who deletes:** the migrating agent never deletes the source repo. The owner checks the manifest against the PR, merges, takes its own mirror backup, and deletes the old repo only with a delete-guard code the human owner pastes.
- **Repoint references:** update profile, playbook links, and README rows to the new location in the same PR or right after the merge.
