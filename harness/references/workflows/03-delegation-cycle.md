## Delegation cycle

Peer agents share one instruction file. Chat carries a path and "read and execute", not the essay. This is the file-pointer cycle. In-process subagent dispatch stays in the existing delegation notes.

Enforced by [`status_board.py`](../../rules/status_board.py) (`evaluate_status_board`, `evaluate_run_state`) and [`delegation_cycle.py`](../../rules/delegation_cycle.py) (`evaluate_delegation_cycle`).

### Shared file

The router writes one shared instruction file from the human's words plus refinements. Every peer reads that file. Peer messages name the path. Two peers reading it see the same phases, templates, and pause rules.

### Status

An explicit status request always triggers a fresh poll of every registered agent. Cached reports do not build the board. Missing agents are `unknown`, not omitted. The board uses four tables: in progress (including token-interrupted work), planned (including frozen items), blocked (only after a this-turn live check), and done. Every row has an owner, a link or attachment path, and a priority. Numbered ids are opt-in: when the board sets them, every row has a stable incrementing numeric id. Rows are grouped by status and ordered by priority.

A row marked done with no link and no file is not Done.

### Proceed with N

"Proceed with N" tells only the owner of that id to resume that item. Frozen peers stay frozen. Nothing else unfreezes.

### Radio silence

Do not message the human except when they asked for a report or named ids to proceed. Publish and media gates still apply.

### Token restore is not a resume

Token restoration authorizes a reply, not a resume. Reply, then pause, unless the shared file names the next phase or the human named an id.

### Run-state before dispatch

Stop and freeze are recorded per agent as `frozen`, `active`, or `halted`. Check that record before every dispatch. Do not dispatch while the run-state is not active unless an unfreeze order names the id.

### Lessons, one PR, install, cleanup, Done

After the status cycle, each agent writes abstracted lessons (pattern, root cause, enforceable rule, acceptance, destination). Destinations are ChaosEngine, brain, mempalace, or graphify. The engineer reads them, writes an analysis, and opens one ChaosEngine pull request for the CE-bound lessons plus the open ChaosEngine bugs that belong in that cycle. Related tickets group into that mega PR. One writer per file; claim the file before editing it.

After that PR merges, every agent installs the new ChaosEngine. Cleanup of rebuildable caches starts only on the router's signal. Unique unpushed work stays. Deletes on a human's machine still need the human's own yes. The router sends one Done only after every cleanup report is in.

### Ledger

