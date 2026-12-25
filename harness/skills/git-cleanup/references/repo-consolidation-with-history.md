# Multi-Repo History Consolidation, Bloat Firewall & Restore Proof

Plan and verify consolidating multiple source repositories into subdirectories without secret leaks or large-binary history bloat.

## 5-Stage Consolidation Gate (`tool.py git-consolidate-plan`)

1. **Mirror-Clone:** Clone each source with `--mirror` so source branches/tags remain untouched until verified.
2. **Full-History Secret Scan:** Scan all history/trees for credentials, PEM blocks, and `runtime.client_name_scrub` denylist hits.
3. **Pre-Rewrite Binary Bloat Quarantine (`> 1 MiB`):** Scan `git rev-list --objects --all` + `git cat-file --batch-check`. Quarantine blobs exceeding `--max-blob-bytes` (`1048576` B) to GitHub Releases or Git LFS BEFORE `git filter-repo --to-subdirectory-filter`.
4. **Issues & PR Archive:** Archive metadata/comments into `issues-archive/<repo>/issues.json`.
5. **Verified Restore Proof & Human Token:** Verify remote fetch/list matches expected refs and require an explicit `--confirm-token` human guard token before retiring sources.

## Single-repo brain import
- Backup (`git bundle create --all` + `SHA256SUMS.txt` + scratch restore), rewrite (`--to-subdirectory-filter`), merge on `ChaosEngine/` PR (`merge-base --is-ancestor`), verify 0-mismatch blob manifest, repoint refs; migrating agent never deletes source.
