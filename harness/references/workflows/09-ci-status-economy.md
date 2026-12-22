## CI status economy

Do not re-read unchanged CI state. Codex, Claude, Grok CLI, Gemini, Copilot, and Grok Bot share this policy; no host-only memory exception.

### Agent Plugin Live Acceptance dispatch

- Dispatch only the jobs the gate names. Installer part 1 on windows-2025 and
  macos-15 is `workflow_dispatch` input
  `jobs=installer-part-1-windows-2025,installer-part-1-macos-15` on
  `agent-plugin-acceptance.yml`. That selection skips the other matrix cells
  and the weekly full harness job. An empty `jobs` input still runs the full
  dispatch. Monday's schedule is unchanged.
- Watch those named jobs with one conclusion line each
  (`scripts/ci/acceptance_job_filter.py` `watch_acceptance_jobs`). Do not paste
  intermediate `gh run view` rows into the agent. Hosts share this helper;
  do not keep a private poll loop.

### Wait by event wake, never by LLM poll

This applies to all GitHub work on every host. While checks run, the agent ends its turn. It wakes on an event, not on a timer it pays tokens for.

Use the first option the host supports:

1. **Host event listener (preferred).** Arm a listener scoped to the PR for `ci-passed`, `ci-failed`, `pr-merged`, and `pr-closed`. Examples are a Grok Bot routine with a GitHub trigger, or a Cursor automation. Including `pr-merged` and `pr-closed` makes it remove itself. It costs no tokens while it waits.
2. **Zero-LLM armed watch.** Run `watch_pr_checks.py --until-merged --digest --status-lease` as a background shell job. It is a script, not a model, and it emits only on a state change. Wait policy, in order: `--wake-file` (event wake, sleep 0 when the file changes), else `--adaptive` (in_progress 15s, queued 30s, idle/backoff 60s), else `--no-adaptive --interval` with a 15s GitHub rate-limit floor (static default 30s). Each digest line records `mode=` and `interval=`. Adopter repos use the same flags. Do not poll CI from a model turn.
3. **Scheduled resume.** A coarse routine that is silent while the status lease is live and unchanged (see One status channel).

Forbidden:

