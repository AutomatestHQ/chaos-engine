| Section | Lines |
| --- | --- |
| Work GitHub — playbook | 25 |
| Default "work github" protocol (Max-Parallel 3-PDCA) | 34 |
| Harness program | 42 |
| 4. Implement, check, review, deliver | 48 |
| 5. Docs, catalog, and screenshots — only where real | 103 |
| 6. Terminal Learning Session | 109 |
| 7. Push, PR, green, merge, compact | 141 |
| 8. Report | 261 |
| Work GitHub — planning and tracking | 266 |
| Delivery workflow phase gates | 453 |
| Bigger picture first | 538 |
| Consult | 586 |
| Outbound send | 677 |
| External contribution tracker | 716 |
| Progress log (every step) | 730 |
| Radio silence (send guard) | 754 |
| Verification-gap lens | 783 |
| Fix the bug class, not the reporter path | 902 |
| Untangle | 937 |
| Field heuristics | 967 |
| Context economy | 1030 |

# Work GitHub — playbook

A session-shaped method for taking an issue from filed to merged. Load
the canonical ChaosEngine entrypoint alongside this playbook. Start with [planning and tracking](work-github-playbook.md#work-github--planning-and-tracking), then return here for delivery.

GitHub writes use `gh` (`issue create`, `pr create`, comments, labels). Never
GitHub MCP for those jobs. Default ChaosEngine MCP catalogs never include
GitHub MCP. If a host already has GitHub MCP, leave it unchanged.

## Default "work github" protocol (Max-Parallel 3-PDCA)

- **Cadence & online tracking:** `3` consecutive macro-PDCA iterations (`PDCA-1..3`, or `X`); zero-noise convergence with negative proof allowed. Track root epic, workstreams, newly discovered bugs/enhancements, and closeout strictly online on GitHub.
- **P (PO refine → kill):** 1 read-only PO subagent grooms in-scope repos (open PRs first, issues, Dependabot/security, red CI, cross-repo deps, holds), emits strictly disjoint workstreams, killed on handoff.
- **Resource Watcher & step-up ramp:** Keep `1` persistent Resource Watcher (`Gemini Helium (High)` / host fast-high tier) owning fans, power profile, thermals, RAM, disk/stale-worktree reclamation, and the Heavy-build mutex (resolve canonical `$XDG_RUNTIME_DIR/ce-heavy-build.lock` path exclusively via `tool.py spawn-gate --lock-path` — never legacy `/tmp/ce-heavy-build.lock`; `max_slots=1`, `nice -n 12 ionice -c 3`, `MAVEN_OPTS="-XX:ActiveProcessorCount=4"`). On dual-fan ACPI laptops where `platform_profile=quiet` gates `gpu_fan` to `0 RPM`, `performance` + `boost=0` + full/custom fans (`custom_fan_curve=True`) is calibrated `OK` in `tool.py spawn-gate` (`#1388`) when sensors are safe; on GA401QM hosts running `omg-fan` / `omg-fans-during-jobs.service`, do not assume manual `omg-fan full` persists while `omg-fans-during-jobs.service` is active (the service reverts manual fan overrides on its next poll). Account for self-hosted CI runners (unmutexed `pytest -n 4`, active `Runner.Worker` processes — set `DOTNET_TieredCompilation=0` on self-hosted runners to curb JIT CPU spikes), reclaimable Docker BuildKit cache (`>=20 GiB`), growing `identity-health.jsonl` (`>250 MB`), and Android emulators (`~5 GiB` RAM) via `tool.py spawn-gate` advisories (`#1439`). Ramp parallel Delivery Leads step-by-step `2→3→4→max safe`, staggering spawns (`>=30s` OK, `>=60s` throttle) gated by fresh fail-closed `tool.py spawn-gate --cloud-agents` (or `--for cloud` for cloud-backed subagents; keep bare `tool.py spawn-gate` / `--for local` strict for heavy local builds; `#1363`, `#1501`: `THROTTLE` at `CPU>=76C`/`GPU>=72C`/`loadavg>=4`/`RAM<10GiB`/`disk<30GiB`; `PAUSE` at `CPU>=84C`/`GPU>=80C`/`loadavg>=7`/`RAM<6GiB`/`disk<15GiB`). Pass literal paths (never `$VAR` or bash `for` loops) to `git worktree remove` (Delete Guard `#489`).
- **D+C (max-parallel disjoint workstreams & tiered staffing):** Fan out top-tier Delivery Leads (`Gemini Neon (High)` / host highest-reasoning tier) in isolated `git worktree`s from `origin/<default>`, delegating strictly file-disjoint work to high-effort implementers & fresh-context adversarial reviewers (`Gemini Helium (High)` / host fast-high tier); renew delegation receipts per wave using unique single-token slugs (`review-subject: <repo>-<ws>-pdca<k>`) and avoid `--root <worktree>` (keeps `.chaos-engine-state/` out of worktrees). Pass `--repo <worktree>` on `tool.py retrieve --store graphify`, stage explicit paths (never `git add -A`), run `scripts/docs/gen_reference.py` and `scripts/ci/validate_chaos_engine_readme.py --write` (repo-only) last when editing `harness/`, and test `.gitignore` bytecode rules under `env -u PYTHONDONTWRITEBYTECODE -u PYTHONPYCACHEPREFIX`. Pipeline independent `PDCA-(k+1)` leads/closeout event-driven (zero idle gaps). One mega PR per cohesive scope; `tool.py pre-pr` + targeted tests. Verify GraphQL `closingIssuesReferences` post-create (zero closing verbs adjacent to non-closing issues, even negated). Fresh-context adversarial reviews: `1x` ordinary reversible, `2x sequential` public-contract/security/hooks/installer/auth/migrations/irreversible/outbound/money/secrets (never parallel, max 2/PR; post-R2 delta re-check, never R3). Batch-triage threads/bots/CI. Merge cleanly as a standalone command (never arm `gh pr merge --auto`; bare `gh pr merge <N>` with no strategy flag and no `-d / --delete-branch` on `merge_queue`, else `--merge --match-head-commit <sha>`). Verify live `MERGED`/`mergedAt`, then two-step Delete Guard `#489` cleanup (`git fetch` + FF primary pull first, then separate `git worktree remove` + `git branch -d`; run `git restore` on any non-ephemeral tracked `.chaos-engine-state/` files first, `--force` only when `?? .chaos-engine-state/` is sole entry, never `rm -rf .chaos-engine-state/`, batch `#7343` refusals at close) before killing each lead.
- **A (Closeout, RSI & Learning Session):** One root-owned session per final delivery wave (never delegates/intermediate pushes): deduplicate lessons vs open/closed issues, file net-new upstream RSI issues, land Learning Session PR (`skip-release-notes`; bare `gh pr merge <N>` on `merge_queue`, else `--merge`), sync ChaosBrain (`vault lint` `ok: true`), confirm zero orphan `mempalace_fast_mine.py`, feed next iteration.
- **10-host parity:** 8 hook-integrated hosts (`UserPromptSubmit`/`PreInvocation` hint + `SKILL.md`); 2 bots Grok Bot & OpenBot (`bot-entry.md` + `tool.py entry` + `keywords.json`).

## Orchestrator Parallel Implementation Protocol

Opt-in when the owner explicitly invokes orchestrator / parallel-implementation mode (`act as orchestrator`, `ask as orchestrator`, `work as orchestrator`, `orchestrator in parallel`, `orchestrator parallel`, `parallel implementation mode`, `orchestrator mode`, or `tool.py entry --full --orchestrated`). **`single` strictly remains the default execution mode across all 10 supported hosts** (8 hook-integrated hosts + Grok Bot & OpenBot) whenever orchestrator mode is not requested or is negated (`do not act/ask/work as orchestrator`, `single mode`).

1. **Full In-Scope Backlog Grooming + ChaosBrain Wiki Rehydration → kill PO:** Groom all active in-scope repositories (**active 12-repo list:** `chaos-engine`, `chaos-terminal`, `chaos-hub`, `chaos-control`, `chaos-vr`, `shaft`, `AutomatestHQ/docs` [formerly `shafthq.github.io`], `AutomatestHQ/.github`, `automatest-brain`, `automatest-website`, `chaos-cut`, `omg-brain`; **retired-from-PDCA repos excluded from future PDCA rounds:** `AutomatestHQ/automatest-shop-demo`, `AutomatestHQ/automatest-selenium-webdriver-course`) + rehydrate ChaosBrain business/product/feature-list wiki notes & gap research + expand/deduplicate issues grounded against live `origin/<default>` (`>= 5` self-contained high-value epics per active product/app/content repo, flagging `.github`/satellite/archive repos explicitly rather than inventing filler), then **kill the PO analyst subagent before spawning any Delivery Lead**.
2. **Persistent Resource Watcher & Local Coding Env Alignment:** Keep a persistent Resource Watcher via `tool.py spawn-gate` stepping up concurrency `2->3->4->max safe`, enforcing the heavy-build mutex (`$(tool.py spawn-gate --lock-path)`), and completing read-only Local Coding Environments Alignment (`profiles/orchestrator.md#local-coding-environments-alignment`, carrying `local_coding_env_policy` in delegation briefs).
3. **Disjoint Parallel High-Intelligence Delivery Leads + Optional Owner-Proxy PO:** Zero overlapping repos/files across concurrent workstreams; delegate each stream to a parallel high-intelligence Delivery Lead explicitly authorized to delegate coding, testing, fresh-context adversarial reviews (`1x` ordinary / `2x` sequential, max 2/PR), and read-only specialist consultations. When explicitly pre-authorized by the owner for unattended runs, an optional **Pre-Authorized Owner-Proxy PO** resolves owner-gated product/UX choices (prioritizing end-user value & extended functionality; NEVER relaxing ethics, secrets, or lockscreen/security rules).
4. **Caliber v2.1 UI/UX & Anti-Contract-Theater Real E2E:** Enforce Caliber v2.1 UI/UX standardization across UI/web/mobile/desktop/SVG/report surfaces and mandatory real end-to-end user journey tests (blocking contract-only closure of UI/runtime epics and stubbed `ok: True` handlers).
5. **Review & Merge Discipline:** `1x` ordinary or `2x` sequential fresh-context adversarial review (never parallel, max 2/PR) → standard `--merge --match-head-commit <sha>` or bare `gh pr merge <N>` on `merge_queue` repos (never `--auto`).
6. **Configurable `X`-Cycle PDCA (default `3`, lifting cleanly to requested `X`, e.g. `5`):** **PDCA-1** closes existing open PRs & reachable issues + RSI + Learning Session; **PDCA-2..X** deliver prioritized groomed epic waves + prior-cycle RSI → final ecosystem green + Terminal Learning Session.
7. **Enduring Owner Principles, CalVer Release & Mandatory Post-Cycle Dual-Device APK Sideload Closure:** Favor *more is better* in features/polish/E2E coverage, *less is better* in code footprint (`caveman=ultra`, `ponytail=ultra`), and high end-user value. At the end of every full PDCA cycle, complete the CalVer APK build/release for all 4 apps (`chaos-control`, `chaos-terminal`, `chaos-hub`, `chaos-vr` as `v<MAJOR>.<YYYYMMDD>.<INDEX>` via `tool.py release` + `RELEASE_META.json`), upload to Drive when applicable, update local daemons, and sideload all 4 APKs to both **Samsung Galaxy S26 Ultra** (via Chaos Control) and **OnePlus 13** (via `adb` until Chaos Control works reliably on OP13, then via Chaos Control), verifying live daemon-to-mobile linkage E2E, plus safe non-force stale worktree pruning (`tool.py worktree prune-stale`).

## Harness program

Skip planning questions only when the owner explicitly asked for unattended planning.

Program: epic plus native sub-issues; one orchestrator; local implementers; two reviews ([delivery cycle](delivery-cycle.md)); one Learning Session after the epic's in-scope pull requests merge. Unchanged overlay files are an invalid Learning Session skip only after a confirmed delivery. Sub-issues do not re-ask attendance. Each implementation PR names its unittest module. Close only when every sub-issue is merged or explicitly dropped on the tracker.

## 4. Implement, check, review, deliver

Rule every open design choice on the issue before the first implementing commit. A ticket that reaches code still choosing between candidate fixes converts that choice into review rounds. Before committing any subagent's work, and before reviewing or shipping any nontrivial diff, file deferred/out-of-scope/adjacent-finding/follow-up items.

Complete approved scope. Run the local tests, self-accept, then follow [delivery cycle](delivery-cycle.md): review 1 with the push, reconcile, then review 2. Do not start both reviewers in one step. A CI-only repair on the final watch does not start a third reviewer. Squash merge, merge queue, and the required-check gate are in [§7](#7-push-pr-green-merge-compact). Triage automated CI, annotations, bots, and PR comments; batch-fix applicable findings.
Never push one tip per micro-fix when fresh-installer paths are implicated ([how](workflows/10-pr-scope-check-h-pr-scope.md#tip-churn-preflight-batch-micro-fixes)).
Do not stop behavior work for per-step commits, tests, reviews, PR-body updates, or delivery receipts.

After the implementation batch is ready, resolve repository identity from the
active worktree, bind the full `HEAD` SHA and branch, push, and create or update
the PR with an explicit base. Persist its `baseRefName`, PR identity, and
`closingIssuesReferences`. Keep nonempty `## Summary`, `## Checks`, and
`## Continuation` sections current for the delivered head.
On pull request 6913, a body-only edit does not re-run PR Gate Summary or
Release-note governance. `pr-gate.yml` has no `edited` type.
`release-note-governance.yml` includes `edited`, so a body-only edit does
re-run Release-note governance.

### Riskiest assumption (before merge)

Name the riskiest assumption and one targeted test, or `N/A`. The body gate rejects a missing `## Riskiest assumption` section. Dependabot is exempt.

### Human PR open checklist (before first push)

Human-authored PRs fail Release-note governance without a classification label.
Language-specific static-analysis rules come from the active profile's
playbooks. Before the first push of **any** human PR:

1. Apply exactly one classification label in the same `gh pr create` step
   (`breaking-change`, `enhancement`, `bug`, or `skip-release-notes`).
   Governance reads live PR labels when the event payload has none.
   Docs, skills and harness-only PRs take `skip-release-notes`. A supplemental
   label (`dependencies`) is not a classification. If
   `gh pr edit --add-label` or `--remove-label` fails (a Projects (classic)
   GraphQL error), use REST `gh api -X POST` (or `-X DELETE .../labels/<label>`)
   on `repos/<owner>/<repo>/issues/<n>/labels`, then push a commit (a rerun
   keeps the old labels).
   A `chaos-engine/` push runs the portable-core path check first.
2. Confirm the active profile's language rules (for example exhaustive
   `switch` defaults) before the first push.
3. When editing ChaosEngine `SKILL.md` bodies: keep each skill under the
   skill-md byte budget (Agent Guidance Gate). Compress overlapping sections in
   the same PR and run `python3 scripts/ci/validate_agent_setup.py --skip-external` (repo-only)
   plus the skill's phrase-contract unit tests before push.
4. When changing `.gitignore` or `hosts.py` Memory tracking policy: update the
   `generated-assets` inventory row in
   `scripts/ci/validate_chaos_engine_readme.py` (and the README inventory it
   renders) in the **same** PR, then run that inventory's unit checks before
   push.
5. Before stacking host-parity / harness follow-ons on an unmerged scaffold
   PR: merge the scaffold first **or** absorb it into the follow-on PR and
   close both together.
6. Prepare the next PR in its own `git worktree`. `git switch` with a dirty
   tree silently carries edits onto the wrong branch.

## 5. Docs, catalog, and screenshots — only where real

Update user documentation and the feature catalog only for shipped behavior.
Regenerate screenshots only for changed panels. Companion-repository changes
require their own PR ([docs follow the change](docs-follow-change.md)).

## 6. Terminal Learning Session

Learning Session after every final delivery (approval, publish, final merge), unasked, before the final report. Exactly one root-owned session. Delegates and intermediate pushes never start another. Collect durable findings during work and route them there. When reflection is required, put the changed approach and focused proof on the tracker before resuming. The hook never writes issues; the agent files leftover risks and out-of-scope items with `gh` after duplicate search, then records those URLs on the terminal receipt. After delivery, a session over one hour records its terminal reflection receipt before the Learning Session.

### Learned-lessons workflow

1. Collect receipts from the root session and every delegate. Examine costs, decisions, structural changes, procedure gaps, deferred work, failed commands, dead ends, retrieval or memory use, and skill or research gaps. A clean run still gets this search; `no-durable` is the honest empty result.
2. Classify each knowledge result using [observation taxonomy](../skills/self-improve/references/observation-taxonomy.md) and [session procedure](../skills/self-improve/references/session-procedure.md) (`distill-to-brain`, `track-as-enhancement`, `both`, or `drop-duplicate`), staging via `pending-triage.json` before confirming with `tool.py retro triage` / `tool.py retro apply`.
3. Separately classify actionability as `fixed-now`, `existing`, `new`,
   `blocked`, or `no-durable`. Deduplicate repeated incidents across root and
   delegate receipts. For every unfixed problem, follow-up action, or potential
   improvement needing work, search the configured main ChaosEngine upstream
   repository for duplicates. Reuse the existing issue when it is the same
   action; otherwise open one standalone enhancement issue using existing GitHub
   authentication. When authentication or the CLI is unavailable, preserve the
   queued candidate and report its prefilled clickable enhancement URL so the
   user can open the same privacy-gated issue without reconstructing it.
4. Link the receipt ID and incident evidence in the issue, then bind that issue's
   canonical URL during `assess`. A receipt, Memory entry, Graphify flag, or old
   issue comment is evidence only and never replaces the action ticket.
5. Write the knowledge result via `<python> .chaos-engine/tool.py memory save --stdin` (portable wrapper for `memory`, default write path
   after Memory migrate), or explicitly record that nothing durable or
   actionable surfaced. Do not manufacture an issue for a genuinely no-action
   result. Do **not** hand-author `.memory/**` sidecars; never bypass a rejected
   save by editing JSON/markdown under `.memory/` directly. Non-private Memory
   objects and relations are source-controlled: commit them on the task branch.
   Secrets never enter `.memory/memory`; they stay in `.memory/private/`
   (gitignored).

Promotion, orchestrated-runtime membership, nightly recovery, workstation machineId, and `repair-or-revert` stay in
[installer-program.md](installer-program.md#playbook-promotion-and-orchestrated-runtime).

## 7. Push, PR, green, merge, compact

- A large delivery (more than one module, or more than one issue) opens a
  draft pull request on the first commit and pushes again after each locally green slice.
  The draft stays a draft until that exact head is green and the
  required reviews have passed. Never arm `gh pr merge --auto`; merge only once
  that exact head is green, required reviews have passed, and review threads are resolved.
  A one-file reversible fix is not a large delivery.
- After the implementation and Check/Act batch, push the branch and open or
  update the agreed PR shape with a
  description that lists each sub-item and its commit. Keep that description
  current as later commits land.
- Verify `closingIssuesReferences` after opening: GitHub matches closing words
  even inside negated or illustrative prose, so partial work says `Related to
  #N`, never a closing keyword adjacent to an issue number. If it lists an issue
  this PR does not fully resolve, unlink it from the PR's Development sidebar.
- Merge only within granted authority. A companion PR in another publishing
  repository needs its own authority.
- Compact after a confirmed merge if the host supports it.

### PR-merger workflow: watch, fix, confirm

The entrypoint makes this a duty. The terminal states are merged, red,
conflicting, and stale; a watcher observes only green and red.
The Stop hook blocks while a pull request is open and this session has not
recorded `gh pr merge`. That includes an active delivery goal whose pull
request was already open, and a session that only pushes new commits.
`delivery-status` does not clear the block. A delivery goal keeps babysitting
until that merge.
When attendance is fully unattended (default) or the owner says babysit and merge it when green, follow this PR-merger workflow (watch, fix, confirm).
Never arm `gh pr merge --auto`. Merge only once that exact head is green,
required reviews have passed, and review threads are resolved, not while the
pull request is still a draft or the head is red. A pending check is not
success. `gh pr merge` is refused until then, including when `--auto` is
present. Bundled `pr-babysit` forbids merge; do not copy that rule into ChaosEngine and do not edit the bundled skill in place.

When an open PR branch falls behind `origin/<default>`, check branch rulesets for `required_linear_history` (`gh api repos/<owner>/<repo>/rules/branches/<default> --jq '[.[] | select(.type=="required_linear_history")] | length'`). When absent (including `merge_queue` repos), sync with a clean 2-parent merge and regular push (`git fetch origin <default> && git merge --no-edit origin/<default> && git push`) instead of `git rebase` + `--force-with-lease`; `secret_guard` stays strict on unapproved force-pushes.

When the base branch ruleset includes a `merge_queue` rule, enqueue with
`gh pr merge <literal-number> --repo <owner/repo>` (one literal PR number per call — never a shell loop variable like `gh pr merge "$pr"`, which the PreToolUse merge guard rejects before shell expansion) and pass neither a strategy flag (`--merge`, `--squash`, or `--rebase`) nor `-d` / `--delete-branch` (GitHub CLI rejects `--delete-branch` on merge-queue branches);
the merge queue owns the method. Query live merge-queue entries via `gh api graphql -f query='query { repository(owner: "<owner>", name: "<repo>") { mergeQueue(branch: "main") { entries(first: 20) { nodes { position state headCommit { oid } pullRequest { number } } } } } }'` (do not use `gh pr view --json mergeQueueEntry`, which `gh` rejects as an unknown JSON field). Otherwise merge with `gh pr merge <literal-number> --merge`
(this repository allows only merge commits; squash merges and rebase merges are
disabled).

After **you** merge a PR that changes `chaos-engine/`, rebuild the
live overlay from the new `origin/<default>` on the **primary checkout**:
Run each command on its own line. Do not join them with `&&` (PowerShell 5.1 rejects it).
`git fetch origin <default>`
`git merge --ff-only origin/<default>`
`python3 .chaos-engine/bootstrap.py --project . --repository <configured-upstream> --branch <default>`
(in a primary harness source checkout, prefer `python3 installer/bootstrap.py --project . --repository <configured-upstream> --branch <default>` # repo-only; if an older installed overlay fails with `CE-UPGRADE-FAILED` / `MAX_SOURCE_BYTES`, re-run upstream `installer/bootstrap.py` or `install.sh` directly)
and `python3 .chaos-engine/install.py doctor --project . --agent-summary`. If user-scope runtime (`user-receipt.json`) is active in the harness checkout, refresh it via `--scope user` as well. Reload host hooks and skills before the next turn so work builds on the merge. Do not call
`install.py install` without `--source` and `--commit`. Replace
`<configured-upstream>` with the adopter repository from installer identity.

Owner-authorized history correction and non-protected gate waivers:
[installer-program.md](installer-program.md#playbook-promotion-and-orchestrated-runtime).

1. **Clear every GitHub comment before acceptance.** Read and address every open
   review thread, inline review comment, conversation comment (`gh api repos/<owner>/<repo>/issues/<n>/comments`, including review-bot auto-pause/commit-limit notices such as `@coderabbitai resume`), check annotation,
   and bot finding (including code-quality and security bots). A green check is
   not evidence that its comments were handled. Reply or resolve only after the
   finding is fixed, ruled non-applicable with evidence, or filed as explicitly
   approved follow-up work. Re-query GitHub after the final push and require zero
   unhandled comments before continuing.
2. **Require the exact head to be fully green before acceptance.** Every required
   and protected check must be complete and successful for the bound head SHA;
   pending, red, conflicting, or stale is not green. Apply only the exact-head,
   non-protected waiver rules above.
3. **Run final holistic acceptance last.** Do not execute final holistic
   acceptance until the current exact head is fully green and no bot finding,
   review thread, inline comment, conversation comment, or annotation remains
   unresolved. Map the approved initial plan and every closing ticket to the
   user-facing affected flows. Re-read the original tracker or epic body (not a
   later summary): every Functional Requirement, Success Criterion, and GitHub
   sub-issue in that initial scope must map to live files and a merged or
   ready PR. Do not arm auto-merge while any in-scope sub-issue is
   open, any FR/SC is unimplemented, or this PR would close an epic that still
   has dropped scope. Never run `gh pr merge --auto`. If the base ruleset has
   `merge_queue`, enqueue with `gh pr merge` and no strategy flag; otherwise
   run `gh pr merge --merge` only after required checks are green and review
   threads are resolved, and only once scope is complete. Owner-reduced scope counts only when the tracker body
   itself records the drop. Remaining work becomes new sub-issues before merge;
   it does not silently vanish. This is the final assurance action before
   merging. If the head or remote feedback changes afterward, the receipt is
   stale: clear only that new observable state, then run one replacement
   acceptance against the new exact head. Unchanged state never triggers a retry.
#### Merge safety

Before merging: one `Fixes #N` → one open PR (close twins); all in-scope commits
on the **remote** head; never arm `gh pr merge --auto`; merge at most one PR at a
time per overlapping product path. On overlap, wait until the earlier PR merges,
then merge `origin/<default>` (merge commit, no force-push) into the later PR and
re-verify before merging. If the later merged first and the earlier is `DIRTY`,
merge `origin/<default>` into the earlier and re-verify — never a second `Fixes`
PR. Non-overlapping paths may merge in parallel once each is green and reviewed.

4. **Merge** only after that acceptance remains current, the reviews are done, their comments are applied, and the required checks have passed. A skipped or neutral check outside the required set does not block. A failed, cancelled, or pending check blocks when it is required and when no check is marked required. An unmarked skip blocks. An empty check list is not success. A pending check is not success. `gh pr merge <n> --merge --match-head-commit <sha>` (or `gh pr merge <n>` with no strategy flag when the base branch ruleset includes `merge_queue`) is refused while a required check has not finished, a required check is not success, no check is marked required and a failed, cancelled, or pending check remains, or a review thread is unresolved. `--auto` does not bypass that refusal. Never force.
5. **Watch** with `python3 scripts/agents/watch_pr_checks.py --pr <n> --until-merged --digest` (repo-only)
   until merged or a red fix is pushed. One line on GREEN, RED, or MERGED.
   No second poll. Reject a `gh run view` loop and a second watch while one task is pending.
   Never pass `--admin` (except `#1234` verified receipt: [pr-delivery-workflow.md](../skills/ci-cd/references/pr-delivery-workflow.md)). Resume text: `scripts/agents/unattended_delivery.py`.
6. One status channel. It reports `DIRTY` and `BEHIND`.
   Do not add `gh pr view` beside it.
7. **Fix** red checks, failed tests, review comments, and bot findings on the
   branch, or merge the fetched configured upstream default branch for a
   conflict or stale head, then return to watch. Never force-push away
   owner-visible history. Any new push restarts the comment gate before
   merging. Static-analysis `ACTION_REQUIRED` (≥medium, any category)
   is unit red ([gate](workflows/11-tdd.md#static-analysis-action_required-gate),
   [Complexity](complexity-gate.md)); never merge on it.

Unresolved `reviewThreads` and actionable code-quality bot comments (`tool.py pr triage <n>`) block merge. Triage all threads, bot findings, and CI checks in one batch; apply genuine fixes in a single commit/push, reply with the commit SHA, and run `resolveReviewThread` before returning to the watch. Purely informational status/coverage badges (`codecov`, zero-finding summaries) do not block merge.
8. **Confirm** remotely that `mergedAt` is non-null; queued is not merged.
   Learning Session runs only after that `mergedAt`.

#### Nightly full-matrix autoclose

Nightly trackers on `E2E Tests` and `Local E2E Tests` auto-close only when
those workflows succeed with `jobs=all`. A targeted workflow_dispatch must not close them.
A merge-time close and a manual `gh issue close` are not that proof either.

## 8. Report

Report what shipped, what was deferred and why, what remains open, and any
surprise worth flagging. State only verified facts.

## Work GitHub — planning and tracking

Read this half before work starts. Return to the [delivery playbook](work-github-playbook.md) for review, learning, CI, and merge.

### Pattern step (before triage)

Start by asking what the failing signal shares with work already filed. Search
open and recently closed sibling trackers that carry the same signature or
workflow, and record them on the tracker. The Related failures field is either
those issues or the exact words `none found`.

```bash
python3 .chaos-engine/tool.py siblings nightly-failure:e2e-tests
```

`tool.py siblings` prints the `gh issue list --label nightly-failure:<workflow>`
query and any rows `gh` returns. Do this before classifying a new root cause.

### 0. Ground the scope before asking anything

Never ask a question the repository can answer. Before the first question:

- Read every target issue, including linked and deferred items.
- Check merged work and linked companion PRs that already cover scope.
- List open issues and PRs in every repository in play.
- Re-ground each item's file location with the current code, not stale issue line numbers.

First grounding table, recorded before the plan: issue state, closing PRs, and one live-file contradiction check.

| Check | Record |
| --- | --- |
| Issue state | Open or closed, plus `state_reason` |
| Closing PRs | Each PR GitHub reports as closing the issue, plus merged or open |
| Live-file contradiction | One current-file check that can falsify an issue claim |

A partial-slice merge (`Related to #N`, not `Closes #N`) must leave remaining-acceptance plus the next RED on the issue before the next writer starts.

When the owner names orchestration, grouped PRs, and kill-after-merge, that named grouping is the stream count. Do not rediscover closed children as new streams.

Issue-backed plans must be copied onto the GitHub issue before the first implementing commit. A host-local `plan.md` is not enough.

Only then ask about a decision the user alone must make.

### 1. Keep asking follow-ups until decision-ready; then go unattended

During planning, ground first. Never ask what the repository, retrieval stores,
or authoritative docs can answer. Then ask every material question, and keep
asking follow-ups until the plan is decision-ready. A plan that skipped those
questions is incomplete.

Ground remaining owner-only decisions: branch/PR shape, merge authority, and any
truly ambiguous scope. The default is one branch/worktree, linked subtask issues, and
one PR per related group; for genuinely disjoint work, offer a separate branch+PR per item looped sequentially.

After the owner approves the plan, go completely unattended. Do not ask the user
for implementation clarifications or for permission already granted. If execution
hits ambiguity, dispatch a consultant agent (read-only, independent) and take
its guidance. Absorb owner-initiated mid-flight requests.

### Attendance mode (ask once at plan approval)

During planning — next to validation-scope and terminal adversarial-review
questions — ask the owner which **attendance mode** to use for the approved plan:

| Mode | Behavior |
| --- | --- |
| Interactive | Ask often for decisions and guidance. |
| Moderate | Ask on material forks; otherwise proceed. |
| **Fully unattended** (recommend + default) | Implement, fix CI, babysit, and **merge when green** without re-asking merge permission each time. Quiet adaptive follow-up; notify only on material change or HALT. |

Record the choice on the tracking issue / plan. If the owner skips the question,
assume **fully unattended**. After plan approval, do not wait for a separate
"merge it?" decision when CI is green and merge authority was granted (or
implied by unattended / babysit / process-owner).

#### Unattended persistence (compaction is not stop)

These rules live in the portable overlay so every host keeps them after
compaction. Do not treat a compacted context as a session end.

- After plan approval, stay fully unattended until every in-scope ticket is
  merged or closed, or the owner names a true HALT. Compaction is not stop.
- Do not run `gh pr merge --merge --auto`. Never arm `gh pr merge --auto`. Watch until required checks pass and review threads are resolved, then enqueue a `merge_queue` ruleset with `gh pr merge` and pass no strategy flag (`--merge`, `--squash`, or `--rebase`), or otherwise merge with `gh pr merge --merge`. This repository allows only merge commits. A skipped or neutral check outside the required set does not block. A failed, cancelled, or pending check blocks when it is required and when no check is marked required. An unmarked skip blocks. An empty check list is not success. A pending check is not success. No unguarded force.
- Do not weaken or delete tests to reach green.
- **Head-SHA review binding & HTTP 422 workaround:** every PR verdict binds to the exact head SHA (any new push voids prior approval). When multiple bots share one authenticated GitHub account, formal `APPROVE`/`REQUEST_CHANGES` reviews fail with HTTP 422; post a `COMMENT` review whose first line starts with `APPROVE` or `REQUEST_CHANGES` and cites the head SHA.
- **Merge-only re-review checklist:** after syncing the base branch into an approved PR, verify two parents (approved SHA + current base), byte-identical feature files, and no dropped `CHANGELOG` entries or tests.
- Push the self-accepted head and start review 1 together, on the host
  **most-intelligent** subagent, never the local mechanical model. The
  reconcile push starts review 2 with CI. Do not start both reviewers in one
  step. An unchanged head gets at most two reviews. A CI-only repair does not
  start a third reviewer ([delivery cycle](delivery-cycle.md)).
- Nightly tracker autoclose and prove-close dispatch live in the
  [delivery playbook](work-github-playbook.md#pr-merger-workflow-watch-fix-confirm).
  Targeted `jobs` values must not close full-matrix trackers.
- Full-suite-only failures (pass alone or in a small `tests=` selection): before bisecting,
  scan the same run for in-JVM unit tests of that subsystem failing with `TimeoutException`.
  That signals shared-executor starvation (e.g. CDP handlers on virtual threads), not order.
  Pick `tests=` globs with `pkg/**/*Test*`; `pkg.*` skips subpackages.
- Before closing out a nightly fix, list open `nightly-failure:` trackers (`gh issue list -l` per
  workflow) and match their failing test lines; one root cause often breaks local and cloud jobs.
  Link each with `Related to`, then confirm each owning workflow with its own run.

#### Mid-session realignment: named HALT conditions

HALT and ask when a new request changes the agreed branch, PR, or merge-authority
shape; cannot be grounded in current code (say what you searched); conflicts
with work in flight (surface the conflict and two options); needs merge
authority that was never granted; or a new request contradicts the approved
plan. Otherwise absorb the request into the owned plan.

### 2. Branch and track

- Fetch and prune, then branch from the checked default branch (`main` is not
  universal; companion documentation repositories use `master`).
- Track every sub-item plus docs, skill updates, the knowledge-store disposition,
  any structural change flagged for the existing maintenance owner, push, PR,
  and merge. Update task status as work proceeds; ordinary tasks never refresh a
  derived store.
- Keep one issue as a work stream; only dispatch independently scoped work.
- Linked-worktree `python3 -m unittest tests.scripts...` can import the primary
  checkout copy of the test module. The empty cwd entry (`sys.path[0]`) beats
  `PYTHONPATH`. PYTHONPATH alone is not sufficient while cwd is another
  checkout. Run `scripts/ci/worktree_unittest.py --worktree <worktree> <tests>`,
  or `cd <worktree>` before `python3 -m unittest`. A single file can still be
  run as `python3 <worktree>/tests/scripts/<file>.py`.
  CI on the PR branch is the source of truth.

### 3. Work items in dependency order, front-loading risk

Test the least-understood, highest-risk premise first. Scout architectural or
data-model decisions yourself. Delegate only a concrete spec that names the
files, precedent, exclusions, focused test, and validation command.

For consequential or multi-file work, follow the executable-specification
template in [consult-first](work-github-playbook.md#consult). Record the completed
executable-specification matrices on the target GitHub issue comment before the first
implementing commit.

### 3b. Tracking issue + one-issue-per-subtask (mandatory default for new work)

For every substantial request, analyze and plan before landing code, then open a
`Tracking: ` issue. If an existing issue later needs phasing, rename it to `Tracking: ` while retaining its title. Give every subtask a real linked issue and list each under `## Tracking` as a checkbox. Related subtasks share a PR whose body contains one
`Closes #N` line per completed subtask, never the tracker. On each merge, update
the tracker checkbox and post a progress comment with the shipped PR link and
remaining work, so the tracker is a current status page. After every checkbox is
checked, post a final summary comment and close the tracker in the same session.
Mark only file-disjoint concurrent tracker items `[P]`.

One issue owns one actionable problem or improvement. Do not consolidate separate
actions into a receipt, tracker comment, umbrella bullet, or existing issue: those
may link the standalone issue, but they are not its replacement.

#### Example `gh` invocations

```bash
gh issue create --title "Tracking: <feature/program name>" --body "<summary and tracking checkboxes>"
gh issue create --title "<Subtask name>" --body "Subtask of #<tracker>. <scope>"
gh pr create --title "<group summary>" --body "Closes #<subtask-one>\nCloses #<subtask-two>"
gh issue edit <tracker> --body-file updated-tracker-body.md
gh issue comment <tracker> --body "Landed via PR #<pr>. Remaining: #<subtask>."
gh issue close <tracker>
```

### 3c. GitHub sub-issues + CE program epic auto-close

CE program epics (currently, or any issue labeled `ce-program-epic`) track
delivery through **GitHub native sub-issues**, not checkbox prose alone.

- File each subtask as a real issue and attach it as a sub-issue of the epic.
- Delivery PRs close **children only**: one `Fixes #<child>` / `Closes #<child>`
  line per completed subtask. Never put a closing keyword on the epic number.
- Before merge on any child or tracker PR, re-read the epic's
  initial scope and confirm every related sub-issue is merged or explicitly
  dropped on the tracker. Never run `gh pr merge --auto`. If the base ruleset
  has `merge_queue`, enqueue with `gh pr merge` and no strategy flag; otherwise
  run `gh pr merge --merge` only after required checks are green and review
  threads are resolved. One green PR must not close or imply
  the epic is done while in-scope children remain open or unimplemented.
- Workflow `.github/workflows/epic-autoclose.yml` runs on `issues: closed`. It
  no-ops unless the closed issue's parent is an eligible epic **and** every
  tracked sub-issue is closed; then it closes the epic with a receipt comment.
- Follow-ons that must keep the epic open must be attached as sub-issues. An
  open issue that is only mentioned in prose (for example a later wave that is
  not a formal sub-issue) does **not** block auto-close.
- Manual dry-run: `python3 scripts/ci/epic_autoclose.py --issue <n> --dry-run` (repo-only)
  or Actions → Epic Autoclose → workflow_dispatch with `dry_run=true`.

## Delivery workflow phase gates

Maps the ChaosEngine delivery loop to **hooks** (machine-checkable) vs **skills**
(judgment).

| Phase | Guarantee owner | Hook / surface | Skill judgment |
| --- | --- | --- | --- |
| Triage / consult | Skill | — | [consult-first](work-github-playbook.md#consult), router skill |
| Research receipt | Hook when enforced | PreToolUse research-before-mutation gate | [research-receipt](research-receipt.md) |
| Implement (Do) | Hook | PreToolUse session identity, catastrophic deny, worktree | playbooks / roles |
| Check | Skill + tests | PostToolUse records outcomes | consolidated proof commands |
| Adversarial review chain | Skill | 1 for ordinary reversible; 2 in sequence (review 1 with the self-accept push; do not start both reviewers in one step) for public-contract, irreversible, or outbound; class-closing edit after a failed review 2 is proven by its named test (no third review) | [delivery cycle](delivery-cycle.md) |
| Merge | Hook | PreToolUse refuses `gh pr merge` until the required checks pass and review threads are resolved. A skipped or neutral check outside the required set does not block. A failed, cancelled, or pending check blocks when it is required and when no check is marked required. An unmarked skip blocks. An empty check list is not success. A pending check is not success. This repository merges with `gh pr merge --merge`. `--auto` is not a bypass | [delivery cycle](delivery-cycle.md) |
| Learning Session | Hook | Stop requires terminal Learning Session | [learning](../runtime/learning.py) + [self-improve](../skills/self-improve/SKILL.md) |

### Research-before-mutation (enforced path)

By default, research-before-mutation remains skill guidance so mechanical
one-file work stays unblocked.

Owners who want a hard guarantee set:

```text
export CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT=1
```

When set, `hooks/guard.py` denies **PreToolUse** stateful mutations until the
session ledger records a `research-preflight` entry. Record one with the
zero-LLM CLI:

```text
python3 .chaos-engine/tool.py reflection research-preflight --session-id "$SESSION"
```

Hosts that honor exit-2 / native deny (`HostCapability.process_exit2_honored`)
hard-block; others still emit deny payloads (see [host-parity-matrix](host-parity-matrix.md)
GAP-EXIT2).

### Delivery is merge

Implemented repository changes are not complete when the files exist only in
the working tree or on a local branch. A local commit, a green test, or an
open pull request is not completion. By default, finish the delivery:

1. Commit on a `ChaosEngine/…` branch (or a prefix/promotion branch configured in `.chaos-engine.toml` `git.branch_prefixes` / `git.promotion_branches`) taken from the fetched default branch.
2. Push that branch.
3. Open a pull request. This repository allows only merge commits (`gh pr merge --merge`).
4. Watch required checks and merge the pull request. A green local test is not
   a merge.

Stop short of that sequence only when the owner explicitly asked for a local
change, a draft, or a plan, or when a hard external blocker (credentials,
denied permission, or a required check that cannot be fixed in this session)
is stated with evidence. When the only remaining gate is an owner-only artifact this session cannot create, record `blocking: unverifiable` once and end the goal (`runtime/owner_gate.py`).

### Invariants

- Skills still own thoroughness of the eight-step receipt content.
- Hooks only prove that a preflight marker exists before mutation when enforced.
- Safety denials and session-identity rules remain higher priority than this gate.
- Learning Session Stop gate fires after every confirmed final delivery (with or
  without a failure, surprise, or owner ask). Harness lessons, findings, and potential
  enhancements are GitHub issues only. Do not write them to a local queue or
  into chat. Product lessons may report `product queued N` or `nothing durable`.
- Harness parity: lasting policy lives in the portable overlay, not one agent.

### Triage-scaled research gate

The zero-LLM phase ledger (`.chaos-engine-state/phase-ledger.json`) records
triage and phase markers without an LLM:

```text
python3 .chaos-engine/runtime/phase_ledger.py record --session-id "$SESSION" --phase triage --triage public-contract
python3 .chaos-engine/runtime/phase_ledger.py show --session-id "$SESSION"
python3 .chaos-engine/runtime/phase_ledger.py summary
```

| Triage | Research-before-mutation |
| --- | --- |
| `public-contract` / hard-to-reverse | **Hard** — auto-enforced (same deny as env flag) |
| `one-file` (mechanical) | **Soft** — never blocks from triage; also softens env flag |
| `one-module` / unset | Env flag `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT=1` only |

`doctor --json` includes a bounded `phaseLedger` summary (no secrets).

## Bigger picture first

First step of every new request. Do it before retrieve, discovery, implementation, or a patch.

### Expert requirement refinement & complexity routing

1. Treat every incoming user prompt as initially vague requirements.
2. Rephrase the request as a domain expert in that area would: goal, boundaries, constraints, edge cases, and acceptance criteria.
3. Route by task complexity ([complexity gate](complexity-gate.md) and the skill triage table). A small, bounded, reversible task goes straight to implementation and proof. A larger, multi-module, architectural, or public-contract task gets a detailed specification and plan before implementation.

### Name three things

1. The goal.
2. The larger context: architecture, prior agreements, related work, and what the comment or ticket means in that context.
3. What a narrow or local hotfix would miss.

Then choose an approach that fits that context.

### Short form

When the diff is one file and deleting it undoes the change, one line is enough: the goal, the context, and why a local patch is enough. Uncertainty means this is not the short form.

### Intake feasibility gate

Before any code, verify whether the requested acceptance state requires data or state the test account cannot produce without a state-changing write, or that mocks cannot reach on the target platform. When unsure, run a short read-only consultant check ([consult-first.md](work-github-playbook.md#consult)).

If the acceptance state is unreachable, surface it before any code and offer three options:

1. Implement what is reachable and mark the rest `In progress` with a documented skip.
2. Run a time-boxed spike.
3. Request a suitable test account.

Do not force green with an inferred or skipped assertion.

### Do not skip

A review comment, a CI failure, or wording like "just hotfix it" does not skip this step. A learning request is an initial wish ([learn from external harnesses](../skills/skill-forge/references/external-intake.md)).

This step is earlier and broader than think-first. Think-first stays required for live or external work. It is also earlier than repeat-failure PDCA, which starts after two failed attempts.

### Enforcement

Same class as the iron laws: skill judgment. Do not add a PreToolUse deny hook. Do not require `CHAOS_ENGINE_ENFORCE_RESEARCH_RECEIPT` on every request. Do not add a worker-brief field.

### Why

Push, pull-request, and CI gates run after a local edit. Repeat-failure PDCA runs after two failures. A comment can still become a line-by-line patch that misses the agreement. The case that set this rule: a request to call `configureLogger()` so FINE logs stay visible without `RemoteWebDriver` was implemented by calling it before every log line, instead of the agreement that diagnostics stay at FINE and `configureLogger()` runs at entry points (SeleniumHQ/selenium#18254).

## Consult

Triage already selected a depth past the trivial row. Name what good looks like and how the change will be proved before any edit.

### Contents

- [Full pass](#full-pass)
- [Executable specification for consequential work](#executable-specification-for-consequential-work)
- [Plan artifact destination](#plan-artifact-destination)
- [Cross-artifact consistency](#cross-artifact-consistency)
- [Constitution Check](#constitution-check)
- [New-product decision](#new-product-decision)
- [Lifecycle](#lifecycle)
- [Output](#output)

A trivial task never loads this file. If triage and the user's framing disagree about size, say so in one line and work to the larger. During planning, keep asking material follow-ups until the plan is decision-ready. After owner approval, execution is unattended; dispatch a consultant agent for implementation ambiguity. When the owner says not to ask again, or closes a decision with "you decide", do not reopen it. Dispatch a read-only consultant subagent for the remaining ambiguity and proceed on its guidance. Irreversible or externally visible actions still need explicit owner approval ([ethics card](../companions/ethics-card.md)).

A primary use of a quick read-only consultant check is the [intake feasibility gate](work-github-playbook.md#intake-feasibility-gate): before any code, confirm whether the requested acceptance state is reachable with the available test account or platform mocks without a state-changing write.

Card precedence when cards disagree: [delivery-cycle](delivery-cycle.md) wins on review and merge, [kanban](../skills/kanban/SKILL.md) wins on WIP, the ethics card wins on irreversible or outbound actions, and the ChaosEngine skill wins on routing. The deeper file wins on its own topic.

### Full pass

1. **Deliverable and proof of done.** Name the artifact and the one observation that proves it. No observation means you do not yet understand the request.
2. **Unknowns.** List what could invalidate the approach. Settle the cheapest fatal unknown first.
3. **Invariants.** Name what must not break: public API, persisted or wire format, security and trust boundaries, accessibility, error handling, performance, and behavior users already rely on.
4. **Two rival approaches.** Write both. Steelman the one you intend to reject. If the steelman wins, switch. One approach is the first idea, not a decision.
5. **Choose by removability.** When both hold, take the one that is easier to delete later. Fix the root owner of the invariant, not each symptom.
6. **The RED test.** State the focused check that fails today for the right reason, where it lives, and the command that runs it. If no check can observe the change, say what evidence replaces it.
7. **Delegation shape.** State what stays on the main thread and what is bounded enough to assign. Compare file scopes before concurrent writers.
8. **Completion gate.** State what you will run, read, and show, and who reviews it.
9. **Reflection boundary.** Resolve failure fingerprints, diagnostic/recovery actions, receipt proof, and the session-end retrospective in the matrices when repeated failure or a long session is plausible.

### Executable specification for consequential work

For cross-cutting or hard-to-reverse work, the three matrices below are mandatory. Every required cell must be resolved. Blank cells, TODO, TBD, placeholders, and guesses are invalid, even when qualified by explanatory text. Any unresolved cell blocks RED/GREEN. Every acceptance criterion and invariant must map to positive and negative proof. At least one sibling/caller omission mutation must fail. Record the completed matrices on the target GitHub issue comment before the first implementing commit.

Use exactly these names and columns, in this order. Add one resolved data row for every caller/site, every state/transition/failure mode, and every acceptance criterion/invariant.

#### Resolved caller matrix

| Site | Effective cwd/path | Runtime/version/platform | Permissions/trust | Configuration precedence | Input existence |
| --- | --- | --- | --- | --- | --- |

#### State/failure matrix

| State | Immutable ownership | Preflight | Mutation order | Mixed state | Atomicity | Concurrency | Idempotency | Recovery | Fail-closed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

#### Acceptance-to-proof map

| Criterion or invariant | Positive proof | Negative or mutation proof | Command |
| --- | --- | --- | --- |

Treat these as mandatory regression prompts when relevant:

- Effective working-directory/path resolution.
- Interpreter/version/conditional dependency marker.
- Mixed owned+unknown preflight.
- Immutable ownership.
- Atomic backup/concurrent replacement.
- Post-migration adapter/link resolution.

### Plan artifact destination

Choose the repository-safe destination before any imported design or planning workflow writes a file. For issue-backed work, persist the approved design and implementation plan on the target GitHub issue. For non-issue work, keep them transient unless the owner explicitly approves an existing operational-guidance location. Never create or write `docs/superpowers/**` in this repository; this rule overrides an imported skill's default path.

### Cross-artifact consistency

The analyze phase is read-only. Check the work item against its task list for duplication, ambiguity, underspecification, alignment with `identity.md` and the iron laws, coverage of every `FR-*` and `SC-*`, and inconsistency between obligations. Report id, category, severity, locations, summary, and recommendation. Cap the table at 50 rows. Do not modify files in this pass. The mechanical check is [intent_converge.py](../runtime/intent_converge.py).

### Constitution Check

A consequential plan on the GitHub issue includes this gate before research and re-checks it after design. Cite `identity.md` Principles and the iron laws. Pass, or fill the table. Fill the table only when a principle or iron law is violated. A passing plan may omit the table. Do not add a second constitution file. `identity.md` remains the only source of principles.

### New-product decision

An idea that would be a new product records exactly one of `decision: go`, `decision: needs-clarification`, or `decision: kill`, plus the evidence and the reason. `kill` closes the question. `go` may open a work item.

### Lifecycle

Work runs in this order. Each phase ends before the next begins:

architect -> analyze -> plan -> design -> RED -> GREEN -> refactor -> commit -> pull request -> babysit (fix review comments, failed tests, and unresolved threads, then resolve them) to green -> prove epic and tracker initial scope is complete -> merge -> terminal reflection when owed -> one root Learning Session -> final report.

The close is the [delivery cycle](delivery-cycle.md). Never force a review between earlier phases.

### Output

Report the triage result, the depth you took, and only the points that depth included. A partial pass reports partially. Do not pad it with points you were told to skip.

## Outbound send

License: MIT.

One send rule for every irreversible external send. Job skills point here. For subscriptions, plan changes, and refunds, also follow [`billing-action-verification.md`](../skills/owner-consult/references/billing-action-verification.md).
This file is not a skill and it is not always loaded.

### Rule

Default is draft only. A recorded owner standing send permission that names the channel class may send only after the shared gate passes on the exact final text.

The permission lives in the private store. It names a channel class and a date.
A later owner message revokes or narrows it. Owner-in-chat for one send is
approval for that send after the gate, not a standing permission. A standing
order about which drafts to produce is not a send permission.

Writes the permission did not name stay ask-first: form submit, share-profile,
publish, delete, purchase.

### Gate

Follow in order. These are pointers, not copied procedures.

1. Authority. Continue when a standing send permission names this channel, or the owner approved this exact send in chat. Otherwise draft only and stop.
2. Think first. [bot-entry.md](bot-entry.md) section 2a and [bigger-picture-first](work-github-playbook.md#bigger-picture-first).
3. Fit, or whether this should go out at all. Wait on flagged cases.
4. Official recipient and official route only.
5. Fact-gate every claim. Never invent. No secrets, client names, prices, or other people's personal data. If an agent drafted the text, say so in the message. List the claims that were checked and do not send the unchecked ones.
6. Two independent reviewers, neither the writer, each record PASS on the exact final text. A changed text needs a new PASS. Both run `tool.py pre-done` before sign-off ([multi-agent-pdca.md](design-review-video-checklist.md#multi-agent-pdca-loop)).
7. A review sign-off is not a send license.
8. Send only when step 1 allows. Then read back the Sent folder or confirmation, write the tracker or log row, and report the proof. Search Sent before any resend. One submit.
9. Named-exception writes stay ask-first unless the permission named them.

No personal data, permission transcript, or applicant fact belongs in this file.

### Plan mirror

`plan.sticky_comment` in the project install config (`.chaos-engine.toml`) is an externally visible opt-in. The default is false. The owner sets `plan.sticky_comment = true` with `schema = 1` to allow one GitHub comment per plan. `tool.py plan step` and `tool.py plan edit` edit that comment in place through `gh api`. They do not post a second comment. Several step changes inside 60 seconds edit the comment at most once. The body is `plan show --format md`, one Mermaid fence, and `<!-- ce-plan:TASK -->`. Secrets, configured client names, and prices are removed before the call. If `gh` is missing or unauthenticated, the command prints one warning and the plan file is unchanged. This key is the standing permission for that GitHub comment only. It is not permission to send mail or submit a form.

## External contribution tracker

Rule only. Do not land an upstream patch, a product bump, or a release from this card.

Close a contribution tracker only after all three are true:

1. The upstream change is merged.
2. The upstream project has released the change.
3. The product repository has adopted that release.

While the upstream review is stale or `CHANGES_REQUESTED`, record that check before treating the tracker as waiting on us. A pull request opened from a fork asks for the fork label. Upstream text is English only.

Enforced by [`delegation_cycle.py`](../rules/delegation_cycle.py) (`evaluate_external_contribution`).

## Progress log (every step)

### Rule

After every stage boundary (plan freeze, edit, test, push, review handoff,
SIGN, schedule), append one line to the task progress log **and** run
`tool.py checkpoint`. Use `chaos-engine/progress_log.py` or write
`checkpoints/<task>-progress.md` under the workspace root (or `$CHAOS_CHECKPOINTS_DIR`) (override with
`CHAOS_PROGRESS_LOG`). On resume, read the log before starting new work.

### Why

Session caps interrupt mid-task; chat-only state is lost. Durable step lines
let a parent re-dispatch from the last `--next`.

### Check

- Progress file grows after each step; contains stamp + step + optional next.
- Checkpoint `--budget` still governs wrap-up.

### Follow-up

[checkpoint-resume](execution-workflows.md#checkpoint-and-resume-after-interruption), [bot-entry](bot-entry.md).

## Radio silence (send guard)

### Rule

When radio silence is armed (`CHAOS_RADIO_SILENCE=1` / `true` / `full`, or
project file `.chaos-engine-state/radio-silence`), **do not** send user-facing
status, progress, or routine NEEDS-HUMAN chatter to the owner chat. Route
status to the orchestrator contact only. Owner-visible sends are allowed only
when the orchestrator or owner explicitly requests them, or for a true
human-only approval that cannot be relayed.

`chaos-engine/radio_silence.py` → `user_send_blocked()`.

### Why

FULL radio silence was breached by progress narratives in owner-visible
threads. The orchestrator is the status plane.

### Check

- Env or flag file set → `user_send_blocked()` is True; status channel =
  `orchestrator-only`.
- Bot-entry entry card mentions the guard when armed.

### Follow-up

[bot-entry](bot-entry.md), [sequential WIP](workflows/03-delegation-cycle.md#sequential-wip-one-item-at-a-time),
[multi-agent PDCA](design-review-video-checklist.md#multi-agent-pdca-loop).

## Verification-gap lens

Worked method for the second-pass adversarial review (SKILL.md, Delegation)
and for reviewing a subagent's diff before building on it. Adapted from
bmad-method's `src/core-skills/bmad-review/references/lens-verification-gap.md`
(MIT-licensed; trimmed and reworded to our scale — see PR notes for the
adoption record).

**Goal:** find changed behavior that could break without verification
catching it. Ask one question: if the behavior this change is supposed to
produce broke where it's actually used, would a test fail? Don't hunt for
correctness bugs generally — that's the rest of the review; this lens is
verification-coverage only.

### The four gap shapes

1. **Regression gap.** The changed code regresses where it's used, and no
   test covering that use would fail.
2. **Missing-adoption gap.** A place that should now use the new behavior
   doesn't — it handles the same case its own way, or not at all — and no
   test flags the omission. Qualifies only when there's a real supersession
   signal (the change's intent, a replaced sibling site, a deleted duplicate)
   *and* the local site shares the same observable contract; otherwise it's a
   refactor suggestion, not a gap.
3. **Broken-verification gap.** A test appears to cover the changed
   behavior but wouldn't actually catch a regression — skipped, flaky, not
   run in the normal path, or too weak to observe the change (mock-only,
   snapshot-only, success/no-throw checks).
4. **Unbound-check gap.** The change adds or edits a check, guard, pin or
   metric that would still pass with the thing it protects removed. Three
   ways it happens: the test declares its own copy of a pattern, threshold
   or clause the shipped artifact owns, so it verifies the copy; a metric
   whose input is absent reports that absence as a value; or the fix's own
   mechanism is unguarded, so reverting it leaves the suite green.

### The Demonstration technique

For each candidate site: name the smallest realistic regression a real
consumer would observe — invert the branch, drop the default, omit the
field, return the old error code, skip the call. If you can't name one,
drop the path; untested downstream code that nothing would actually break
is not a finding. Then find the relevant test and ask: would the
Demonstration make an assertion fail? If yes, it's verified — no finding.

### Proving a check binds

Imagining the Demonstration is right for code you are reviewing. For a check
in your own diff it is not, because the mutation is free and revertible:
apply it, run it, read the failure, revert. Mutate the shipped artifact,
never a fixture.

Weakening counts as a mutation. A rule survives deletion and dies by
addition — appending "unless time is short" leaves every pinned word in
place — so mutate by qualifying as well as by removing. Make a metric move;
one that cannot report failure is reporting its own absence.

### Evidence rules (non-negotiable)

- Read a test before claiming what it covers, runs, asserts, or misses, and
  re-open it before writing the finding rather than reporting from memory of
  having glanced at it earlier in the review.
- Before claiming no test exists, search the repository by symbol and import
  reference; expected file locations alone are not enough. A successful build
  banner alone proves nothing when the runner writes structured reports; read
  the report counts before calling anything green.
- Say what you actually checked ("none of the tests I read cover this") and
  how far you looked. An ungrounded finding gets dropped, not softened — that
  is a wider rule than the refuted bucket, which is about a finding you did
  ground and disproved.
- Don't assign severity, confidence, or priority — that's the returned-work
  triage in delegation.md.

### Trimmed review sequence

1. **Screen for behavioral change.** Non-behavioral (formatting, renames,
   type-only) → zero findings, stop.
2. **Find what changed** — output, side effect, branch, error path, schema
   shape, default, contract.
3. **Trace consumers** — direct callers, registered entry points, contract
   consumers. Stop at the nearest boundary where a test would fail or the
   next hop is guesswork.
4. **Qualify each consumer with the Demonstration, then read its test.**

### Findings shape

Each finding: `location` (`file:line`), `trigger_condition` (the gap, one
line), `potential_consequence` (what ships wrong and why the checked tests
wouldn't catch it), `gap_shape` (one of the four above, or `other` for a
genuine problem noticed in passing), `evidence` (what you actually read,
with `file:line`). An empty list is a valid, complete result — say so
plainly rather than padding with low-confidence noise.

### Shell-script verification (#206)

`bash -n` alone is a broken-verification gap for stray `\r` (CR) bytes in edited
shell scripts: lines such as `#!/usr/bin/env bash\r\n`, `VAR=value\r\n`, or
`echo ok\r\n` pass `bash -n` while failing or corrupting values at runtime.

`.chaos-engine/runtime/pre_done_review.py` checks edited `*.sh` files and any edited file
whose first line is a `sh`/`bash` shebang:

1. **`bash -n <file>`** (when `bash` is on `PATH`): reports `SYNTAX <path>: <detail>`.
2. **CR-byte growth check**: compares `git show HEAD:<path>` CR count (`0` for
   new/untracked files) against current bytes; reports
   `NEW CR BYTES <path> (<before> -> <after>)` only when `after > before`
   (existing CRLF files whose CR count did not grow produce zero findings).

Run directly with `python3 .chaos-engine/runtime/pre_done_review.py --shell-check [PROJECT_ROOT]`
(or `python3 .chaos-engine/tool.py pre-done --shell-check [PROJECT_ROOT]`), or via `mechanical_problems(obs)`
with `shell_check: True` or `shell_files` plus `project_root`/`root`.

### Related

Mobile / backend retro helpers (freeze, Blocked gate, primary time-cap, tracked NO_PUSH, evidence pin, NamedBlock by gap id): [mobile-retro-harness.md](mobile-retro-harness.md).
Public-repo client-name scrub: [client-name-scrub.md](workflows/12-windows-mobile-start.md#client-name-scrub-public-repos).

name: fix-bug-class
description: Use when a reporter names one broken path; fix the owned-path class with transactional preflight and a full version-hop matrix test, not a one-file patch.

## Fix the bug class, not the reporter path

### Rule

1. When an upgrade/install/doctor failure names one file (VERSION, budget.json,
   a host toml), derive the **owned-path set** the installer already knows
   (`receipt_owned_paths`, host adapters, overlay).
2. Repair that class transactionally (preflight → write → VERSION last →
   post-verify doctor). Do not ship a third one-off path copy.
3. Add or extend a **version-hop matrix** test that walks every supported hop
   with linked worktrees and asserts `doctor_ok` after each hop — not only the
   reporter's single path.

### Why

The same upgrade bug was patched file-by-file three times (VERSION, budget,
codex toml) before the class fix landed. Matrix coverage catches the next
sibling path before a consumer does.

### Check

`tests/scripts/test_ce_bugfix_*` / `test_ce_retro_*` matrix hops include the
new VERSION and fail if any hop leaves `doctor_ok` false or half-applied hosts.

### Verdict

A bug-fixing delivery records the symptom, the suspected cause, the
remediation, the files, the tests, and the risks. The verification verdict is
`verified`, `partial`, or `failed`. Do not write `verified` unless the original
reproduction was exercised. `failed` returns to assessment with the new
evidence. Assess and verify stay in this reference. Fix the owned-path class
still applies.

description: Use when a review needs hidden-link, needless-link, and surplus vocabulary without rewriting the repository or deleting tests.

## Untangle

Use this when a review of a change already in scope needs structure vocabulary. Do not start a repository-wide untangle.

### Hidden links

Hidden links are copies that must change together, a module that reads state another module sets, a feature split across layers, or a call order callers must just know.

### Needless links

Needless links are callers that depend on internals, stable code that imports more volatile code, a general function that takes one caller's vocabulary, or a shallow module whose interface changes with its internals.

### Surplus

Surplus is a pass-through wrapper, an extension point that nothing varies, or dead code.

### Special cases

A one-value branch, a caller-only parameter, a swallowed exception, a retry or sleep, or a disabled test is a requirement the current shape missed. A disabled test stays until a behavior test replaces it.

### Decision log

Write the fix, then the problem lines it removes. Do not start editing from the problem list. Stop at the requested change. Do not continue until nothing worth fixing remains.

### Rejected

Do not untangle a whole repository. Do not remove tests. The upstream step "remove tests that would not catch a real bug" is rejected. Iron law 3 stands: never weaken, delete, or rewrite a test to reach green.

Keep a comment that states a constraint the code cannot show.

## Field heuristics

Use only the section needed after the entrypoint's operating contract. Current
files and observations outrank this guidance.

### Investigate and debug

- Scout until every plausible caller or dependency affected by the change is
  known; use targeted search before theory.
- Answer the requested outcome. Diagnose without editing when the user asked
  only for assessment.
- Probe the real CLI, protocol, API, binary, or rendered surface before
  implementing against an assumption.
- Treat surprising output as a broken premise. Stop, verify the executing file,
  version, environment, data, and test path, then revise the model.
- Read the complete error and relevant callers. Diff timestamps, versions,
  configuration, and environment when behavior appears to change unaided.
- With multiple hypotheses, list them and run the smallest experiment whose
  outcomes distinguish them. Bisect boundaries; do not add broad logging.
- Reduce a defect to its smallest reproduction. Fix the invariant's owner and
  add the focused regression there.
- After three failed fixes for one symptom, return to reproduction and widen
  the premise search. A partial improvement may mean two defects.

### Plan and change

- Test the unknown most likely to invalidate the approach first. Estimate work
  by unknowns and blast radius, not line count.
- Fix small blockers in the direct path.
- Use a throwaway probe for high uncertainty, then discard it before TDD
  implementation.
- Match surrounding naming and idioms. Comments record constraints; they do
  not narrate code. Keep style-only cleanup separate.
- For user-facing work, verify the cheapest faithful rendering or real flow
  early; visual intent is a premise, not a final polish step.

For hard-to-reverse or cross-cutting decisions, choose one or two focused
challenges: invert the success claim, steelman the rejected design, inspect
second-order effects, run an independent adversarial review, apply five whys,
or write a pre-mortem. More techniques are ceremony unless risk warrants them.

### Verify and report

- Verify the changed behavior, nearest plausible regression, and negative path.
  Ensure the run used fresh sources and inspect real test reports rather than a
  success banner or stale artifact.
- Review delegated work per [delegation](execution-workflows.md#delegation) and the
  [verification-gap lens](work-github-playbook.md#verification-gap-lens).
- State outcome first. Distinguish observed, inferred, assumed, skipped, and
  failed work. Cite repository-relative `path:line` evidence and exact commands.
- Report a decisive failure line, not an unrequested log dump. If safe in-scope
  work remains, finish it before the final report.
- **PDCA RSI static-hygiene guards (`#1440`):** scan SVGs/HTML for LAN/private IP leaks before commit; enforce WCAG SC 1.4.11 non-text border/ring contrast for dark `#C4162A` on `#0F172A`; never call `str.lstrip("./")` on repo paths (it strips `.` from `.github` — use `removeprefix("./")` in a loop); run isolated test discovery with `python3 -I -m unittest discover` when host site-packages could mask regressions; keep non-closing `#N` references free of adjacent closing verbs (and note GitHub parses un-backticked `Closes #N` into `closingIssuesReferences`); share cross-language contract fixtures across polyglot repos; and include `(at <k>)` key provenance in `test_cards.py` assertions.

### Risk and ownership

- Reversibility sets pace; dependency count sets blast radius. Verify evidence
  for the specific state-changing action, and do not transfer authorization
  between similar actions.
- Restore any system this work breaks before continuing or handing off.
- New user input reorders explicit commitments; it does not erase them.
- Exhaustive mode adds evidence, affected coverage, and independent attempts to
  refute the result. It does not add verbose reports or repeated ceremony.

## Context economy

Owner-selectable budgets: [token budget modes](token-budget-modes.md) (`ultra-lean` | `balanced` | `deep`).

Load this when a task will make many tool calls, return large outputs, or run
long enough that context rot becomes the next failure mode. Host compaction is
the host's job. This page teaches the agent how to stay under it.

Patterns here reimplement published progressive-disclosure, just-in-time
retrieval, compaction, tool-result pruning, and spill ideas. Named sources
and licenses live in [THIRD_PARTY_NOTICES](../../THIRD_PARTY_NOTICES.md) and
RESEARCH (repo-only `docs/research.md`).

### Smallest high-signal set

Every token competes for attention. Gather only the evidence that can change
the next decision. Stop exploring when that decision is supported.

- Bound every read (`offset`/`limit`, `head_limit`, ripgrep context). An unranged Read of a `.html`, `.xml`, `.log`, or `.har` file at or above 8192 bytes, or of any file at or above 262144 bytes, is denied by [large-read deny](../rules/large_read_deny.py). A ranged Read stays allowed.
- After truncation, narrow once. Do not repeat the same broad query.
- Do not reread an unchanged input.
- Prefer a path plus a discriminating excerpt over a full dump.
- Failed CI logs: when the summary already names a fingerprint, read at most 40 lines around it; otherwise spill the log and keep path plus fingerprint ([CI status economy](execution-workflows.md#ci-status-economy)).
- Builds run in quiet mode; read pass/fail from the test-report files the build writes (JUnit XML), not from console output.
- Scope searches to source directories; never search build, cache, or IDE-sandbox trees.
- Locally run only the red test and directly affected modules; CI runs the rest.
- Doctor reloads use `--agent-summary` (four lines). Keep full `--json` for humans and contract tests.

Always-loaded host instruction files (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`,
`.github/copilot-instructions.md`) stay at or under 150 lines each, in this repo
and in every project ChaosEngine works in. Doctor's `token-economy` row warns
with the file and its line count; move detail into on-demand references.
Progress resumes from one line: `tool.py resume TASK` prints `Resume at: <next>`
first; pass `--next` on every checkpoint step.

### Spill large tool output

When a tool result is larger than the decision needs:

1. Keep the head and tail that prove the outcome.
2. Write or leave the full artifact on disk.
3. Tell the next step the path and the one fact the result established.

Do not paste multi-thousand-line logs, HAR files, or report HTML into the
transcript unless the user asked for the raw body.

The manual store keeps every sentence, fenced block, and stack frame whole.
A unit that does not fit the preview is omitted, and the preview keeps one
pointer back to the stored text. Saving that copy does not remove the original
tool result from the host window.

### Distill, then continue

- A subagent returns a distillate: what changed, what was proved, what remains.
  It does not return its transcript. Research / multi-file explore follows the
  [context firewall](context-firewall.md) (`filepath:line` + distillate only).
- Structured notes belong at session end or after repeated failure, through the
  existing learning session. They are not a running diary.
- On failure, change the premise or the discriminating observation. Do not
  repeat the same action with different wording.

### What this page is not

It is not a second agent loop, session log, or compaction engine. It does not
authorize skipping safety warnings, irreversible-action confirmations, or an
observed check.

### Zero-Truncation Multi-Subticket Self-Contained Epic Law & Ambiguous-Ask Expert Reframing

- **Ambiguous-Ask Principal Architect Reframing (`Step Back -> Analyze -> Architect -> Expert Rephrase -> Plan`):** Whenever a user shares raw thoughts, stream-of-consciousness wishes, or underspecified requirements, run `tool.py architect intake "<prompt>"` and execute all 5 framing stages before generating an implementation plan.
- **Never Sacrifice Detail for Single-Issue Character Caps:** GitHub limits individual issue bodies to `65,536` chars (`<= 59,000` target / `<= 62,000` offline broker cap). Never compress, summarize away, or omit mockups, corner cases, research ledgers, or authored `-U1` diffs to squeeze into one ticket. Instead, open 1 Self-Contained Master Program Epic + `N` Self-Contained Native GitHub Sub-Issues wired via GraphQL `addSubIssue` and `addBlockedBy` (`scripts/maint/gh_batch_api.py`).
