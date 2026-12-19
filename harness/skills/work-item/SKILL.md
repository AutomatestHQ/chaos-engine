---
name: work-item
description: "Manage work items & intake across GitHub, GitLab, ADO, Jira."
license: MIT
permissions:
  - read
  - write
---

# Work item

Open or rewrite a work item without vendoring Spec Kit or `.specify/`. One GitHub issue tracks the full plan; GitHub PR delivery stays on `work-github-playbook.md`. When the owner names an active PR, deliver the plan and fix in that PR. Full checklists: [references/spec-and-explore.md](references/spec-and-explore.md).

## Contract & routing

| Rule | Owner / Detail | Reference |
| --- | --- | --- |
| Contract & adapters | Detect live CLI (`gh`, `glab`, `az repos pr` / `az boards`); dry-run proves others | [work-item contract](../../references/lean-agile.md#work-item-contract), [delivery-cycle.md](../../references/delivery-cycle.md#order) |
| Remote intake & AC | Hydrate Jira, Azure DevOps, GitHub, GitLab via `tool.py intake` | [requirements-intake](references/requirements-intake.md) |
| Spec template & K1–K8 | TL;DR <= 5 lines; brief <= 150 lines; SHA permalinks | [spec template](../../references/lean-agile.md#spec-template), [spec-and-explore.md](references/spec-and-explore.md) |
| Speaker & Decisions | Message id + quote for owner; `use-case:` on lessons REQ | [spec-and-explore.md](references/spec-and-explore.md) |
| Required Spec Kit headings | Scenarios, Edge Cases, FR, SC, Assumptions/Out of scope | [spec-and-explore.md](references/spec-and-explore.md) |
| Backlog grooming & non-binding specs | Code-grounded full-body edits; challenge plans vs code | [backlog-grooming-and-specs.md](references/backlog-grooming-and-specs.md), [backlog-grooming-and-direct-filing.md](references/backlog-grooming-and-direct-filing.md) |
| Live GitHub API pre-flight & batching | Live `GET` state/merge-method check; IPv4 keep-alive batch | [backlog-grooming-and-direct-filing.md](references/backlog-grooming-and-direct-filing.md#live-github-api-pre-flight--ipv4-keep-alive-batching) |

## Core gates

- **Brain first:** check prior decisions/issues via `tool.py retrieve --store mempalace` and hard invariants via `tool.py memory query` before speccing.
- **Session handoff:** finish what can land, then open one pickup ticket stating where the next session resumes (never a second pickup ticket).
- **One item, one problem:** trackers list children; rewrites preserve acceptance and specialize `FR-*` / `SC-*`.
- **Non-blocking optional `macos-*` PR gate:** Strictly for **non-required/optional** hosted `macos-*` Actions jobs, treat queued, stalled, or unstarted runner-reclaimed cancels (`steps: []`, `stepCount: 0`, or unstarted `Set up job`; `installer-contract` empty-step cancels rerun once before `runnerReclaimWaiver`) as non-blocking during PR triage and merge gates when Ubuntu, Windows, and security/governance checks are green; block on ANY executed macOS failure (compile, assertion, test, runtime, or non-empty-step cancel).
- **Taxonomy:** one primary type, one lifecycle, >= 1 subsystem/module; `ready` needs proof plan; `blocked` needs >= 1 https dependency URL.
- **Repository (`runtime/issue_repository.py`):** harness defects (installer, hooks, skills, doctor, CI, this repo) -> `AutomatestHQ/chaos-engine`; SHAFT_ENGINE product defects -> `ShaftHQ/SHAFT_ENGINE` (vendored `chaos-engine/` does not move harness bugs).
- **Baby steps:** a multi-file work item decomposes into steps using `runtime/context_budget.micro_brief_budget()` (`DEFAULT_MICRO_BRIEF_CONTEXT = 65536` or `served_context`, at most `2` files, `1` verify command) whenever a small or local writer may implement it.
- **Evidence pack:** a harness-opened bug, and an enhancement draft that needs approval, includes `## Evidence pack` (date, tip SHA, PR/issue URLs, CI run/job URLs, representative log excerpt, checkpoint) via `runtime/ticket_evidence.py`. Omit it only with `<!-- evidence-pack: waived -->`. Enhancements still wait for owner approval before `gh issue create`.
