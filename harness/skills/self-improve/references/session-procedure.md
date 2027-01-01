# Self-improve session procedure

Procedural steps for [self-improve](../SKILL.md) (Task Observer methodology, Eoghan Henn / rebelytics, **CC BY 4.0** — [LICENSE](../LICENSE), [UPSTREAM.md](../UPSTREAM.md)). Activation, taxonomy, product track, and adopt/reject research live in their sibling cards.

## When & consent

- **Primary:** root-owned Learning Session after every final delivery (owner approval, publish done, final PR merged), automatic: diff lessons against skills, one spec issue, ONE PR (`skip-release-notes`, MERGE method; `gh pr merge` with no strategy flag if `merge_queue`, else `gh pr merge --merge` after required checks and resolved threads; never `gh pr merge --auto`).
- **Secondary:** explicit operator ask. **Not:** casual turns, or the Learning Session PR's own merge. Already-shipped lessons finalize with nothing durable. If `assess` refuses `novel_success` under the one-incident rule, still finalize durable lesson tickets without inventing a second incident.
- **Adopter & upstream:** project lessons update that adopter's pack/profile/rules. Harness lessons are redacted and filed on configured upstream (`scripts/ci/chaos-engine-upstream.txt` external-example or `CHAOS_ENGINE_UPSTREAM_REPO`) with the user's `gh` account only after machine consent (`learning_session.py consent allow` / `deny`; unknown asks once and pauses).

## How (wraps `learning.py`)

