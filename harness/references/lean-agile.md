# Lean and Agile coverage

Short map from principle to the file and the gate. This is not the always-loaded card. The manifesto is not pasted here.

Sources: Mary and Tom Poppendieck, *Lean Software Development* (seven wastes); David J. Anderson, *Kanban*; Masaaki Imai, *Kaizen*; [Principles behind the Agile Manifesto](https://agilemanifesto.org/principles.html).

| Principle | Where it is enforced |
| --- | --- |
| Lean: cut extra work, handoffs, and defects passed on | Waste digests on `tool.py usage` and the handoff receipt (`runtime/session_token_usage.py`, `runtime/handoff_receipt.py`). Numbers only. |
| Kanban: limit work in progress | `runtime/task_ledger.py` `wip_gate`. Default 1 doing item, 1 feature branch or worktree, and 1 open PR per stream. Over the cap denies. |
| Kaizen: stop and fix the recurring cause | `runtime/task_ledger.py` `defect_ratchet`. A repeated defect type blocks the next item until a preventive check id is recorded. |
| Satisfy the customer with working software | `runtime/sdlc_flows.py` `intent_match` and `test_plan_gate`. A note that cannot fail is not a check. |
| Welcome change without a second spec format | `references/spec-template.md` and `skills/work-item/SKILL.md`. One dual-audience document. |
| Deliver in thin slices | Size policy in `references/bot-entry.md` (about 90 changed lines, or `size_waiver`). Group only what still fits that policy. |
| Business and builders share one record | The issue body, not the chat. `references/work-item.md`. |
| Sustainable pace | Session cap in `references/bot-entry.md`. WIP caps above. |
| Technical excellence | `references/test-design.md` and `missing-negative-check`. |
| Simplicity | `references/eliminate-waste.md`. Do not add a tool-call cap the traces do not justify. |
| Reflect | Learning Session after delivery. `skills/self-improve/SKILL.md`. |

## Narrow mega-PR

Group related work only when the group still fits the size policy. The doing, branch, and open-PR caps fail closed. No string in this file or in the always-loaded card lifts them.

## Metric definitions

These fields are digests. They are not transcripts.

| Field | Meaning |
| --- | --- |
| tokenWaste | Tokens spent on repeated tool calls after the first. Count, not the call text. |
| contextWaste | Context tokens loaded minus the tokens the step actually used. |
| reworkWaste | Count of redo events, not a copy of the failed attempt. |
| WIP items | Doing items on the delivery ledger. |
| WIP branches | Feature branches or worktrees still open for the stream. |
| WIP open PRs | Pull requests still open for the stream. |
| prSize | Changed lines on the pull request. |
| cycleTimeSeconds | Seconds from start to done for the item. |
| softwareWastes | Poppendieck's seven, each tagged or waived: partially done work, extra processes, extra features, task switching, waiting, motion, defects. Names only. |
| feedbackReceipt | Id, accepted, and time. Not the feedback text. |
| leadTimeSeconds | Finish time minus create time. |
| blockedTimeSeconds | Seconds the item was blocked. |
| queueTimeSeconds | Start time minus create time. |

Unmeasured fields stay `unmeasured`. A run is not failed for an unmeasured digest.

## Fixture scorecard

Not a measured campaign. No n≥5 live snapshot was run. The numbers below are synthetic and labelled fixture.

| Metric | Value | Label |
| --- | --- | --- |
| tokenWaste | 120 | fixture |
| contextWaste | 400 | fixture |
| reworkWaste | 2 | fixture |
| WIP items | 1 | fixture |
| WIP branches | 1 | fixture |
| open PRs | 4 | fixture; allowed only with the waiver named above |
| prSize | 90 | fixture |
| cycleTimeSeconds | 86400 | fixture |

`session_token_usage.fixture_scorecard` returns the same figures with `source: fixture`.

## Work-item contract

Portable, source-control agnostic ticket contract. Adapters live in
[work-item-adapters.md](lean-agile.md#work-item-adapters). GitHub PR merge and watch stay
in `work-github-playbook.md` and `work-github-planning.md`.

### Required Spec Kit sections

Every opened or rewritten work item body must contain these section names:

| Section | Purpose |
| --- | --- |
| User Scenarios & Testing | Given/When/Then acceptance scenarios and independent tests |
| Edge Cases | Boundaries, fail-closed paths, and non-goals that can bite |
| Functional Requirements | Numbered `FR-*` statements |
| Success Criteria | Numbered `SC-*` measurable outcomes |
| Assumptions or Out of scope | At least one of these headings |

Adopter templates may keep their own headings (Describe the Bug, Problem
Statement, and so on). Spec Kit sections are additive.

Hygiene rewrites must specialize User Story / `FR-*` / `SC-*` from the issue's
own acceptance via `rewrite_body_spec_kit` in AutomatestHQ/shaft. That module
is not in this repository. Do not stamp `Deliver the stated acceptance` (or
identical FR/SC boilerplate) onto unrelated issues. Trackers may keep a
campaign-level story. Closed issues need no rewrite.

### Dual-audience spec

One document, two layers. The top is a human TL;DR of at most 5 lines. The
lower half is an agent brief of at most 150 lines, in this order: inspect and
confirm, fix per defect, verify, finalize. Use
[spec-template.md](lean-agile.md#spec-template). Do not replace the spec with a bare prompt.

Evidence is inventoried before any cause. Each cause is labelled `hypothesis`
or `confirmed: <SHA permalink or repro>`. A bare `file:line` is not a permalink.
Verify maps 1:1 to every D-item and every SC-* item, and no verify line is
orphaned. Name existing gates, interrupt and cleanup, environment cases, and
one regression proof per defect. Research detail is linked from
`docs/research/<date>-<slug>/`, not copied into the brief.

### Clarification

Ask at most five questions, and only when the answer would change architecture,
data, tests, or acceptance. Zero questions is the right count when the item is
already decision-ready. Prefer a recommended option and a short choice. Write
each resolved answer into the work item and remove any `NEEDS CLARIFICATION`
marker. The chat is not the only record. If the owner skips clarification for
a spike, say so on the issue. Do not ask what a source file can answer.

### Requirements quality

- Each success criterion is measurable and technology-agnostic.
- Each story is independently testable and specific to this issue.
- A vague unmeasured adjective is not the only acceptance.
- Do not stamp `Deliver the stated acceptance` across unrelated issues.

### Taxonomy rules

- Exactly one primary type.
- Exactly one lifecycle label.
- At least one proven subsystem or module label.
- Multiple modules require explicit `cross-cutting`.
- Ready requires a proof plan.
- Blocked requires https dependency links that adapters accept.
- Missing taxonomy fails closed with a named reason.

### Dependency URLs

Blocked dependency links must be https. Accepted shapes:

- GitHub issue URLs on `github.com` ending at `issues/N`
- GitLab issue URLs on `gitlab.com` (or self-hosted) ending at `issues/N`
- Azure Boards work-item URLs on `dev.azure.com` or `visualstudio.com` ending at a numeric work-item id

Reject `javascript:`, non-https schemes, and unknown hosts/shapes.

### Filing behavior

Validate before create. Confirmation digests bind repository and full content.
Choose the repository with `runtime/issue_repository.choose_issue_repository`
before create. A harness defect goes to `AutomatestHQ/chaos-engine`. A
SHAFT_ENGINE product defect goes to `AutomatestHQ/shaft`. A destination
clause does not override the product that is broken. Both products, or
neither, fails closed so the caller splits the issue.
Idempotency markers prevent duplicate creates on retry. One work item owns one
problem; related items link, they do not merge into a receipt.

## Work-item adapters

Adapters only. The [work-item contract](lean-agile.md#work-item-contract) stays SCM-agnostic.
Select the adapter from the detected CLI; never assume a provider.

### GitHub (`gh`) — live CLI

Only live create/search/edit path in this repository today.

| Action | Command shape |
| --- | --- |
| List/search | `gh issue list --repo OWNER/REPO --state STATE --search QUERY --limit 1000 --json url` |
| Create | `gh issue create --repo OWNER/REPO --title TITLE --body BODY --label LABELS` |
| Edit labels | `gh issue edit N --repo OWNER/REPO --add-label L --remove-label L` |
| View | `gh issue view N --repo OWNER/REPO --json labels,comments` |

URL shape: `https://github.com/OWNER/REPO/issues/N`

### GitLab (`glab`) — documented / fake-runner

| Action | Command shape |
| --- | --- |
| Create | `glab issue create --repo GROUP/PROJ --title TITLE --description BODY --label LABELS` |

Builder: `scripts.agents.issue_filing.build_glab_issue_create_argv`.
URL shape: `https://gitlab.com/GROUP/PROJ` issue pages ending at `issues/N`.

Live GitLab network calls are out of scope; tests use fake runners only.

### Azure Boards (`az boards`) — documented / fake-runner

| Action | Command shape |
| --- | --- |
| Create | `az boards work-item create --organization ORG_URL --project PROJECT --title TITLE --type Issue --description BODY` |

Builder: `scripts.agents.issue_filing.build_az_boards_create_argv`.
URL shape: `https://dev.azure.com/ORG/PROJECT` or `ORG.visualstudio.com` work-item edit pages ending at a numeric id.

Live Azure network calls are out of scope; tests use fake runners only.

### Selection

1. Prefer the CLI already authenticated for the adopter repo.
2. Keep GitHub as the only live path until another CLI is wired end-to-end.
3. Still accept non-GitHub https dependency URLs for blocked items.

## Spec Template

<!-- chaos-engine:agentic -->
Parent / related / duplicates checked: #…
retrieve: …

Length budget: TL;DR is at most 5 lines. The agent brief is at most 150 lines.
Research detail goes in `docs/research/<date>-<slug>/` and is linked, not pasted.

### TL;DR

Problem, why it matters, and what done looks like. Five lines or fewer.

### Evidence

Verbatim quotes in code blocks, counts versus the total the screen states, captures, and SHA permalinks. No bare `file:line`.

### Defect inventory

| Id | Observed | Expected | Cause |
| --- | --- | --- | --- |
| D1 | | | hypothesis, or `confirmed: <permalink or repro>` |

List every observable defect before any cause. For visual or terminal output, record each inventory item as found or checked-clean: row count versus the stated total, exact text, duplicates, cursor, alignment, proportions, truncation and leftover rows. Non-visual work skips that checklist with one line. A small reversible typo may keep only the TL;DR and Verify.

### Agent brief

#### Goal and role

#### Context

Only what a fresh agent cannot find in one search.

#### File scope

Confirmed files only. Anything else is a stop-and-ask.

#### Steps

1. Inspect and confirm each cause in code.
2. Fix per D-item. State the invariant; a mechanism is a suggestion until confirmed.
3. Verify.
4. Finalize.

#### Constraints and non-goals

Assumptions or Out of scope. Name existing tests, linters, and static checks. Name exit, error, and interrupt cleanup when the change holds terminal, file, or process state. Cover non-TTY, `NO_COLOR`, `LANG=C`, narrow and wide terminals, and resize, or mark them out of scope. Windows parity is covered or out of scope.

#### Stop and ask when

The file scope is unconfirmed, a cause is still a hypothesis you would have to treat as fact, or the change would overwrite a human-edited test the owner did not name.

#### Report back

Per D-item status, commands run, and evidence links.

### User Scenarios & Testing

Given / When / Then, one independent test per scenario.

### Edge Cases

Boundaries, fail-closed paths, and the non-visual or trivial-tier notes above.

### Functional Requirements

- FR-1: …

### Success Criteria

- SC-1: …

### Assumptions or Out of scope

The agent brief's constraints and non-goals are this section. Do not restate them.

### Verify

One line per D-item and one line per SC-* item. No orphan line.

- [ ] D1: …
- [ ] SC-1: …

### Definition of done

- [ ] Finalization: move research docs to `main` under `docs/research/<date>-<slug>/`, update links, and delete temporary branches by name and tip SHA.
