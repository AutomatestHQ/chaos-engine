---
name: ci-cd
description: "Audit, design, or speed up CI/CD workflows & PR waits."
license: MIT
---

# CI/CD tiers and PR merge time

Fix loop, then slowest leg. [Playbook](references/ci-cd-playbook.md); [GHA](references/github-actions-workflows.md); [Triage & #946 live pre-flight](references/pr-ci-triage.md); [Quotas](references/ci-triage-and-runner-quotas.md); [Deps](references/release-and-dependency-hygiene.md); [Flags](references/feature-flags-and-migrations.md); [Local hub](references/local-ci-scheduler-hub.md); [Heal-CI](references/heal-ci.md); [PR delivery](references/pr-delivery-workflow.md).

## Decide

| Question | Move |
| --- | --- |
| Gate p90 >10m or open->merge >15m | Measure; move slowest leg off PR tier |
| Leg >5m, 0 PR-only breaks (~20-30 runs), main runs it | Push-to-main/nightly |
| Unused layer | Keep unless repeated waste |
| Post-merge red | Roll forward. One tracker. Never auto-revert |
| Release publish | Hard gate before; `continue-on-error` only after |
| Privileged workflow | `pull_request_target`/`workflow_run` never check out PR code |

## Tiers

| Tier | Runs | Rule |
| --- | --- | --- |
| PR | path-filtered build, unit, lint, governance | blockers only |
| Push main | same filters, never cancelled, slow OS/E2E | 1 tracker, auto-close |
| Nightly | full cross-OS, live, security, EAP | tracker, no `Closes` |
| Release | full verify | never weakened |

## Iron rules

- Measure first: p50/p90/max, open->merge median. Move, never drop checks; new gate: real pass+fail.
- Never drop/loosen a gate without log; advisory `GATE-*` (`gate-justified: <reason>`).
- **2-tier:** T1 `<30s` (target+`test_*.py`; `-Djacoco.skip=true`, keep `@{argLine}`; no coverage/clean/upstream/serial); T2: `#600`/CI.
- Skill/ref: `overlay_pre_push.py --skill-doc`; one cmd owner.
- Split (#600): `python -m pytest -q -p no:cacheprovider -n auto tests` or workflow-pin suite pre-push (cmd + exit code). Installer-contract green != Harness; skip `watch_pr_checks.py` on mass-fail; offline: `blocking: unverifiable`.
- Remote PR (#881): `git remote get-url origin` (`dev.azure.com` vs GitHub) + repo-local PR helpers before `gh pr create`.
- One PR; babysit (`mergeQueueEntry`, not `autoMergeRequest`).
- Wait: `watch_pr_checks.py --wake-file`, `--adaptive`, or `--interval` ≥15s; must not poll CI.
- Required: `github.run_id`, `cancel-in-progress: false`.
- Empty cancelled `installer-contract` = reclaim: rerun once. Optional `macos-*`: [triage §6](references/pr-ci-triage.md#6-non-blocking-optional-macos--runner-starvation).
- Org/repo rename: full `gh workflow run` (`rerun --failed` skips Codecov).
- Pin actions to SHA; `permissions: contents: read`.
- Action docs: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax.md, https://docs.github.com/en/actions/reference/security/secure-use.md, https://docs.github.com/en/actions/tutorials/store-and-share-data.md, https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations.md, and https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/find-and-customize-actions.md.

## Report

Before/after p50/p90 wait, merge median, PRs, admin.
