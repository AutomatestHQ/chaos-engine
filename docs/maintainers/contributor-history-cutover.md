# Contributor History Cutover

1. `python3 scripts/maint/prune_parent_repo_history.py`
2. `python3 scripts/maint/prune_parent_repo_history.py --execute --mirror-dir /tmp/ce-pruned`
3. Verify `check_repo_hygiene.py`, force-push rewritten `main` + delete legacy `0.4.20261115.*` tags with owner waiver, restore branch protection, dispatch `.github/workflows/release-daily.yml`.
4. Pre-cutover `coreCommit` SHAs upgrade via exact SHA equality (`installer/install_parts/02.py`) with non-ancestor notice in `harness/hooks/reflection.py:overlay_origin_drift()`.
