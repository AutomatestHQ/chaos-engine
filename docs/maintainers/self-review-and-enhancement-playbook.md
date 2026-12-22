# ChaosEngine Self-Review & Enhancement Playbook

Origin-only maintainer runbook (`installer.is_origin_only() == True`). Excluded from portable adopter bundles.

## 8 Deterministic Repository Invariants

Enforced by `scripts/maint/harness_self_review.py` (`--strict --json`):

1. **`workflow_sha_pins` (`audit_workflow_sha_pins`):** Every external `uses:` target across `.github/workflows/*.yml` and `.github/actions/*/action.yml` must pin an immutable 40-character commit SHA (`@<40-hex>`).
2. **`skill_entrypoints_and_links` (`audit_skill_entrypoints_and_links`):** Every directory under `harness/skills/*` and `addons/*` must ship a `SKILL.md` entrypoint, have zero broken relative Markdown links, and keep 100% of `references/**/*.md` reachable within `<= 2` hops of its parent `SKILL.md`.
3. **`skill_scripts_discoverability` (`audit_skill_scripts_discoverability`):** Every non-`__init__.py` top-level `scripts/*.py` under `harness/skills/*` and `addons/*` must be referenced by filename or stem in its parent skill's `*.md` corpus.
4. **`shard_timings_compactness` (`audit_shard_timings_compactness`):** `scripts/ci/shard_timings.json` must remain `<= 25,600 B` (`<= 25.6 KiB`) with `<= 2`-decimal numeric durations (`>= 1.0s` suites rounded to `0.1s`).
5. **`user_scope_config_paths` (`audit_user_scope_config_paths`):** User-scoped config files (`perspectives.py` `advisory-panel.json`, `extract_voice_card.py` voice cards) must default under `runtime.user_paths.config_dir()` rather than writing `.chaos-engine-user` directly inside consumer repositories.
6. **`attribution_and_credits_resilience` (`audit_attribution_and_credits_resilience`):** `harness/runtime/credits.py` must use `issueOrPullRequest` GraphQL unions + `fetch_bulk_issues_and_comments` (`BULK_ISSUE_THRESHOLD`), and `scripts/maint/prune_parent_repo_history.py` must expose `--rewrite-attribution` with `parse_mailmap` and `normalize_git_identity`.
7. **`installer_resilience_and_pipe_hints` (`audit_installer_resilience_and_pipe_hints`):** `hosts_parts/00.py` (`retrieval_runtime_status`) must self-heal `TimeoutExpired` via lock-sweep + `_fast_inprocess_memory_check`, `bootstrap_parts/02.py` (`final_install_doctor`) must catch `subprocess.SubprocessError`, `setup_optimizer.py` must resolve MemPalace via `resolve_palace(project)`, and `bootstrap_parts/06.py` must capture `run_pack_post_install` quietly and emit copy-pasteable `bash -s -- --migrate-to-user` pipe hints.
8. **`portable_privacy` (`audit_portable_privacy`):** `skill_sync.audit_privacy_and_policy` across `harness/skills` and `addons` must report `0` `forbiddenTokens` / machine-path / PII violations.

## Pre-PR Validation Runbook

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/maint/harness_self_review.py --strict --json
PYTHONDONTWRITEBYTECODE=1 python3 -B harness/runtime/harness_index.py --check
PYTHONDONTWRITEBYTECODE=1 python3 -B .chaos-engine/tool.py skill-sync --verify-privacy
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/ci/check_undefined_names.py
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/ci/check_repo_hygiene.py
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/ci/build_bootstrap.py --check
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/ci/sync_ce_ui.py --check
```
