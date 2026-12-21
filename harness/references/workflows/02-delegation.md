## Delegation

The only writer-selection rule is the [delegation ladder](../../skills/chaos-engine/SKILL.md#delegation-ladder). This file is orchestration, review procedure, and receipts. Do not restate the ladder.

A direct host edit is only the ladder's one-change exception.

The edit gate reads `.chaos-engine-state/delegation-receipt.json` under the edited file's project root (the directory `record --root` wrote). The session workspace receipt is not sufficient on its own.

Delegation distributes work, never responsibility. Select capability from
uncertainty, blast radius, and reversibility. Never bind policy to a vendor,
product name, or runtime setting.

### Capability levels

The delegation ladder names the writer. These words are not a second selection rule.

- Most intelligent model: the orchestrator who writes the brief, and the fresh host reviewer.
- Free model: the writer rung.
- Paid model: the fallback rung.
- Mechanical model: a smaller local model only when the brief marks the item mechanical. The `helper` adapters carry that role from [roles](../roles.md).

EXIT 0 with zero tool calls is writer failure: run that command yourself; do not retry an oversized prompt. ChaosEngine never `ft launch` / `ft serve` and never pins model ids in receipts.

### Research / explore firewall

For research or multi-file explore, prefer an isolated subagent (or host Task)
over dumping explore noise into the parent. Return contract and when-to-spawn
rules live in [context firewall](../context-firewall.md). Isolation is for context
economy (HumanLayer), not org-chart role-play. Hosts without subagents distill
in-place under the same return contract. Never treat this as always-on
observation.

### Main-thread duties

Orchestrator retains decomposition, architecture, consultation, assignment,
synthesis, integration, and final verification. Stay available to the owner
for realignment and delegate questions. Select and switch modes only through
[execution workflows](../execution-workflows.md); this file does not redefine
their criteria or writer limits. Each writer owns an isolated worktree and its own branch. Before dispatching a second writer, run the ownership and conflict checks in [parallel streams](../parallel-streams.md) and hand the brief template from that card. A `.chaos-engine` symlink stays untracked. The orchestrator alone pushes the pull-request branch. While
a writer, subagent, or required check is live, automatically follow
[orchestrator follow-through](03-delegation-cycle.md#orchestrator-follow-through); never a
heartbeat.

Treat agent lifetime as part of the assignment. Each delegated subagent runs the
same entry path as the main agent before its first action, and on exit runs an
end-of-stream retrospective in the same shape as the main agent. Collect the
writer's bounded failures, findings, and durable-learning candidates for the
root session. A delegate returns durable lessons to the root and does not open the terminal Learning Session pull request.
The root session runs one delegation retrospective after the stream merges.
Then close every no-longer-needed agent
and its descendants before moving to the next phase. Never use `followup_task`
to reactivate a completed or finished assignment; a new review round gets a new
reviewer instance.
Preserve the closed relationship as history instead of deleting it. A final
answer with an unneeded live agent is incomplete.

### Cost-aware delegation & effort scaling

[model-routing](../model-routing.md) covers tier profiles, cache-stable prefixes, quota fallback, and the strong-tier review gate. Vendor-neutral. The host names the models; this policy does not pin a vendor.

1. The Architect-Orchestrator is the most capable model at high reasoning. It refines requirements, decides architecture, writes the detailed plan and spec, decomposes tasks, selects model and effort, and oversees verification. It does not implement when it is delegating.
2. Model and effort follow the delegation ladder in the router. Do not add a second effort rule here.
3. Quota-exhaustion failover: when the active delegate exhausts usage or quota, checkpoint state and continue on the next cheapest qualified model named by the delegation ladder. Do not open a second fallback ladder.
4. Default pickup: every ChaosEngine delegate resolves its project to `AutomatestHQ/chaos-engine` unless the brief or `--project` names another repository.
5. Plan persistence: record an orchestrated multi-step plan in a GitHub tracking issue so any later agent can resume from that ticket.
6. PR model attribution: on orchestrated pull requests, report transparently in the PR description or review summary which model and reasoning effort executed each implementation wave and each independent review, with a short field note of what worked and what hit quota or stalled. Do not persist provider or model IDs into machine receipts or vendor-lock policy with this reporting.
7. Pre-dispatch canary & stall failover: before assigning real work to a free or unproven third-party delegate gateway, run a fast pre-dispatch canary (a short-timeout prompt/tool-call readiness check). When breached, cancel immediately and fail over through the delegation ladder.
8. Test-runner parallelism probe (`xdist`): before dispatching full-suite pytest runs in delegate briefs, probe `python3 -c "import xdist"`. When `xdist` is absent, run targeted local suites plus offline validators per wave and let CI run `pytest -n auto` (or run the full serial suite only once before PR creation) rather than burning ~25 min per wave serially.

#### OpenCode free-model dispatch workflow (Rung 1)

1. **Probe reachable free models:** run `opencode models` to list reachable `$0` models (or resolve a local loopback runtime via `dispatch.py resolve`) and select `--variant high`.
2. **Stage the brief inside the isolated worktree:** write each worker's brief inside its own git worktree (for example `.ce-brief.md`, kept untracked and never staged or committed) so OpenCode's `external_directory` permission guard does not auto-reject reading the brief.
3. **Record the Rung 1 receipt before dispatch:** run `python3 .chaos-engine/hooks/delegation_gate.py record --root <worktree> --rung free --free selected --effort high --brief <brief-path> --why "..."` before invoking `opencode run --model <free-model> --variant high "..."`. `--root` is the tree that will be edited. Omitting `--root` writes the receipt for the process cwd, so a `cd` into a writer worktree stores it there and leaves the parent receipt unchanged. For parallel fan-out across N isolated worktrees, either record a master brief referenced in each command or record sequentially per stream, and pass that stream's worktree as `--root`.
4. **Parallel rate-limit hygiene:** spread parallel free writers across distinct free models (or cap to 1–2 concurrent workers per free endpoint) so concurrent `--variant high` sessions do not hit a shared free-tier rate limit.
5. **Stall or complexity escalation to Rung 4:** if a free writer stalls (the delegation ladder's stall check) or fails acceptance checks on large or multi-file modules, cancel the stalled process. A non-epic stall may still try another reachable free model. An epic or high-complexity stall does not try another free model; record Rung 4 (`--root <worktree> --rung paid --free too-complex --effort low --tier cheapest --brief <brief-path> --why "<evidence>"`) and dispatch parallel cheapest-paid host subagents (lowest sufficient tier) across the same file-disjoint worktrees.

An epic or high-complexity brief skips the free rung (`skip_reason=epic-skips-free`). A stall on that stream records `free=too-complex` and does not retry free (`epic-no-second-free`). A fixer for an adversarial-review or CI-investigation report uses writer tier `high` with reason `follows-adv-or-ci-report`. Reviewers and CI analysts stay `high`, never `xhigh`; a quota miss stays at `high`.
6. **Subagent edit receipt note:** a spawned subagent with a valid paid receipt may edit. The main session still records `rung=direct` for its own direct edit.

### Delegation ladder

The only writer-selection rule is the [delegation ladder](../../skills/chaos-engine/SKILL.md#delegation-ladder). Hook hosts run it from `hooks/guard.py` on PreToolUse. Hookless clients receive it from `tool.py entry`. Do not restate the ladder.

### Orchestrator duties

Same class of standing duties: stay available, keep the live status checklist + ETA
current after every dispatch and every finished agent, group related work into
the fewest PRs that still keep one problem per issue (`Closes #N` per completed
subtask), and keep working until every in-scope ticket is delivered. Do not
treat planning, a status checklist, or one PR as session complete.

After grouping, the done condition is: every in-scope ticket is merged or
explicitly out of scope. After each chunk merges, destroy that writer: run
[post-merge own cleanup](../parallel-streams.md#post-merge-own-cleanup) for that
writer's ownership-manifest row (worktree, local branch, remote head if still
present, prune), start the next from a fresh `ChaosEngine/*` branch (or configured `git.branch_prefixes` in `.chaos-engine.toml`) off the
fetched configured default branch, update the live status checklist + ETA, and continue.
Stop only when the in-scope set is empty, the owner narrows scope, or a real
blocker needs the owner.

Same-subsystem leftovers share one PR. Split only when writers would collide on
the same files and cannot be sequenced, or when the work truly belongs to
different categories. If a delegate omitted an actionable leftover, file the
missing issue or Memory as an owner-command; do not implement the leftover work.

After every dispatch and after every subagent finishes, post or update the
**default live status checklist + ETA** from
[process-owner status report format](../process-owner-scrum-master.md#status-report-format)
so the owner can read progress without reconstructing the session. Include Task ID,
Ticket(s), PR, Scope, and ETA using emoji statuses (`✅ Done`, `🔄 InProgress`,
`⏳ ToDo`, `🚫 Blocked`), listing out-of-scope items explicitly in Scope/Status
rather than dropping them. Enhance Details with blocker notes, HEAD SHA, and
root-learning handoff (`findings` / `nothing durable`) when needed. Do not put
secrets in the report.

- **Isolated helper worktrees & merge-hotspot hygiene:** stage each helper agent in its own git worktree with a narrow brief; helpers never merge, and the orchestrator reclaims the slice after two misses. Avoid single-file parallel-PR hotspots by preferring per-PR changelog fragments (`changelog.d/<slug>.md`) or release-time assembly and glob-based test discovery over hand-maintained single-file test lists.
- **Two-option head-to-head A/B discipline:** present at most two options per A/B judgment round (run successive head-to-head rounds when evaluating three or more candidates), and swap a verified dependency only after a passing head-to-head A/B comparison.

### Independent adversarial review

Follow [delivery cycle](../delivery-cycle.md) for review 1 with the self-accept push, the reconcile push that starts review 2, the required-check merge rule, and `gh pr merge --merge` in this repository. Do not start both reviewers in one step. One subject gets at most two adversarial reviews in sequence, and an unchanged head is never reviewed a third time. Never review individual implementation steps. A pull request that changes an existing test contract, or whose CI does not run the changed surface ([UI delivery](../ui-delivery.md)), does not skip that pair. Time pressure never skips this pair.
Independence:

- The reviewer is a **separate agent instance, never the author** of the work.
- Choose a disposable review mechanism. When the host provides reliable terminal
  close, use a native reviewer subagent and close it after the verdict. Without
  reliable terminal close, use an artifact-bounded ephemeral reviewer and pass
  the exact revision or diff plus its directly required guidance as immutable
  input. It must not depend on repository shell access to discover the artifact.
  Each review records a valid receipt only when the active host
  adapter records its successful receipt, bound to that artifact. Until an
  adapter supports that receipt, obtain an independent pull-request review too;
  prose claiming the one-shot review happened is not evidence.
- The reviewer is prompted to **refute** the work — find where it is wrong,
  unverified, or over-claimed — not to approve it.
- The reviewer uses the headings `regression`, `missing-adoption`, `broken-verification`, `unbound-check`, and `verdict` from [roles](../roles.md#reviewer).
- The reviewer is handed **the exact revision under review** and a way to read
  it that does not touch the shared working tree: `gh pr diff <n>`,
  `git show <ref>:<path>`, or its own `git worktree add`. A read-only reviewer
  owns no worktree, so left unsaid it inherits whatever branch the shared tree
  happens to hold, which is routinely not the one under review.
- The reviewer's **first action confirms the revision is what it thinks it is**,
  before any finding is written. If it cannot confirm, it says so and stops. A
  search that misses because the tree is wrong returns a clean no-match, which
  is indistinguishable from a real absence and is the most confident wrong
  answer a review can produce.
- Depth scales with the pull request, matching consult triage. Each of the two
  reviewers uses correctness, reproduction, and blast-radius lenses.
- Escalate to the most intelligent model for a new subsystem, a migration, a
  dependency swap, or any decision that is expensive to unwind.
- **Same-account GitHub HTTP 422 review fallback & merge-only re-review:** every verdict binds to the exact head SHA; any new commit invalidates prior sign-off. When multiple agents share one authenticated GitHub account so formal `APPROVE` / `REQUEST_CHANGES` reviews fail with HTTP `422`, post a `COMMENT` review whose first line starts with `APPROVE` or `REQUEST_CHANGES` and cites the exact head SHA. After syncing the base branch into an approved PR, verify (a) the merge commit has two parents (the approved SHA and current base tip), (b) every feature file matches the approved SHA byte-for-byte, and (c) zero tests or release notes were dropped during conflict resolution.
- **Prove new gates red & separate `INPUT-LIMITED` warnings from processing blockers:** run every new gate on a known-bad negative fixture first to confirm it fails closed (never ship constant-`True` gates or silent per-item bypasses). When a defect is proven unfixable downstream due to raw source-input limits, emit an explicit `INPUT-LIMITED` warning with upstream remediation notes instead of loosening thresholds; defects introduced by processing always block.
