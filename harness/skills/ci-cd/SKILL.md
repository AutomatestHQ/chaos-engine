---
name: ci-cd
description: "Use when auditing, designing, or speeding up CI/CD & PR waits."
license: MIT
---

# CI/CD tiers and PR merge time

Fix loop first, then slowest leg. [Playbook](references/ci-cd-playbook.md); [GHA](references/github-actions-workflows.md); [Triage](references/pr-ci-triage.md); [Quotas](references/ci-triage-and-runner-quotas.md); [Deps](references/release-and-dependency-hygiene.md); [Flags](references/feature-flags-and-migrations.md); [Local hub](references/local-ci-scheduler-hub.md).

## Decide

| Question | Move |
| --- | --- |
| Gate p90 >10m or open-to-merge median >15m | Measure; move slowest leg off PR tier |
| Leg >5m, no PR-only regression in ~20–30 runs, main runs it | Push-to-main or nightly |
| Quality layer looks unused | Keep unless repeated evidence of waste |
| Post-merge leg red | Roll forward. One tracker. Never auto-revert |
| Release publishes | Hard gate before publish. `continue-on-error` only after |
| Privileged workflow | `pull_request_target`/`workflow_run` never check out PR code |

## Tiers

| Tier | Runs | Rule |
| --- | --- | --- |
| PR | path-filtered build, unit, lint, required governance | only what must block |
| Push to main | same filters, never cancelled, plus slow OS/E2E | tracker on red, auto-close on green |
| Nightly | full cross-OS, live, security, EAP | tracker, no `Closes` |
| Release | full verify | never weakened |

## Iron rules

- Measure first: p50, p90, max, open-to-merge median.
- Checks may move, not drop (keep ≥ coverage).
- New gate: one real pass and one real fail.
- Never move/loosen a gate without its log.
- Advisory gate-relaxation leads (`GATE-SUPPRESS`, `GATE-CI`, `GATE-VALUE`, `GATE-SNAPSHOT`, `GATE-ENV-SNIFF`, `GATE-SKIPCI`) run in pre-done; waive intentional changes with `gate-justified: <reason>`.
- **2-tier fast-loop:** Tier-1 `<30s` (targeted module + edited `test_*.py`; `-Djacoco.skip=true` on CLI, keep `@{argLine}` in `pom.xml`; no inner coverage/clean/upstream/serial matrix); Tier-2 runs `#600` splits or CI suites.
- Skill/ref edit: `overlay_pre_push.py --skill-doc`; one command owner.
- Topic split (#600): run `python -m pytest -q -p no:cacheprovider -n auto tests` or workflow-pin suite pre-push (cmd + exit code). Installer-contract green != Harness; skip `watch_pr_checks.py` on mass-fail; offline: `blocking: unverifiable` + cmd.
- One PR at a time; babysit to merged (`mergeQueueEntry`, not `autoMergeRequest`).
- PR wait: event-wake (`watch_pr_checks.py --wake-file`), `--adaptive`, or `--interval` ≥15s; must not poll CI.
- Required checks: concurrency group `github.run_id`, `cancel-in-progress: false`.
- Empty cancelled `installer-contract` = reclaim: rerun once; repeat = runner fault.
- Pin actions to full commit SHA. Floor: `permissions: contents: read`.
- Checked action docs: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax.md, https://docs.github.com/en/actions/reference/security/secure-use.md, https://docs.github.com/en/actions/tutorials/store-and-share-data.md, https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations.md, and https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/find-and-customize-actions.md.

## Report

Before/after p50/p90 wait, open-to-merge median, PRs merged, admin items.