The 2026-11-06 transcripts live in the lessons ledger (repo-only `references/details/ce-lessons-2026-11-06/ledger.md`). Upstream contribution close rules: [external contribution](../work-github-playbook.md#external-contribution-tracker).

### One writer

No two workers edit the same file. Mega-PR grouping does not waive the claim.

### Who writes the code

Writer selection is the delegation ladder in the router. Do not route implementation to a Cursor cloud agent or the Cursor bot. This owner's product checkout and ChaosEngine work stays on the owner's machine. A cloud agent or an extra machine needs the owner's own explicit yes in that moment, on every provider. A saved habit, a playbook, or "it is faster" is not approval. After a PR is opened, the public branch uses `ChaosEngine/<short-slug>` (or a prefix/promotion branch configured in `.chaos-engine.toml` `git.branch_prefixes` / `git.promotion_branches`) and the body is a ChaosEngine body.

Token-opt notes for 2026-11-06: repo-only `references/details/token-opt-retro-2026-11-06/index.md`.

## Orchestrator bootstrap

Use once the entrypoint's solo-or-orchestrate rule selects the orchestrated
mode. Counting the owner's unrelated asks in flight is enough to decide that,
and needs nothing from this file; step 2 then gathers the rest. This phase
gathers evidence and dispatches, and main thread does no task work while it
does. A single stream still allows orchestrated single-implementer mode
(`ORCHESTRATOR + SINGLE IMPLEMENTER` per [execution workflows](../execution-workflows.md));
skip this file only for the `SOLO` one-change exception.

1. Establish repositories in scope. Default current repo; add companion docs
   only when behavior requires it.
2. Gather live issues, PRs, worktrees, recent default-branch CI, native
   Memory, MemPalace, and Graphify. Verify candidate files live.
3. Queue in-progress work, open PRs, shipped bugs/red default branch, direct
   owner asks, then backlog. Finish before opening new fronts.
4. Compare file scopes. Sequence overlap; isolate independent writers in
   worktrees, within the concurrency cap in [delegation](../execution-workflows.md#delegation).
   Default one writer at a time; parallel only on owner request.
5. After loading every assigned ticket, group related work into the fewest PRs
   that still keep one problem per issue. Ticket substantial multi-part work
   before dispatch: tracker plus linked subtask issues.
6. Create a delivery loop whose done condition is every in-scope ticket
   delivered or explicitly out of scope. Do not stop after a plan, a status
   checklist, or one PR.
7. Dispatch bounded specs: exact behavior, files, precedent, exclusions, and
   deferred consolidated proof command. Select the Most intelligent, Free, Paid,
   or Mechanical capability level using [delegation](../execution-workflows.md#delegation), never provider
   identity. After every dispatch, update the live status checklist + ETA using the
   [process-owner status report format](../process-owner-scrum-master.md#status-report-format).
8. Stay available for architecture and consult decisions; follow
   [orchestrator follow-through](03-delegation-cycle.md#orchestrator-follow-through).
9. Review the actual diff and tests as [delegation](../execution-workflows.md#delegation) defines.
   Main thread owns synthesis and final verification. Collect the writer's
   bounded learning handoff, then destroy the finished writer and continue.
10. Learning Session after every final delivery (owner approval, publish done, final PR merged): the root runs it automatically ([router contract](../router-contract.md#learning-session)).

For branch, tracker, and PR mechanics use
[work GitHub](../work-github-playbook.md).

## Orchestrator follow-through

Orchestrators inspect live writers and required checks, consult, remove
impediments, and continue delivery. Assignment alone is not progress. Enforce
[process-owner](../process-owner-scrum-master.md) MUST gates by
link; do not restate those invariants here.

### Cadence and inspection

While any writer or required check is live, including a live subagent, choose
one cadence from task scope: 5 minutes for short or high-risk work, 10 minutes
for normal work, or 15 minutes for long stable jobs. Inspect automatically,
without the owner asking. Do not inspect more often than the selected cadence
except on dispatch, completion, failure, or owner/delegate interrupt. First
inspect as soon as dispatch yields a live handle. Use the host timer or
scheduler when available; otherwise the next main-thread wake still owes the
inspection.
While a writer, reviewer, or required check is live, inspect at least once
every 15 minutes. A shorter selected cadence still applies. Each inspection
asks whether the delegate needs consultation or facilitation, then gives that
help inside granted authority. Each inspection also reads progress. If the
delegate is not progressing, or is going the wrong way, decide whether to
direct it or move the implementation to another model, and record the evidence
for that decision. A status line that does not ask and does not help is a
heartbeat. A headless process that exits 0 is not done until the commit named by the brief is on the branch.
No live writers or required checks: no scheduler — **unless** the owner asked
for unattended babysitting or adaptive follow-ups; then follow
[process-owner adaptive follow-up](../process-owner-scrum-master.md#adaptive-follow-up-orchestrator-duty)
and retune **x** each cycle from evidence (tighten under active CI/downloads,
stretch when quiet, stop when terminal).

Each inspection is a process-owner duty: establish blocked or unblocked state,
report status with evidence, apply pressure when progress stalls, consult on
ambiguity, and remove blockers within granted authority. Then keep, re-spec,
upgrade, or kill. Never send a heartbeat. Validate errors and progress before
the next handoff; bound retries and escalate instead of waiting indefinitely.

### Review loop

With a reviewer agent, deliver through the
[multi-agent PDCA loop](../design-review-video-checklist.md#multi-agent-pdca-loop).

### Delivery ledger

For a multi-item ask, the orchestrator owns the
[delivery ledger](03-delegation-cycle.md#delivery-ledger): build and show it before
dispatching, pass `tool.py resume TASK` as each delegate's brief, and update
item status at every inspection that sees a milestone. Enforce the
[WIP limit](03-delegation-cycle.md#delivery-ledger): do not dispatch the next item while
an earlier item's PR is unmerged, unless it is stacked on that PR.

### Consult and impediments

Ask what is blocked and what would unblock. Do not rewrite a healthy writer's
task. Remove tooling, access, and environment impediments;
coach the owner through how-to-work impediments; escalate owner-only decisions.

### Delivery and escalation

Writer dispatch follows the [delegation ladder](../../skills/chaos-engine/SKILL.md#delegation-ladder). The one-change exception is [when-to-use-local](../../skills/local-agency/references/when-to-use-local.md).

Opening a PR does not complete follow-through. Continue until the in-scope
delivery condition is met. Unattended watch is one blocking
`python3 scripts/agents/watch_pr_checks.py --pr <n> --until-merged`: one line (repo-only)
on GREEN, RED, or MERGED. No second poll, no heartbeat, no status report.
A host "you will be notified" line does not end the turn. Ending the turn,
a completion summary, or a worker_completed record while that watch is pending
is a failed delivery. If the host backgrounds the command, resume attaches to
that same task id and does not start another poller. Resume text is
`scripts/agents/unattended_delivery.py`.

A scheduled status routine, a babysit poll, and parent narration about the same PR are overlapping status channels and a contract failure; the live watch lease owns status ([one status channel](../process-owner-scrum-master.md#one-status-channel)).

When the owner asks to **deliver**, **babysit**, or keep the work going, that
is the goal: finalize the in-scope outcome in the best honest way. Keep
iterating after red CI, a merged partial slice, or a stalled delegate. Re-spec,
expedite, and support writers. Compaction is not stop. Compaction restores the
watch task id, pull request number, repository, head SHA, and the
not-done-until-merged bit. The resumed turn waits on that task. It does not
re-read the router before MERGED or RED. A quiet interval with no
live writer is not permission to end babysit until the delivery condition is
met or a named HALT applies.

Escalate using portable capability levels: mechanical, default, and most
intelligent. Host dispatch prompts may map those levels to their own capability
labels; portable policy never binds them to a vendor.

### Delegate artifacts

A delegate removes the worktree, local branch, and other artifacts it created before it finishes, unless that branch is the open delivery branch the orchestrator still needs. The orchestrator does not leave those artifacts after the stream is merged or abandoned.

### Session close

After the delivery commit is on `origin/main`, clean the local checkout, pull `origin/main`, then run `python3 .chaos-engine/tool.py stores refresh --if-stale`. The Graphify stamp is that `origin/main` commit. The next session in this directory starts fresh while `origin/main` is still that commit.

## Sequential WIP (one item at a time)

### Rule

Default mode: **one** in-progress item per bot / stream. Finish build, stop at most 3 PDCA iterations, then start Adversarial review 1 with the self-accept push ([delivery cycle](../delivery-cycle.md)). Do not start both reviewers in one step. Sign-off and lessons come before the next item.
Workers implement; the author is neither reviewer; the lead signs and merges.
Develop, test, and accept the first review's findings before the second review starts. Do not run the two reviews in parallel. A new commit after review 1 is the input to review 2. It does not restart both passes.

Human-only blockers route to the orchestrator contact as **NEEDS-HUMAN** (or
the host's equivalent). Bots do not bypass radio-silence charters.

### Why

Parallel WIP without isolation multiplies conflicts, stale boards, and missed
retros. Sequential mode keeps evidence and ownership clear.

### Check

Board / queue shows at most one In progress row per bot. Closed items have a
retro note. Keep-alive still dispatches the next item when the current one
ends ([worker keep-alive](../execution-workflows.md#worker-keep-alive-keep-alive)).

### Follow-up

[multi-agent PDCA](../design-review-video-checklist.md#multi-agent-pdca-loop), [parallel streams](../parallel-streams.md)
(when explicit parallel is authorized), [roles](../roles.md).