- An LLM worker, executor, or subagent whose job is to poll CI. That spends tokens on every check.
- Foreground poll loops that keep a turn alive while waiting. Long-lived turns get killed by hosts ([session cap](../bot-entry.md#session-cap)), and the work dies with them.

A zero-token waiter (option 1 or 2) is the only exception to [single thread](../execution-workflows.md#delegation). Real work stays on the one thread. When the wake fires, merge on green or fix on red, then continue the queue without asking the owner whether to proceed.

### A green check can hide failing tests

Some jobs run the build with a flag that ignores test failures (for example `testFailureIgnore=true`), so the job concludes success while tests fail. When a delivery adds or changes an acceptance test, read that job's test-runner summary line (for example `Tests run: N, Failures: F`) and the named test's `Finished test method` line before declaring it proven. File any failure outside the delivery's scope; do not rely on the check conclusion alone.

Reading is the manual check. The durable remedy is a step in the job itself, directly after the test step, that parses the test reports and exits non-zero on any failure (use the repo's report-assertion helper under `scripts/ci/`). A delivery that adds a job running named tests under a failure-ignoring build is incomplete without that step.

### A late label can leave a cancelled required check

A classification label added after the PR opened starts a second governance run and cancels the first. If the PR stays `BLOCKED` with every check green, the newest run's `CANCELLED` required check is the cause. Rerun that newest run (`gh run rerun <run-id>`), not the oldest. Prefer the label in the same `gh pr create` step.

### A registry 404 for a published artifact is infrastructure first

When a job fails with "could not find artifact" for a release that should exist:

1. `curl -sI <artifact-url>` and read `last-modified`. An old date with HTTP 200 now is a transient registry fault, not a code or version problem.
2. Reproduce with an empty local cache (`-Dmaven.repo.local`-style override). A pass confirms it.
3. Fix by retrying in a fresh process (the repo's retry helper under `scripts/ci/`), never by editing versions.
4. If `gh run view --log-failed` omits a failed job, read it with `gh api repos/<owner>/<repo>/actions/jobs/<job-id>/logs`.

### An upstream "latest" lists a version before its platform asset

A vendor channel can list a new GA while one OS's download still returns 404
(Temurin: Linux 200, Windows 404). Fix forward in the resolver: on HTTP 404 only,
fall back to the pinned version from the dependency spec, with a test. A frozen
acceptance base that resolves "latest" gets a narrow skip (exact base SHA, exact
command, 404 mark); the candidate install still runs.

### Merge queue and same-account pull requests

- Null `autoMergeRequest` does not mean the pull request left the queue. `AWAITING_CHECKS` on `mergeQueueEntry` means it is queued. Read `headCommit.oid` (synthetic merge-group SHA), not the pull request head. Do not dequeue it to force checks to start.
- The Dependabot schedule is read-only. It does not dequeue or re-arm. A missing required check (`PR Gate Summary` or `Release-note governance`) on that synthetic SHA is a visible failure. A maintainer enqueues by hand until a verified head-bound opt-in exists. A manual removal stays authoritative for that head. An API error is not an empty run list. An abandoned or cancelled installer result is not success.
- GitHub refuses an approval from the PR author account. When a bot pushes as the owner, do not retry the approval. Rely on required checks and the merge queue, and say that no approval was given.
- If GitHub suspends a bot machine account, commit locally with the bot identity and let the owner's account push and open the PR. Do not create a replacement bot account.

### A rerun replays the old event

`gh run rerun` replays the original event payload, so it never sees an edited
PR body or title. After a body fix, push an empty commit. Do not rerun the
old run.

Similarly, after a GitHub org or repository slug rename, `gh run rerun --failed`
skips jobs that already succeeded, so coverage jobs (such as Codecov uploads)
never re-run under the new repository slug. Trigger a full workflow run via
`gh workflow run` or push a fresh commit instead.

A pull request body must carry a receipt line
`retrieve: used`, `retrieve: skipped(<reason>)`, or `retrieve: exempt(<reason>)`
before `gh pr create`.

The shared watcher is `scripts/agents/watch_pr_checks.py` (use `--after-rerun <run_id>` with `--rerun-grace-seconds` after `gh run rerun` so it waits past GitHub's propagation window and checks active `headSha` runs before reporting `GREEN`, and `--fail-fast` to exit `1` immediately when any terminal failure/cancelled check appears). It is a bounded
`for` loop (never `while True`), classifying terminal failures (`FAILURE`, `TIMED_OUT`, `ERROR`, `ACTION_REQUIRED`, `STALE`, or non-grace `CANCELLED`) as `RED` and exiting non-zero once settled `RED` persists across consecutive same-SHA polls. It exits non-zero and wakes on a failed,
cancelled, or timed-out check, on BLOCKED or DIRTY, on dequeue, on a stuck
merge-queue head (no merge_group progress for 20 minutes), and on its own
deadline. After enqueue it logs the queue position. `preflight_unbounded_loops`
warns when a watcher source has an unbounded loop. This detector is generic.
Product auto-merge config does not live here.

`gh run rerun` on a run that is still in progress fails with a message that
reads as if the workflow file were broken. The workflow is fine: wait for the
run to finish (or `gh run cancel <run-id>`), then rerun.

### Release watch

[Release watch](#release-watch).

- A release-prep PR opened by the workflow gets no PR Gate checks
  (`GITHUB_TOKEN` events start no workflows). If it shows no PR Gate checks,
  close and reopen it as the owner to start them. Dependabot enqueue uses
  `BOT_TOKEN` for the same reason: a queue entry created by `GITHUB_TOKEN`
  never starts the required merge_group checks and then times out.
- A release-prep PR only bumps versions. Merging it is the publish: the
  delivery workflow releases from the default branch when the version
  changes. Before you merge, check that no release blockers are open.
- Watching a release takes a whole session. Pre-deploy gates and the queue
  take most of it. Watch every downstream job, IDE plugin jobs first.
- A marketplace upload reported as "accepted, pending moderation" is not a
  failure. Never re-run a publish: versions are single-use.
- A scanner vulnerability alert (for example Scorecard) is a blocker only
  after an OSV query over the resolved dependency list confirms it.

### Gate and CI pitfalls