1. Classify finding (`harness` -> GitHub issue only, never local queue or chat; `product` -> `learning.py --track product` with `category`, `title`, `lesson`, `proposedChange`, `benefit`, `estimatedTokens`).
2. Never auto-install skill patches or write unverified model output into trusted memory/heuristics/skills.
3. "Nothing durable" is valid only when no actionable retrospective line remains (file actionable lines remotely first).
4. A lessons PR (title starting `Lesson`/`Lessons`) requires `## Outcome changed` stating time, defect, or failure avoided (PR body gate enforces); candidates below that bar append one line to `.chaos-engine-state/lesson-notes.log` (`record_lesson_note`). Zero-trigger retirement: [rule-retirement](../../../references/rule-retirement.md).
5. Attach the full safe-to-share markdown lessons file in-tree or in the PR body ([reflection-checkpoints](../../../references/harness-learn.md#reflection-checkpoints)).
6. Refine this protocol from traces when sessions are skipped, local writers self-review, or queue-only lessons fail to file.

Product queue example:

```bash
python3 .chaos-engine/runtime/learning.py queue \
  --track product \
  --state .chaos-engine-state/learning \
  --upstream Owner/ExampleRepo \
  --candidate .chaos-engine-state/learning-candidate.json
```

## Metrics / verify (zero-LLM)

```bash
python3 .chaos-engine/runtime/learning.py metrics
python3 .chaos-engine/runtime/silent_verify.py session-start-budget
python3 .chaos-engine/runtime/retrieve.py heuristics --top 3
python3 .chaos-engine/runtime/significance.py list
python3 .chaos-engine/runtime/skill_compress_audit.py audit --skill self-improve
python3 .chaos-engine/runtime/meta_optimize.py review
python3 .chaos-engine/runtime/draft_skill_pr.py status
```

SessionStart injects compact locators + identity body (fallback to path line under byte budget); prefer CLI over MCP. Mid-session: mark significant friction via `significance.py` only (never Task Observer). `skill_compress_audit.py` proposes diffs only; `meta_optimize.py review` is offline cadence; `draft_skill_pr.py` is opt-in only (default OFF, never auto-merge; see [meta-optimize](../../../references/meta-optimize.md), [draft-skill-pr](../../../references/draft-skill-pr.md)).

Local smoke: assert `chaos-engine/skills/self-improve/SKILL.md` exists and `learning.py queue --track harness` exits non-zero without creating `queue.json`.

## Retrospective

Write the learning retrospective only after the merge SHA exists and after subagents and monitors have exited. A non-required check must not start the note and must not be the only reason the note waits.

One closing note. The first required question is:

what can we learn from what happened so far for our harness or memory modules to avoid such failures in the future?

The answer follows Start-Stop-Continue. Each line is a behavior. The note ends with one next action.

- what happened, with the external proof
- why it happened
- continue doing
- stop doing
- start doing
- next action: one change, or nothing actionable

An owner correction, retro, failure, or reflection is abstracted and generalized to every similar learning case, deduped against `main` and open and closed issues, and filed only when something new remains. Otherwise nothing is filed, and "Nothing actionable" includes that case. Abstract it (strip host, source, and case-only tokens) and generalize it so it applies to every similar learning case before a harness change. The generalized rule is compared with `main` and with open and closed issues. If after abstraction, generalization, and dedupe nothing new remains, write no spec and say so. A surviving rule is filed under the #417 gate. A rule that covers only one source kind is generalized before filing. Worked example: `/workspace/research/generalized-learning-rules-spec-2026-11-29.md`.

An actionable line would change a later session and is not already shipped on
the default branch or already an open issue. An actionable ChaosEngine change
on the configured upstream repository needs owner approval before filing. File
it with `gh` before the note, then cite the issue URL on that line. Cite an
existing issue instead of opening a duplicate.

- **Upstream:** a ChaosEngine change (skills, hooks, installer, roles, identity,
  companions, or overlay references). File it on the configured upstream
  repository (`scripts/ci/chaos-engine-upstream.txt` external-example or
  `CHAOS_ENGINE_UPSTREAM_REPO`).
- **Private:** a change only for the project that uses ChaosEngine (product
  code, project rules, or adopter workflow). File it on that project's
  repository.

`nothing actionable` is the only close with no URL when no actionable line remains;
`awaiting approval:` (or `awaiting confirmation:` / staged `.chaos-engine-state/retro/pending-triage.json`) plus a non-empty draft is the other close with no URL.
Novel stop-doing and start-doing lines (after dedupe; skip nothing-actionable,
already-shipped, and already-tracked) default to `awaiting approval:` enhancement
drafts aimed at skill/reference embed. `SessionEnd`, `TaskCompleted`, `retro record`,
and `learning-session finalize` operate stage-first (`stage_only=True`, `allow_writeback=False`):
they never write retrospective knowledge into durable ChaosBrain (`.memory/`,
`knowledge_graph.sqlite3`, `wiki/`, `behavioral-memories.json`, `external-brain`)
or invoke `gh issue create` until confirmed via `tool.py retro triage` / `tool.py retro apply`
(`--approve-all` or per-item `--approve`/`--override`/`--drop`/`--defer`) or `tool.py retro approve --execute`.
Each draft and each harness-opened bug includes an Evidence pack from
`runtime/ticket_evidence.py` (date, tip SHA, PR/issue URLs, CI run/job URLs,
representative log excerpt, checkpoint). Missing required fields fail closed
unless the body contains `<!-- evidence-pack: waived -->`. Closing an approved
stop/start enhancement requires the embed paths listed in the issue.
Local memory, a lesson
note, and this chat note are not tracking. Do not estimate tokens, model
price, or currency in this note. A host meter and an empty local ledger are
not the same number. `session_token_usage.py` stays the ledger for local
dispatch records. Finalize does not attach it.

## Enhancements

Close the note with one Enhancements block after the next action.
Every bullet in that block starts with `shipped:`, `tracked:`, `rejected:`, or `awaiting approval:`.
`shipped:` and `tracked:` each cite one `https://github.com` pull, issue, or commit URL.
`rejected:` names a concrete reason; `out of scope`, `later`, and `separate decision` are not reasons.
`nothing actionable` belongs here only when the block has no `tracked` bullet, no unmarked bullet, and no awaiting-approval bullet.

## User-Aided RSI Closing Brief

Every RSI / Learning Session closeout must end with a scannable **User-Aided RSI Closing Brief** (`Confirmed-by: Mohab (2027-01-01)`, `#1539`) so user-aided RSI occurs automatically without the owner having to ask:

1. **Tracked Findings:** Clickable GitHub URLs for every net-new learning, bug, optimization, or follow-up filed or updated (or explicit `nothing actionable` when verified empty).
2. **`## User-Gated Decisions`:** When product, architecture, or operational trade-offs are non-trivial, delegate a read-only `owner-consult` subagent to prepare concise options and a clear recommendation. Render every undecided owner-gated choice as a Markdown table:
   ```markdown
   ## User-Gated Decisions

   | Decision | Options | Recommendation |
   | --- | --- | --- |
   | `<topic>` | `A: ...` / `B: ...` | `<recommended option & 1-line rationale>` |
   ```
   When no undecided owner-gated choices remain, write explicitly: `None — zero undecided user-gated decisions`.
3. **Approval Prompt:** Ask the owner to approve or modify the listed decisions so approved ADRs are immediately persisted on their corresponding GitHub issues and ChaosBrain.

Validation (`runtime/enhancement_disposition.py:user_gated_decisions_errors`) fails closed on any RSI closeout note missing `## User-Gated Decisions` or containing neither a populated `Decision | Options | Recommendation` table nor `None — zero undecided user-gated decisions`.

## Yield Prefilter & Claim Revalidation

When promoting heuristics from a Learning Session, mutate rules via `heuristics.apply_delta` (which archives prior epochs on `claimHash` change and resets `freshConfirmations = 0`). Confirm updated claims on an unexposed `task_key` before promotion via `draft_skill_pr.py`. Rank candidate audits with `yield_stats.evaluate_yield` (treating empty arms as `unavailable`, never `0.0`).
