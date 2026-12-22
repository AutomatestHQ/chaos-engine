## Checkpoint and resume after interruption

### Rule

1. Checkpoint every major step with `tool.py checkpoint TASK STEP --branch B --pr N --next "..."`.
2. An interrupted worker **cannot** be resumed in place. Start a **new** worker
   from the checkpoint file (`tool.py resume TASK`); do not replay chat history
   as source of truth.
3. When pausing a worker mid-item, write a checkpoint with finished plan, head
   SHA, paths, and exact next step before stopping.

### Crash-safe long tasks (#8065)

- Start with `tool.py checkpoint TASK STEP --start --workdir PATH --prereq swap --prereq disk:5`.
  `/tmp` and `/dev/shm` are refused (exit 5); `$TMPDIR` and tmpfs warn. Keep
  clones, drafts and logs under the work root.
- Every step records the work root's git HEAD (or `--head SHA`).
  `tool.py checkpoint TASK --verify` exits 7 when the pushed HEAD has no
  checkpoint; run it before reporting done.
- `tool.py entry` and the SessionStart card list unfinished tasks for this
  project, newest first, with `Resume at:`. Older than
  `CHAOS_ENGINE_RESUME_STALE_DAYS` (default 7) is marked `[stale]`.
- `tool.py resume TASK` re-checks the prerequisites and names the cause in one
  line: box restart (boot after the last checkpoint), planned stop, or likely
  host cap. Put that line in the owner report.
- Exit 3 records a planned stop. Finish or roll back the current step, report
  "stopped at step X, next Y", and start no new step.

### Why

Host session caps (~50 min wall; enforce 35) kill in-flight workers. Chat
context is lossy; a file checkpoint is the handoff.

### Unknown outcome

After a side-effecting tool whose completion is unknown (interrupted, no result,
or a crash mid-body), do not automatically retry the same effect. Record an
unknown outcome, not automatic retry. Prefer `tool.py checkpoint` before an
irreversible or externally visible tool. This overlay does not wrap a host
model stream and does not add a session event log.

A repeated identical tool call is advice only. The counter lives in
[repeat_reminder.py](../../hooks/repeat_reminder.py). It does not deny the call.

Shell environment for the host's own command tool is not owned here.
Receipt sanitization already drops credential-shaped keys. Harness git and
gh keep token-shaped variables because those commands need them. No second
env scrub is added.

### Check

`tool.py resume TASK` prints `Resume at:` matching the last checkpoint.
Adversarial: kill mid-step → replacement worker continues from file without
re-deriving the plan from chat.

### Follow-up

[bot entry](../bot-entry.md) Session cap; [task isolation](04-worker-keep-alive-keep-alive.md#task-isolation).

### Generated assets

When a render, encode, or other generated media file lands, checkpoint or
commit that **explicit path** in the same turn (L54).
A box restart must not be the first thing that discovers the file is gone.
Never rely on `git commit -a` / `git add -A` for this — stage the asset paths
by name.

### Per-task budget override (L80)

`--kind test-run` → 90 min budget (default 35). Explicit `--minutes` wins.
A test-run step that is not done must pass `--next` containing `methods:`, `hypothesis:`, and `command:`, each followed by non-whitespace. A missing label is printed to stderr, no ledger row is written, and the checkpoint exits non-zero. `resume` still prints `Resume at:` plus that `--next`, so the open methods, hypothesis, and exact command are the resume line.
`classify_surefire` returns one `CLASSIFIED` line with the Surefire counts only when the runner exit is 0, the device is present, and every non-pass result is a skip whose message has a whole-token id (letters then digits, bounded by non-alphanumerics, such as `G54` in `BLOCKED G54`; `G54extra` does not count, and an id on a line that is not the skip message does not count). It returns `FAILED` when the summary is absent, the exit is non-zero, the device is lost, there is a failure or error, or any skip is unclassified.

## Dependabot queue diagnostic (no re-arm)

### Rule

1. Do not re-arm Dependabot after a merge-queue eviction (`checks_timed_out`,
   `merge_conflict`, and the same family). Eviction clears auto-merge and is
   not a signal to enqueue again.
2. `schedule` and `workflow_dispatch` are read-only. They inventory real queue
   membership, the synthetic merge-group SHA (`headCommit.oid`, not the pull
   request head SHA), and both required checks (`PR Gate Summary` and
   `Release-note governance`). They do not dequeue and they do not enable
   auto-merge. A diagnostic failure exits non-zero. The old per-item soft-fail
   (warning, then exit 0) hid a green "all armed" result.
3. Opened, reopened, and synchronize events for Dependabot enqueue once,
   with `BOT_TOKEN`, and only when `dependabot_enqueue_decision` returns
   `enqueue`. A `dependabot-hold` label is a manual hold for that pull
   request. Synchronize does not clear the hold. The schedule does not
   enqueue, so an eviction is not a reason to arm auto-merge again.
4. Null `autoMergeRequest` does not mean the pull request is outside the queue.
   Read `mergeQueueEntry` with GraphQL. `gh pr view --json` has no such field,
   and that error is not "not queued". An API error is not an empty run list. One missing
   required check is not healthy. A young entry inside the age grace is not a
   stall. Repeated timeouts stop; they do not start another loop. Abandoned or
   cancelled installer results are not success.
5. The enqueue credential is `BOT_TOKEN`. `GITHUB_TOKEN` events start no workflows, so a merge-queue entry created that way never receives merge_group checks and times out. Do not fall back to `GITHUB_TOKEN`.
   The schedule still uses `GITHUB_TOKEN` for the read-only inventory.
6. Every `gh pr` call passes `-R "$GITHUB_REPOSITORY"`, and every `gh api`
   call sets `GH_REPO="$GITHUB_REPOSITORY"`. Without that, a schedule runner
   can print an empty list and look green while it saw nothing. That empty
   list is a failure.

### Why

The 2026-11-06 schedule treated seven open Dependabot pull requests as unarmed
because `autoMergeRequest` was null, then tried to put them back. The heal
path looked up workflow runs with the pull request head SHA, so a live queue
entry could look like it had no merge-group runs. Soft-fail turned that into
a green job. Merge-queue eviction was the trigger the old re-arm rule was
written for, and it is the behavior this rule retires.

### Check

Workflow file: the schedule and dispatch jobs do not enable auto-merge and
do not dequeue. The Dependabot `pull_request_target` job checks out the
default branch only, decides with `enqueue-decision`, and enables auto-merge
with `BOT_TOKEN`. `contents: read`. A failed inventory exits non-zero.
Predicate tests cover an explicit hold, a queued pull request with null
auto-merge, synchronize after a hold, repeated timeout, the wrong SHA,
either required check missing, a young or healthy entry, an API error,
retry exhaustion, an abandoned or cancelled installer, and the Dependabot
enqueue decision (hold, already queued, already armed, conflict, draft).
Contract: `tests/scripts/test_dependabot_auto_merge_workflow.py` and
`tests/scripts/test_merge_queue_awaiting_checks_heal.py`.

### Follow-up

[work GitHub playbook](../work-github-playbook.md), [ci status economy](../execution-workflows.md#ci-status-economy),
repo `dependabot-auto-merge` workflow. Enabling the workflow on GitHub is a
separate maintainer action after this file is on the default branch. This
page does not claim the live schedule is already on the new policy.

