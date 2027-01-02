# Delivery cycle

Standard order. A one-file reversible change uses the 1-line bigger-picture note, retrieve-first, and the read/fix/prove path. No multi-page spec. The cap is not a quota.

A failing test flags an investigation, not a product change. The rule is in [test design](test-design.md#investigation).

## Order

Default execution mode is **`single`** (solo implementation + fresh-context adversarial review) across all 10 supported hosts (8 hook-integrated hosts + 2 instruction-only bots). `orchestrated` (delegation-first) and the **Orchestrator Parallel Implementation Protocol** ([work-github-playbook.md#orchestrator-parallel-implementation-protocol](work-github-playbook.md#orchestrator-parallel-implementation-protocol)) are strictly opt-in via config (`[execution] mode = "orchestrated"`), explicit prompt directive (`act as orchestrator`, `orchestrator in parallel`, `orchestrator parallel`, `parallel implementation mode`, `orchestrator mode`), or `tool.py entry --full --orchestrated`. Enduring owner principles: *more is better* for features, polish, and real E2E user-journey coverage (Caliber v2.1 across UI/web/mobile/desktop/SVG/report surfaces); *less is better* for code footprint (`caveman=ultra`, `ponytail=ultra`); configurable `X`-cycle PDCA (default `3`, lifting cleanly to requested `X`, e.g., `5`); optional Pre-Authorized Owner-Proxy PO for owner-gated product decisions (never relaxing ethics/secrets/lockscreen); read-only local coding environments alignment ([profiles/orchestrator.md](profiles/orchestrator.md#local-coding-environments-alignment)).

- **Opt-in `orchestrated` delegation ladder:** 1. Free writer at highest available reasoning effort. 2. Brief names goal, scope, and checks. 3. OpenCode requires hardware-fit and owner yes (`free=unreachable-declined` if no). 4. `free=too-complex` escalates to cheapest paid at `low`; lowest viable tier first, escalate only on fail (complex-scope / `epic-skips-free` / post-report fixers may start directly at paid `high`). 5. `rung=direct` only if brief > edit. Stall = no product-file change or delegate-log progress. Epic/high skips free (`skip_reason=epic-skips-free`; stall -> `free=too-complex`, `epic-no-second-free`). Adv/CI fixer uses `high` (`follows-adv-or-ci-report`). Reviewer stays `high`, never `xhigh`; quota miss stays at `high`.
- **Empirical model/effort routing & subagent lifecycle (`#1264`/`#1265`):**
  - **`Medium` effort:** mechanical application of already-authored verified patches (`< 5` files), 1-line doc/label edits, deterministic reruns.
  - **`High` effort:** multi-file feature implementation, root-cause debugging, **all fresh-context adversarial reviews**, and batched multi-blocker fixers.
  - **Multi-wave delegation receipt renewal:** In multi-wave `--orchestrated` cascades, delegation receipts can expire or rotate between waves. Before spawning a Wave-N writer subagent, renew with `delegation record` via `.chaos-engine/tool.py`, `harness/tool.py`, or `chaosengine-harness tool` (pass `--session-id` when prompted; inspect flags via `--help`).
  - **Fresh untainted subagent vs. single persistent orchestrator:** use fresh untainted subagents for every independent adversarial review, every isolated repo/worktree lane, and every post-review multi-blocker fix batch. Keep one long-running orchestrator solely for cross-repo DAG sequencing, review-round caps, hardware/thermal telemetry (fan-100%-first before max power, `nice -n 19 ionice -c 3` on background indexers, non-GPU orchestrator fan-hold lease), merge operations (prefer `gh pr merge --body-file` over inline shell-interpolated bodies), and continual ChaosBrain distillation.
- **Issue-first & lean-parity defaults:** Read full issue bodies (`gh issue view <N>`) before planning and treat proposed steps as non-binding reference to challenge against live code. Refactor/delete superseded code before appending, consolidate tests into existing suites, maintain 8-host/cross-OS parity and repo budgets, run `tool.py pre-done`/static checks/affected shards before push, and on red CI inspect every red job in one full-scope pass before editing product code.

0. **Single-mode lifecycle:** Plan -> Goal -> `git fetch origin` -> fresh branch from `origin/<base>` (worktree-isolated when primary checkout is dirty/active) -> solo slice implementation + local checks -> frequent commit & push -> open **Draft PR** on final implementation push -> fresh-context adversarial review (parallel with first CI; Round 2 sequentially only if hard-to-reverse) -> fix findings, push, and mark Ready once reviews and required checks are green.
   - **Enforced `unpushed` mode:** When the owner asks to keep work local/unpushed, `.chaos-engine-state/sessions/<hash>.unpushed` arms a session-scoped `PreToolUse` deny on `git push` and `gh pr create`; run all requested fresh-context adversarial review rounds locally against `<base>...HEAD` before reporting done.
1. Architect. Bigger picture first, then the architect tier for the blast radius.
2. Run at most 3 PDCA iterations (Plan, Do, Check, Act) and work to deliver the full requested scope in **one consolidated mega PR** where applicable (do not fragment a cycle's cohesive scope across multiple small PRs). Stop when Check accepts. Do not start a fourth iteration. Two failed attempts on one approach: step back and re-plan. "At most 3" is a cap, not a quota.
3. Self-accept, then push and start adversarial review 1 together. Do not wait for CI before review 1. Do not start review 1 and review 2 in the same step. Do not run the two reviews in parallel.
4. **Adv R1 auto on mega-PR push**: When a mega-PR push occurs, Adv R1 runs in parallel with CI. A wait barrier holds the cycle until both the CI start and Adv R1 packet are confirmed. One reconcile follows when either returns.
5. **Adv R2**: After Adv R1, a second adversarial review runs with a new reviewer instance, counting as a round.
6. **full-scope CI analyst fan-out**: After the reconcile, the CI analyst fan-out emits structured failure events across all relevant check buckets without spawning new agents.

Ordinary reversible changes, including a typo-sized diff and non-code work, get one fresh-context adversarial review. There is no zero-review path. Public-contract or hard-to-reverse changes, irreversible work, an outbound action, or money, auth, and secrets get two independent adversarial reviews, and those two run one after another. The author is neither reviewer.

Sequence:

1. Develop, then test, then self-accept. Then, without waiting for either to finish, push the branch so CI starts and start Adversarial review 1 on that same head.
2. Fix whichever of review 1 and CI returns first. Do not push during this step.
3. Wait for the other result, then reconcile locally. One push follows. One-review work finalizes after this step.
4. That push starts CI and adversarial review 2 together. Review 2 is a new reviewer instance. Do not start it beside review 1. Two-review work runs this step before finalize.
5. Develop, test, and accept review 2's findings before that push.
6. Finalize. The last push starts the final CI. Do not open a third review for a CI-only repair that only makes the failing check pass. A CI-only repair on the final watch does not start a third reviewer.

### Orchestrator rules (#1283)

1. `H-PR-SCOPE`: run standalone `gh pr edit` for `## Scope` before pushing new files.
2. Zero-force-push sync (`#1614`): check branch rulesets for `required_linear_history`; when absent (including `merge_queue` repos), sync with `git fetch origin main && git merge --no-edit origin/main && git push` (2-parent merge, no rebase or `--force-with-lease`; `secret_guard` stays strict on unapproved force-pushes).
3. Post-R2 fixes: route as delta re-checks to R2 (`2/2` fresh cap).
4. Heavy-build mutex & pre-spawn gate (`#1363`, `#1388`, `#1501`): run `tool.py spawn-gate --cloud-agents` (or `--for cloud`) before staggered cloud subagent spawns (`>=30s` OK / `>=60s` throttle), keeping bare `tool.py spawn-gate` (`--for local`) strict for heavy local builds, and serialize heavy builds via `$(tool.py spawn-gate --lock-path)` (never mix with legacy `/tmp/ce-heavy-build.lock`) with `flock -x <lock_path> nice -n 12 ionice -c 3` (`MAVEN_OPTS="-XX:ActiveProcessorCount=4"`); `performance` + `boost=0` + full/custom fans is calibrated `OK` when sensors are cool, and watch host contention from self-hosted CI runners (`pytest -n 4`) or Android emulators (`~5 GiB` RAM).
5. `gh` bodies: use `--body-file` or single-quoted heredoc for backticks; include `retrieve: <store> used`.

### Execution, validation scope, and Learning Session confirm

- **Planning vs execution:** Planning phase: ask only questions whose answer changes the plan. Execution phase (after approval): go unattended; stop only for a genuine owner decision.
- **Consolidated implementation batch:** 4. Implement the full approved scope as one coherent batch and deliver it in one consolidated mega PR where applicable. Fix root owner of an invariant, not each symptom; do not interrupt implementation for review, commit, push, or consolidated Check (`RED-GREEN` stays inside PDCA Do).
  5. Public-contract or hard-to-reverse changes get two independent adversarial reviews before orchestrator sign-off, one after another. Do not start both reviewers in one step.
- **Validation scope and CI failures:** Validation scope (balanced default): tests created or edited by the task plus directly impacted tests; the owner may pick only tests created or edited, or the full suite. When a CI job fails, inspect the failing job and isolate its exact failing test first. Fix the cause, run only tests created or edited for that cause, and push after they pass. Do not rerun an entire test suite merely because CI failed; the CI matrix supplies the broader confirmation.
- **Learning Session confirm rules:** Learning Session after every final delivery. A final delivery is confirmed when the owner approves a deliverable, a publish (release, deploy, upload) completes, or the final pull request of a task merges. Then, without the owner asking, the root session runs one Learning Session immediately before the final report: 1. Diff session lessons against existing skills and references; drop duplicates. 2. File one spec issue (problem, evidence, rule, acceptance criteria, test). 3. Open ONE pull request with `skip-release-notes`, using the MERGE method in this cycle, and babysit it to merged (never arm `gh pr merge --auto`). 4. When nothing new survives, write one line naming the file that holds each lesson. The Learning Session pull request's own merge never starts another Learning Session.

Merge:

- Never arm `gh pr merge --auto`.
- When the base branch ruleset includes a `merge_queue` rule, enqueue with `gh pr merge` and pass no strategy flag (`--merge`, `--squash`, or `--rebase`) and no `-d` / `--delete-branch` flag. The merge queue owns the merge method.
- Otherwise, including this repository, merge with `gh pr merge --merge` only after required checks are green, review threads are resolved, and actionable code-quality bot comments are triaged and addressed.
- **Batched PR feedback triage & resolution:** After CI settles (or via `tool.py pr triage <n>`), collect unresolved GraphQL `reviewThreads`, actionable code-quality bot issue comments, CI failures, and adversarial review findings together; dismiss only proven false positives or informational status/coverage badges; apply genuine fixes in ONE batch commit/push, reply referencing the commit SHA, and resolve every addressed thread via GraphQL `resolveReviewThread` before merging.
- A pending check is not success.
- A skipped required check is not success.
- A skipped or neutral check outside the required set does not block.
- A failed, cancelled, or pending check blocks when it is required and when no check is marked required.
- **Starved advisory `macos-*` grace (Standing Owner Rule #1, `#1464`):** When branch protection defines required checks, GitHub's required set governs. When no check is marked required, an explicitly non-required (`isRequired: false`), non-binding `macos-*` runner job in a runner-starved state (`QUEUED`, `WAITING`, `PENDING`, `REQUESTED`, `IN_PROGRESS`, `EXPECTED`, `CANCELLED`, or `TIMED_OUT`) does not block once at least one non-macOS check succeeded and every non-macOS check passed on the exact head commit (with zero unresolved review threads). Any `FAILURE`/`ERROR`/`ACTION_REQUIRED`/`STARTUP_FAILURE`/`STALE`, required `macos-*` check, unmarked check, missing or drifted head commit OID, zero passing non-macOS checks, pending/failed Linux/Windows check, binding `installer-contract` check on installer diffs, or empty check list stays strictly fail-closed.
- If the pull-request diff touches `install.py`, `bootstrap.py`, `runtime/dependencies.py`, `install.sh`, or `install.ps1`, a failed, cancelled, or pending `installer-contract` check blocks squash-merge even when another required check is green. When the pull-request file list is truncated or incomplete, the gate fails closed on red `installer-contract` checks.
- An unmarked skip blocks.
- An empty check list is not success unless the target repository configures zero `.github/workflows/*.yml|*.yaml` files and `mergeStateStatus` is `CLEAN`.
- **Azure DevOps (`dev.azure.com`) PR babysit & completion adapter:** When `git remote get-url origin` targets Azure DevOps instead of GitHub, drive PR lifecycle via `az repos pr create --draft` / `az repos pr show --id <ID>` + `az repos pr policy list --id <ID>` (or `apis/git/repositories/<repo>/pullRequests/<ID>?api-version=7.1` via env-injected `AZURE_DEVOPS_EXT_PAT`, never echoing secrets), poll until `mergeStatus == "succeeded"`, all required policy evaluations are `approved`, and active comment threads resolve, then complete via `az repos pr update --id <ID> --status completed --delete-source-branch true`.
- **Report sanitization & adopter hook cleanliness:** Distinguish W3C WebDriver/Appium UUID or 32–40-char hex `sessionId` trace fields in `allure-results/` from real session secrets (`secret_guard.py`, which also enforces generic-API-key Shannon-entropy checks and honors `.gitleaks.toml` `[allowlist]`), and never stage runtime `.chaos-engine` or `plugins/chaos-engine/hooks/*` controller drift into adopter feature commits. Under `fetch-depth: 0` + gitleaks, if a secret poisoned a remote branch, rotate the secret first and get explicit owner approval for remote branch cleanup / force-push.
- A cancelled `installer-contract` Actions job with an empty step list is a runner reclaim: treat the first empty-step cancel as pending a rerun, rerun that job once without editing the product, and treat a second empty-step cancel as a runner problem (#468).
- Before the first push that edits any always-loaded instruction surface or deletes/renames a tracked reference or companion file, search `tests/` for every test referencing the edited path or removed basename and run those tests locally (#486).
- When the only remaining gate is an owner-only artifact this session cannot create, record `blocking: unverifiable` once and end the goal (`runtime/owner_gate.py`).
- Do not move or loosen a gate until the failed step's log explicitly names that gate; a missing log is never evidence for a different gate.

A commit that acts on review N is the input to review N+1 only while that subject has a review left. It does not restart finished reviews in parallel. The second review is the last. Do not review an unchanged head a third time, and do not open a third review to hunt the next example of a class the edit should already close.

Two adversarial reviews are the chain for one subject. The gate refuses a third. The default `REVIEW_CHAIN_CAP` stays 2. A third gate is allowed only when a receipt `review_cap` or `CHAOS_ENGINE_REVIEW_CAP_LIFT` raises the cap, and the owner ceiling remains at most 3. After the final review gate, merge once CI and tests are clean, and open or link a follow-up issue for remaining findings. Name that subject in the review prompt as `review-subject: <branch>`, or name the worktree path. A second failed review ends the chain: the next edit closes that class and the named test proves the class. A further example of that class is a follow-up. It does not start a reviewer.

Each reviewer gets a diff-scoped packet (artifact, SHA, acceptance, proof, checklist). A packet that contains a `## Plan` heading or author reasoning fails the packet lint. LGTM alone is not a pass. A timeout counts as the round already used and falls back to self-review with no retry.

The default reviewer is a fresh-context instance of the active host's local CLI or subagent primitive (any AI client). A missing second local CLI fails open and logs `second lens unavailable`. Fail open only if no second CLI is configured. It does not spawn a cloud agent.

Future: when another local CLI subscription exists, hand it the same packet. No Cursor cloud agent and no extra machine without an in-the-moment owner yes.

On the fourth iteration the orchestrator stops and reports. Reviewers run the brief's named test once. A watcher that exits because the branch moved is not a new review. Investigation close: [investigate lessons](investigate-lessons.md).

## X-turn PDCA loop

When a user asks for an `X`-turn PDCA loop (default `3`, lifting cleanly to requested `X`, e.g., `5` consecutive macro-turns `k = 1..X`), each turn runs:

1. **P (Plan):** backlog grooming (`git fetch origin`, open PRs, open issues, recent CI runs, Dependabot alerts when accessible) + live-code gap analysis (solidification, cleansing, deduplication, quality, performance) + scope expansion and refinement into one cohesive, measurable batch.
2. **D+C (Do + Check):** unlimited delegation to `implementer` subagents (under `--orchestrated` and delegation-ladder receipt rules) on strictly disjoint file sets inside a turn-isolated worktree branched from `origin/<default>` + deliver the turn's requested scope in **one consolidated mega PR** where applicable + fresh-context adversarial review (1 round ordinary reversible; 2 sequential rounds for public contracts, security, hooks, installer, migrations, irreversible work, outbound actions, or money, auth, and secrets; never parallel; max 2 per PR) + CI babysitting + clean merge (never arm `gh pr merge --auto`; merge-queue repos use `gh pr merge` with no strategy flag and no `-d`, otherwise `gh pr merge --merge`) + fast-forward primary checkout first, then remove turn worktree and delete merged local branch.
3. **A (Act):** learning retrospective (`KEEP:` / `STOP:` / `START:` with concrete evidence) + search open and closed issues before filing deduplicated upstream GitHub issues where authorized + distill Product, Business, Technical, and Invariant/Gotcha findings into ChaosBrain (or return a structured packet under single-writer mode).
4. **Loop:** immediately start turn `k+1` on the newly merged default-branch tip, repeating for `X` consecutive turns. Zero-noise convergence is allowed when exhaustive live analysis finds no meaningful remaining work — document concrete negative-proof evidence instead of empty cosmetic churn.
   - Fresh-context handoff: start each macro-round `k` in a fresh context with a compact 1-page handoff packet from `k-1` (target `<80k` tokens), run targeted tests locally (`pytest -x --tb=short` or `python3 -m unittest`), and let CI shards run exhaustive suites. Run `tool.py pre-pr` before opening a PR or starting Adv R1. When mobile apps & daemons are in scope, finish the final cycle with CalVer APK build, Drive upload, daemon update, device sideload, and live daemon-to-mobile linkage E2E verification.

Preserved safety invariants: single-delivery inner loop keeps `PDCA cap = 3` (cap, not quota); Two-Strike replan inside a turn; per-PR adversarial review chain capped at 2 sequential rounds; all safety, delete, and privacy hooks remain intact; never arm `gh pr merge --auto`; never place closing keywords immediately before issues that must remain open.

## Review budget

Set the budget before the first review.

- **MIN.** At least 1. There is no zero-review path. Two reviewers for a public contract, irreversible work, an outbound action, or money, auth, and secrets (ShaftHQ/SHAFT_ENGINE#8048 R2, ShaftHQ/SHAFT_ENGINE#8055). This budget does not lower that floor.
- **MAX.** Small reversible work (docs only, or one file): MAX = MIN. A larger change is 2. MAX never exceeds two adversarial reviews. The PDCA cap of 3 counts the class-close edit. It does not add a third reviewer.
- **At MAX.** A finding blocks only if it is wrong, unsafe, or untruthful. Log every other finding as a follow-up. It does not start another round.
- **Next review.** A blocker fix on review 1 is a new head and the second sequential review, which counts as a round. A second failed review ends the chain: close that class in the edit and prove it with the named test; no third reviewer runs unless lifted by explicit owner instruction. A timeout counts as the round already used and falls back to self-review with no retry. If no round is left within MAX, stop and report.
- **Handoff.** Record `review_budget` (min, max, inputs), `review_rounds_used`, and the logged follow-ups (ShaftHQ/SHAFT_ENGINE#8054).
- **Owner override.** An explicit owner instruction may set the budget, but never below MIN. When it also says to fix blockers and then merge without another round, that lifts the new-commit sentence for that item only.

Spec: ShaftHQ/SHAFT_ENGINE#8063.

## Headless review

In headless mode, including `CHAOS_ENGINE_HEADLESS=1` or a host prompt flag `-p`, a harness review is a blocking wait. The timeout equals the tier budget: small 300s, normal 600s, high-risk 1200s. Without headless, the review step stays background.

Pass `--background-wait-timeout` so the host wait outlasts the reviewer. The rule is that the reviewer budget + 60 seconds is less than `--background-wait-timeout`. A 1200s high-risk budget needs the flag above 1260. `1800` covers every tier. A reviewer stopped for exceeding its budget is recorded `timed-out`, and that verdict is not passed.

## Session lift

An explicit owner instruction may lift the iteration cap or the review cap for the active session only when it names the cap. Deliver, finalize, and ship do not name the cap. Review 1 still starts with the self-accept push, and the two reviewers still do not start in one step. Do not review an unchanged head a third time unless that same instruction lifts that sentence too.

## Complex media

Complex video or audio editing follows [design-review-video-checklist.md](design-review-video-checklist.md). For that edit, one accepted Check is not final. A new cut is a new head, so an unchanged head is still not reviewed a third time.

## Git identity

Set `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, and `GIT_COMMITTER_EMAIL` on the command that creates the commit. Environment committer variables override `git -c user.*`. `git rebase --onto <base> <base>` is a no-op and does not rewrite the committer. When the intent is the commits after a revision, use `git format-patch <rev>..HEAD`. `git format-patch -N <rev>` writes the N commits that end at that revision, not the N commits after it.

## Closing keywords

GitHub closes an issue when a default-branch commit message or a merge message contains one of these words immediately before an issue number: `close`, `closes`, `closed`, `fix`, `fixes`, `fixed`, `resolve`, `resolves`, or `resolved`. A negation does not protect the issue. The match still fires when the sentence denies the action, because the word still sits immediately before the number.

## Run discipline and batching

- Track cross-run retries per defect with `tool.py checkpoint <TASK> --defect <ID>` (warns at `WARN_AT = 3`); pair with `--budget` so each task carries a deliver-or-ask wall-clock deadline (`budget_report`).
- Enable opt-in scheduler gating with `CHAOS_ENGINE_REQUIRE_SCHEDULER=1` (`CE-SCHEDULER-001`), and batch small reads, status checks, and script writes into fewer scheduler submissions to avoid cold-start overhead.

Name the issue without those words beside the number. The safe example is: issue #160 stays open.

An unsafe example puts one of those words immediately before the number, including inside a denial. Keep that example as this prose. Do not write the word next to the number.

## Session close

After the delivery commit is on `origin/main`:

1. **Remove session-created temporary worktrees and merged local branches automatically:** verify `git branch --merged origin/main`, then run `git worktree remove <path>` and `git branch -d <branch>` for every temporary worktree and local branch created for that delivery. This post-merge cleanup is mandatory and pre-authorized without pausing for delete confirmation. Strict boundaries: never delete worktrees or branches created by other sessions, never use `git branch -D` on unmerged commits, and never touch dirty user files in the primary checkout.
2. **Pull `origin/main` before refreshing stores:** clean the local checkout and fast-forward local `main` to `origin/main` (or surface the blocking local-change `fix-next` if fast-forward cannot run), then run `python3 .chaos-engine/tool.py stores refresh --if-stale` so all three stores (`graphify`, `mempalace`, and `memory` via `memory sync`) are refreshed at the merged default-branch tip. The Graphify stamp is that `origin/main` commit. The next session in this directory starts fresh while `origin/main` is still that commit.
