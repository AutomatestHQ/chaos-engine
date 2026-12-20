---
name: harness-learn
description: Use when repeated session traces show the git-tracked overlay should change; tune the harness in the repo, never under a user-home skill directory (`~/.grok/skills` is one host example).
---
| Section | Lines |
| --- | --- |
| Harness learn | 31 |
| Use when | 40 |
| Durable rules | 45 |
| ChaosEngine Self-Improve Master Plan | 75 |
| Reflection checkpoints | 145 |
| Significance-filtered mid-session capture | 294 |
| Silent-on-success / errors-only verify | 334 |
| SkillOpt-style SKILL.md compression audit | 369 |
| Memory provenance, trust, and quarantine | 418 |
| Evolving playbook (helpful / harmful + deltas) | 476 |
| Insight extraction (success / failure pairs) | 519 |
| Workflow induction | 562 |
| External-signal reflection | 608 |
| Prompt and skill evolution (eval-scored) | 645 |
| Harness self-modification with an archive | 676 |
| Context-rot budget and compaction | 708 |
| OpenTelemetry GenAI agent spans | 739 |
| Eval / parity fixture suite | 772 |
| Harness eval suite | 853 |
| Retro spec index | 912 |
| Lessons 2026-11-30 | 927 |
| Script first | 994 |


# Harness learn

Portable contract for tuning a git-tracked ChaosEngine overlay from repeated
session traces. Host-native collectors, TUI workflows, and `GROK_HOME` scripts
stay on that host. Do not install duplicates under `~/.grok/skills`. The same ban covers every user-home skill directory (`~/.claude/skills`, `~/.codex/skills`, `~/.agents/skills`, and the equivalent on any other host). Do not
edit bundled or plugin skills in place.

`<python>` is `py -3` on Windows and `python3` on Linux/macOS. Commands below spell `python3`; substitute `py -3` on Windows.

## Use when

The owner asks to learn from traces, retire unused harness surfaces, or turn
repeated instructions into git-tracked policy.

## Durable rules

- One repeated phrase is one action. Join the skill or reference that already
  owns the job; never recreate `learn`, `create-skill`, `self-improve`,
  `work-item`, or `pr-babysit`.
- Git-tracked targets land as a pull request. User-home skill copies are not
  a valid learning.
- Zero hits is evidence, not proof. The only copy of a job is an ask, not a
  delete. A skill other loaded skills reference is not a free delete.
- Protected bundled, plugin, and origin-tracked files are never patched in
  place. Propose a portable overlay change instead.
- Consent is per group. Unpicked options are deferred, not rejected.
- Secrets stay out of reports: names and paths only.
- The launching session waits until `report.md` and `actions.json` exist. A stop before those files leaves nothing to apply and nothing to file.
- After the report, file every kept gap on the git host, one issue per actionable problem, and land the full run record at `references/details/ce-lessons-<date>/learn-retrospective.md` in one lessons pull request. The host report and the chat summary are not the record.
- A window the report marks too narrow (fewer than 20 kept sessions, under 7 days, or a single working directory) retires nothing. Zero proposed actions is a valid report.
- Do not recreate a host skill that a previous run already retired. A slash injection that names host-only tools stays on that host.

Curation still uses [self-improve](../skills/self-improve/SKILL.md) after
delivery. Trace collection and map-reduce live in
[learn-traces](learn-traces.md).

Portable invocation (installed `.chaos-engine` only):

`python3 .chaos-engine/runtime/learn_traces.py learn --out <run-dir>`

That writes `report.md` + `actions.json` aimed at git-tracked overlay PRs, not
a user-home skill directory. `~/.grok/skills` is one host example, beside `~/.claude/skills`, `~/.codex/skills`, and `~/.agents/skills`. Host slash `/learn` adapters are thin pointers to the same
command; they must not vendor a TUI workflow into the overlay.

## ChaosEngine Self-Improve Master Plan

**Dated (Africa/Cairo):** 2026-09-08
**Base tip context:** Learning Session Stop gate after every delivery (harness parity).
**Supersedes:** 2026-09-07 optimization top-10 (landed as installer/heal/router/memory/learn program children).

Adopter products that ship a profile-specific copy (for example under
`profiles/<product>/references/`) may extend this plan with product-track
detail. This portable file stays free of product-locked tokens.

### Locked prefs

| Pref | Status |
| --- | --- |
| NO native Task Observer / always-on observation | Locked reject |
| SessionStart injects compact locators plus the identity body (path line if the file is missing or the body would exceed the byte budget); Learning Session on delivery Stop | Shipped |
| Harness parity across supported hosts via portable overlay | Shipped policy |
| One-command install/configure/update | Shipped north star |
| Caveman + Ponytail companions | Shipped |
| Issues-first; eval-gated draft skill PRs opt-in later | Locked |
| Merge commits only | Locked |
| Host same-model reviewer even when implementation is local | Shipped |

### Current ability (summary)

CE already self-enhances **harness** and **product** via dual-track Learning
Session → `learning.py` → GitHub issues, enforced on Stop after delivery.
Optimization program children closed health truth, component repair, zero-LLM
locators, Level-1 catalog, triage research + phase ledger, wake pack +
retrieve, eval-parity + portable Learning Session finalizer.

**Remaining gap:** yield metrics, token sinks on Check/Stop, once-per-task
heuristic retrieve, significance-filtered capture, SkillOpt-style compression
proposals, CLI-over-MCP iron law, periodic meta-optimize, product-track
playbook depth, opt-in eval-gated draft PRs.

### Top 10 (dependency order)

1. **Learning metrics closed loop** (queued→adopted→token delta) — LogAct-aligned; zero-LLM — ↓↓ tokens — **Reject** Task Observer
2. **Silent-on-success / errors-only verify** — HumanLayer — ↓↓↓ on Check/Stop — hooks/scripts
3. **ERL heuristic retrieve once per task** — not every turn; the heuristic stays a locator — ↓ always-on
4. **Significance-filtered mid-session capture** — deferred heavy path — **Reject** Observer
5. **CLI-over-MCP iron law** + zero-LLM catalog — ↓↓ schema tax
6. **SkillOpt-style SKILL.md compression audit** — propose only; eval gate — ↓↓ activation tokens
7. **Subagent context-firewall guidance** for research/explore — ↓ parent context
8. **Eval-gated draft skill PRs** — opt-in phase 2 only
9. **Periodic meta-optimize** over shared logs — not continuous
10. **Product-track self-improve playbook** — delivery-Stop capture; link product evals

### Waves

`S0 #1 → S1 #2,#5,#3 → S2 #4,#6 → S3 #7,#10 → S4 #9,#8`

### Governing online lessons (cite full URLs in profile companion when present)

- Context surfaces: hooks = 100% enforce / 0 context unless output; skills = progressive disclosure; keep host md lean — https://amux.io/guides/context-engineering/ ; https://capitalandcompute.net/blog/claude-code-harness-guide/ ; https://next.redhat.com/2026/07/28/building-skills-for-ai-agents-pitfalls-and-best-practices/
- HumanLayer: CLI over MCP when CLI is in training data; subagents for isolation; silent-on-success verify — https://www.humanlayer.dev/blog/skill-issue-harness-engineering-for-coding-agents ; https://www.humanlayer.dev/blog/context-efficient-backpressure
- ERL / GenericAgent / LogAct — https://arxiv.org/pdf/2603.24639v2 ; https://arxiv.org/pdf/2604.17091 ; https://arxiv.org/html/2604.07988
- SkillOpt — https://github.com/microsoft/SkillOpt
- Hooks guide — https://code.claude.com/docs/en/hooks-guide

### Reject

Always-on SessionStart full scan; continuous Task Observer; auto-merge skill mutations.

### Local trending study

The 2026-11-09 pass, its license checks, and the later proposals and cadence:
repo-only `references/details/ce-study-2026-11-09/index.md`.

## Reflection checkpoints

Reflection is a task-scoped circuit breaker, not a diary. It extends the
existing append-only session ledger with bounded structured outcomes and
receipts. Never store prompts, transcripts, raw logs or errors, credentials,
source excerpts, or user-specific absolute paths. An HTTP route such as
`POST /upload/policies` is not a filesystem path. A home directory, a
Windows drive path, and a credential assignment still fail the receipt. A
command that is only the installed reflection controller is not refused by
the operation-boundary check for words inside that proof.

### Triggers and depth

- Two attempted failures do not demand a receipt.
- The third attempted failure stops for a receipt (`third-fix`, or
  `repeated-fingerprint` when every fingerprint matches). A fourth distinct
  failure without a new receipt is forbidden. Distinct fingerprints count
  toward `third-fix` only within the last 30 minutes, so unrelated failures
  spread over a long goal session do not block it. Repeated fingerprints and
  explicit triggers count since the last receipt. The denial leads with the
  exact receipt command for this session: the controller the gate executed,
  the session id, and short flags (`--assumption`, `--alternative`,
  `--change`, `--proof`, `--outcome`). Fill them in and run it. The token is
  read from the session ledger. Do not read `reflection.py`.
- A valid receipt authorizes one following `git commit` of that fix. The
  receipt and the commit are separate commands. A combined shell does not
  hide the third failure. A Stop does not demand a one-hour terminal receipt.
  Set `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` on the command that
  creates the commit. Environment committer variables override `git -c user.*`.
  `git rebase --onto <base> <base>` is a no-op and does not rewrite the
  committer. When the intent is the commits after a revision, use
  `git format-patch <rev>..HEAD`. `git format-patch -N <rev>` writes the N
  commits that end at that revision, not the N commits after it.
- Also stop after two local/CI disagreements, repeated
  review or user corrections, repeated guard blocks, a safety incident, scope
  expansion, an invalidated premise, or an unchanged rerun.
- A diagnostic or capability probe recorded as `non_attempt` does not advance
  the counter, but it also does not clear a pending checkpoint.
- When a session exceeds one hour, SessionEnd stages enhancement and prevention notes from
  the scratch folder SessionStart created for that session and its
  subagents into `.chaos-engine-state/retro/pending-triage.json` for owner
  confirmation (`tool.py retro triage` / `tool.py retro apply`), and writes
  `report.md` without invoking unconfirmed `gh issue create`. A Stop in the middle
  of the session does not run the retrospective. Every SessionEnd report includes
  this prevention question: what can we learn from what happened so far for our
  harness or memory modules to avoid such failures in the future?

The failure fingerprint is a digest of low-cardinality fields only: phase,
target, failure class, platform, invariant, and head. Raw host error text is
never fingerprint input or ledger content.

### Checkpoint workflow

While reflection is pending, read-only diagnosis, planning/tracker updates, a
changed diagnostic experiment, and receipt creation remain available.
Implementation mutation and unchanged test reruns are blocked.

1. Reconstruct the bounded fingerprint and classify the failure.
2. State the failed assumption and challenge it.
3. Compare at least two approaches.
4. Choose one changed diagnostic experiment and improve observability if needed.
5. Run the experiment, record its outcome, route any durable learning, and
  append a validated receipt with `scripts/agents/reflection.py`.
6. Resume only after the receipt matches the exact pending fingerprint set.

The receipt schema requires `schemaVersion`, task/session identity, a trigger
enum (`second-failure`, `repeated-fingerprint`, `third-fix`,
`platform-disagreement`, `review-repeat`, `user-correction`, `guard-repeat`,
`safety-incident`, `scope-expansion`, `premise-invalidated`, or
`long-session-completion`), `failureFingerprints`, `failedAssumption`, `approachesCompared`,
`chosenExperiment`, `changedApproach`, `proofCommandOrCheck`, `proofOutcome`,
and a `durableDisposition` enum (`guidance-fixed`, `issue-filed`,
`knowledge-recorded`, `nothing-durable`, or `degraded`). An optional `issue`
must be a GitHub issue URL.
Stores and GitHub are optional: an unavailable service never prevents the
local receipt or resumption. Receipt commands do not create issues. The
session-end retrospective stages enhancement notes into `pending-triage.json`
for owner confirmation when the session exceeded one hour.

For semantic events the hook cannot infer safely, record the trigger explicitly
with (repo-only) `py -3 scripts/agents/reflection.py trigger --session-id {id} --trigger
{enum}`. Append a receipt with the short flags from the denial, or with
(repo-only) `py -3 scripts/agents/reflection.py receipt --session-id {id} --json
{receipt-json}`. `--session-token` is optional and defaults to the ledger token. Mark only a proved setup, syntax, or capability
probe by exact ID with the `non-attempt` subcommand. Portable installs use the
same subcommands through `.chaos-engine/hooks/reflection.py`.

An optional value which may start with `-` (including `--session-token`) is
accepted as `--name=value` and as a following token that does not itself start
with `--`. The regression is
`test_cli_json_receipt_accepts_session_token_that_looks_like_a_flag` in
`tests/scripts/test_guard_lifecycle.py`. Do not reimplement that parser.

For a terminal receipt, the final user-facing summary is one retrospective:
what happened, why it happened, continue doing, stop doing, start doing, and
one next action. A line-leading `Why:`, `Continue:`, `Stop:`, or `Start:`
heading counts for those four topics. The live Stop asks once after background
work has exited. A later Stop does not ask again. A valid note is still accepted.
Write the learning retrospective only after the merge SHA exists and after subagents and monitors have exited. A non-required check must not start the note and must not be the only reason the note waits.
That is the Start-Stop-Continue close (gather the facts,
name the cause, decide the behaviors, commit one action). An actionable line
would change a later session and is not already shipped or already open.
An actionable ChaosEngine change on the configured upstream repository needs
owner approval before filing. File it with `gh` before the note. A ChaosEngine
change (skills, hooks, installer, roles, identity, companions, or overlay
references) is an issue on the configured upstream repository (`scripts/ci/chaos-engine-upstream.txt`
or `CHAOS_ENGINE_UPSTREAM_REPO`). A project-only change is an issue on the
repository of the project that uses ChaosEngine. Cite each issue URL on
its line. `nothing actionable` is the only close with no URL when no actionable
line remains; `awaiting approval:` plus a non-empty draft is the other close
with no URL. Novel stop-doing and start-doing lines default to those drafts
(skill embed after owner approval). Harness-filed bugs and enhancement drafts
carry an Evidence pack (`runtime/ticket_evidence.py`). Local memory and the chat note are not tracking. Do not estimate
tokens or cost there.
[`session_token_usage.py`](../runtime/session_token_usage.py) records local dispatch
usage. Finalize does not copy that ledger
into the summary.

Leftover risks and out-of-scope items must not remain only in chat. Search for
duplicates, then open GitHub issues with `gh` (never GitHub MCP). Put those
URLs on the receipt as `trackingIssues`. Use `noDeferredOrRiskWork: true` only
when nothing was deferred and no residual risk remains. The hook never creates
issues; a terminal receipt without tracking URLs or that attestation fails.

### Enhancements

The stop hook reads only the final Enhancements block, not the rest of the chat.
A bullet must lead with shipped, tracked, awaiting approval, or rejected, each followed by a colon.
Shipped and tracked rows carry a github.com pull, issues, or commit URL.
Rejected rows carry a reason that is not a deferral phrase such as later.
Use nothing actionable for this block only when no actionable line remains. `awaiting approval:` plus a non-empty draft is the other close with no URL.
The terminal root reflection consumes the root session receipt and receipts from
every delegate created during the runtime. Delegate termination does not discard
its failures, recoveries, blockers, dead ends, or improvement ideas;
the root deduplicates them before the one Learning Session. Persist only the
minimal privacy-safe evidence and never persist provider, model, private route,
credential, transcript, or machine-local path data.

The root creates an open runtime registry before delegation. Every dispatch
atomically registers its participant before process launch. Finalization closes
and freezes the registry, then terminal reflection reads that stored membership
rather than a caller-supplied list reconstructed at the end.
Each registered main or delegate must have dispositions for its incidents or a
no-learning attestation. Only an unreachable delegate may use an explicit
unavailable attestation; absence is never treated as no learning.

### Lessons markdown on ChaosEngine improvement PRs

After a reflection or retrospective that motivates a ChaosEngine improvement
PR (skills, hooks, installer, roles, identity, companions, or overlay
references), attach the **full detailed markdown lessons file** to that PR —
committed in-tree or linked from the PR body with the complete safe-to-share
text. A compressed summary is not enough: reviewers need the reasoning,
evidence, and the concrete rule changes. Strip personal data, credentials,
client names, and prices before attaching.

## Significance-filtered mid-session capture

Module: [`significance.py`](../runtime/significance.py).
Capture **only significant friction** — corrections, repeated failures, missing
skill coverage, denials, doctor recovery — without becoming Task Observer.

### Policy

| Do | Don't |
| --- | --- |
| Soft PostToolUse / deny marks → tiny state JSON | Always-on observation every turn |
| Learning Session **drain** as deferred heavy path | Load self-improve refs mid-turn |
| SessionStart injects compact locators plus the identity body (path line if the file is missing or the body would exceed the byte budget) | Inject mark prose into SessionStart |
| Explicit `significance.py mark` for corrections | Continuous Task Observer protocol |

### State

`.chaos-engine-state/significance/marks.json` — bounded, privacy-safe notes.

### CLI (zero-LLM)

```bash
python3 .chaos-engine/runtime/significance.py mark --kind correction --note "Prefer silent verify"
python3 .chaos-engine/runtime/significance.py list
python3 .chaos-engine/runtime/significance.py drain
python3 .chaos-engine/runtime/significance.py locator
python3 .chaos-engine/runtime/significance.py filter-check --failed
```

Kinds: `correction`, `repeated-failure`, `missing-skill`, `denial`, `doctor-recovery`.

Soft hook path (guard): fail/deny only by default. Env
`CHAOS_ENGINE_SIGNIFICANCE_CAPTURE=1` does **not** enable always-on capture —
happy-path edits remain filtered out.

### Learning Session

`learning_session.py finalize` drains pending marks into the completion receipt
(`significanceDrained`, `significanceKinds`) for dual-track review.

## Silent-on-success / errors-only verify

HumanLayer harness lesson: green verification dumps rotate agents into the
dumb zone. Success must add **zero** context; failure must add **one**
actionable line.

### Contract

| Outcome | Stdout | Stderr | Exit |
| --- | --- | --- | --- |
| Success | empty | empty | `0` |
| Failure | empty | one actionable line | `2` (preferred) |

Companion pattern: doctor `--fix-next-only`.

### Portable helper

Implementation: [`silent_verify.py`](../runtime/silent_verify.py).

```text
python3 .chaos-engine/runtime/silent_verify.py session-start-budget
python3 .chaos-engine/runtime/silent_verify.py learning-session-finalize --session-id <id>
python3 .chaos-engine/runtime/silent_verify.py eval-parity
python3 .chaos-engine/runtime/silent_verify.py run -- python3 -m unittest tests.scripts.test_example -q
python3 .chaos-engine/runtime/learning_session.py finalize --session-id <id> --silent
```

Use on Check / Stop hot paths. Do not print essays on green.

### Boundaries

- Never weaken a failing gate to stay silent.
- Metrics/counters may update on success, but must not print.
- Prefer CLI wrappers over MCP for the same verification job (CLI-over-MCP iron law).

## SkillOpt-style SKILL.md compression audit

Module: [`skill_compress_audit.py`](../runtime/skill_compress_audit.py).
Offline/script audit that **proposes** bounded compress actions for skill
bodies. **Never** auto-applies or auto-merges skill patches.

### Policy

| Do | Don't |
| --- | --- |
| Propose filler/bloat + refs-split hints | Write `SKILL.md` from the audit CLI |
| Gate future apply on eval-parity + unit tests | Weekly auto-mutate live skills |
| Keep L2 discipline (&lt;500 lines) measurable | Treat propose diffs as merged |

### CLI (zero-LLM)

```bash
python3 .chaos-engine/runtime/skill_compress_audit.py audit
python3 .chaos-engine/runtime/skill_compress_audit.py audit --skill self-improve --diff
python3 .chaos-engine/runtime/skill_compress_audit.py audit --strict   # exit 1 if over L2 budget
```

`--diff` embeds bounded unified-diff **stubs** in JSON only — files stay unchanged.

The same audit checks Agent Skills `name` and `description`: `name` is 1–64
characters, lowercase letters, digits, and single hyphens, and it equals the
parent directory. An indexed skill `description` is 60–220 characters, the
same band as the skill-index parity gate. The audit script's absolute ceiling
stays 1–1024 characters and does not replace that gate. Vendor and
plugin-adapter `SKILL.md` files are included; a short adapter is not exempt,
because it can still name the wrong directory. `permissions:` is unused
ChaosEngine-only metadata. The installer, the index, and this audit do not
read it. Do not add `allowed-tools`.

### Apply gate — opt-in draft PRs

Propose-only remains the default. Draft PRs are available **only** via
[`draft-skill-pr.md`](draft-skill-pr.md) / [`draft_skill_pr.py`](../runtime/draft_skill_pr.py):

1. Explicit `--opt-in` **and** `CHAOS_ENGINE_DRAFT_SKILL_PRS=1` (default OFF)
2. `python3 scripts/ci/chaos_engine_eval_parity.py` green (repo-only)
3. Focused unit tests green
4. `gh pr create --draft` only (`--execute`); **never** auto-merge; never apply without gate

```bash
python3 .chaos-engine/runtime/draft_skill_pr.py status
CHAOS_ENGINE_DRAFT_SKILL_PRS=1 python3 .chaos-engine/runtime/draft_skill_pr.py open --opt-in
```

## Memory provenance, trust, and quarantine

Safety floor for learned ChaosEngine memory (issue 6520; AgentPoison
2407.12784). Every learned item records **origin** and **trust**. Untrusted
origins stay **quarantined** so retrieval and skill promotion skip them until a
verifier passes.

### Fields

| Field | Values |
| --- | --- |
| `origin` | `owner`, `learning-session`, `verifier`, `doctor`, `ci`, `legacy`, `web`, `tool-output`, `other-agent`, `unknown` |
| `trust` | `trusted`, `verified`, `quarantined` |
| `verifiedBy` / `verifiedAt` | set only when `trust=verified` |

Trusted origins (`owner`, `learning-session`, `verifier`, `doctor`, `ci`,
`legacy`) stamp as `trusted`. All other origins stamp as `quarantined`.

Legacy items with no provenance fields are treated as `trusted` /
`origin=legacy` on read so existing stores keep working.

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`memory_provenance.py`](../runtime/memory_provenance.py) |
| Heuristics stamp + retrieve filter | [`heuristics.py`](../runtime/heuristics.py) |
| Learning queue stamp | [`learning.py`](../runtime/learning.py) `queue` |
| Skill-promotion skip | [`draft_skill_pr.py`](../runtime/draft_skill_pr.py) `provenance_promotion_status` |
| Doctor | `learningMetrics.provenance` / `heuristics.provenance` |
| CLI | `python3 chaos-engine/runtime/memory_provenance.py summary\|stamp\|verify` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_memory_provenance_6520 -v` (repo-only) |
| PR Gate check | `memory-provenance-contract` (surface `memory-provenance`) |

### Rules

1. Retrieval (`heuristics retrieve` / `retrieve.py heuristics`) returns only
   `trusted` and `verified` items.
2. Skill promotion skips `quarantined` items until `verify_item(...)`.
3. Web, tool output, and other-agent content is never auto-trusted.
4. MemPalace / Memory notes CE does not author stay outside this stamp until a
   CE write path exists; treat them as untrusted when promoting into heuristics
   or skills (`origin=tool-output` or `other-agent`).
5. Do not write unverified model output into trusted memory, heuristics, or skills.
   Quarantined or unevidenced items stay notes until a verifier or owner confirms them.
6. Overlay retrieve (`tool.py retrieve --scope overlay`, and the default mix)
   may return a `quarantined` fact only as cited data with a visible
   `[quarantined]` label. It never loads that text into always-loaded context
   and never treats it as an instruction. Web, ticket, and design text stay
   `quarantined`. A deterministic extractor from a pinned manifest or OpenAPI
   operation is re-derived and stamped `verified`.

### Related

- Heuristics store: [heuristics](work-github-playbook.md#field-heuristics) (field guidance) · module above
- Learning Session: [self-improve](../skills/self-improve/SKILL.md)
- Harness eval suite (phase-1 peer): [harness-eval-suite](harness-learn.md#harness-eval-suite)

## Evolving playbook (helpful / harmful + deltas)

Phase-2 harness learning (issue 6532; ACE 2510.04618, Dynamic Cheatsheet
2504.07952). The heuristics store is the playbook: each item keeps
**helpful** / **harmful** counters and accepts **delta** text updates instead of
full-store rewrites. Provenance and quarantine from
[memory provenance](harness-learn.md#memory-provenance-trust-and-quarantine) still gate retrieve and promotion.

### Fields

| Field | Meaning |
| --- | --- |
| `helpful` | Non-negative count of outcomes where the item helped |
| `harmful` | Non-negative count of outcomes where the item hurt |
| `id` | Stable across delta text updates (identity is not rehashed) |

Legacy items missing counters read as `0` / `0`.

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`heuristics.py`](../runtime/heuristics.py) `record_feedback` / `apply_delta` / ranked `retrieve_top` |
| Entry-stamp verify | [`install.py`](../../install.py) `is_generated_runtime_file` (ignore `runtime/entry-stamp` only) |
| Doctor | `heuristics` summary `helpfulTotal` / `harmfulTotal` |
| CLI | `python3 chaos-engine/runtime/heuristics.py feedback\|delta\|retrieve\|summary` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_evolving_playbook_6532 -v` (repo-only) |
| PR Gate check | `evolving-playbook-contract` (surface `evolving-playbook`) |

### Rules

1. Record feedback with `record_feedback(id, "helpful"|"harmful")` — one increment.
2. Patch text with `apply_delta(id, text=...)`; privacy gate still applies; counters and provenance stay.
3. `retrieve_top` ranks by `(helpful - harmful)` descending, then `at` recency, after the provenance filter.
4. Quarantined items never retrieve, even with high helpful counts.
5. `tool.py entry` may write `.chaos-engine/runtime/entry-stamp`; doctor must not treat that as ownership drift.

### Related

- Provenance floor: [memory-provenance](harness-learn.md#memory-provenance-trust-and-quarantine)
- Feedback and deltas feed the same Learning Session disposition path as other harness lessons
- Program epic: ChaosEngine program epic Phase 2

## Insight extraction (success / failure pairs)

Phase-2 harness learning (issue 6544; ExpeL 2308.10144, ReasoningBank
2509.25140). Agents record **experiences** (success or failure per task key),
then extract **insights** with ExpeL operators (ADD / EDIT / UPVOTE / DOWNVOTE)
and ReasoningBank **failure-distilled** strategies. No LLM inside this module:
the caller supplies privacy-safe insight text (Learning Session judgment).
Provenance and quarantine from [memory provenance](harness-learn.md#memory-provenance-trust-and-quarantine) still
gate retrieve and playbook promotion.

### Fields

| Field | Meaning |
| --- | --- |
| `importance` | ExpeL score: ADD starts at 2; UPVOTE/EDIT +1; DOWNVOTE −1; drop at 0 |
| `kind` | `pair` (success+failure), `failure-distilled`, or `success-chunk` |
| `taskKey` | Stable task identity for pairing experiences |
| `id` | Content hash; re-ADD of identical text increments importance |

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`insight_extract.py`](../runtime/insight_extract.py) |
| Playbook promote | [`heuristics.py`](../runtime/heuristics.py) via `promote_to_playbook` |
| CLI | `python3 chaos-engine/runtime/insight_extract.py experience\|pair\|distill-failure\|operator\|retrieve\|promote\|summary` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_insight_extract_6544 -v` (repo-only) |
| PR Gate check | `insight-extract-contract` (surface `insight-extract`) |

### Rules

1. Record experiences with `record_experience(task_key, success|failure, summary)`.
2. Pair insights need at least one success **and** one failure for that task key.
3. Failure distill needs a failure experience; it stores preventative strategy text.
4. Operators follow ExpeL importance lifecycle; DOWNVOTE at zero removes the insight.
5. `retrieve_top` ranks by importance, then recency, after the provenance filter.
6. `promote_to_playbook` copies promotable insights into the evolving playbook.
7. Privacy gate matches heuristics (no secrets, paths, URLs, transcripts).

### Related

- Counters and Learning Session path: [evolving-playbook](harness-learn.md#evolving-playbook-helpful--harmful--deltas)

## Workflow induction

Phase-2 harness learning (issue 6518; Agent Workflow Memory, AWM 2409.07429).
The module records privacy-safe trajectories and induces a workflow only when
the same contiguous step window appears in at least two **successful**
trajectories. Failures stay in the index and never raise support.

Publishing the induced steps as a skill file stays behind the harness eval
suite. `materialize` refuses unless
`chaos-engine/evals/harness-suite/manifest.json` still lists regression task
`reg-workflow-induction-6518` on module
`tests.scripts.test_chaos_engine_workflow_induction_6518`. Induced skills are
written under `.chaos-engine-state/workflows/skills/` and do not edit shipped
`SKILL.md` files.

### Fields

| Field | Meaning |
| --- | --- |
| `support` | Distinct successful trajectory ids that contain the window |
| Window | Contiguous steps, length 2 through 6 |
| `id` | Content hash of the window (workflows) or name plus steps (trajectories) |

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`workflow_induce.py`](../runtime/workflow_induce.py) |
| CLI | `python3 chaos-engine/runtime/workflow_induce.py trajectory\|induce\|retrieve\|materialize\|summary` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_workflow_induction_6518 -v` (repo-only) |
| PR Gate check | `workflow-induction-contract` (surface `workflow-induction`) |

### Rules

1. Record a trajectory with `record_trajectory(name, steps, success=...)`.
2. Induce only windows that repeat across two or more successful trajectories.
3. A single trajectory, or a window that appears only on failures, produces no workflow.
4. Privacy rejects secrets, absolute paths, URLs, and backticks.
5. `retrieve` ranks matching workflows by support, then id.
6. `materialize_skill` writes one `SKILL.md` only while the eval-suite task is present.

### Related

- Pair insights stay in [insight extract](harness-learn.md#insight-extraction-success--failure-pairs).
- Eval scoring: [harness eval suite](harness-learn.md#harness-eval-suite).

## External-signal reflection

Phase-2 harness learning (issue 6518; Reflexion 2303.11366, Huang et al.
2310.01798). A reflection is stored only when its ground is an external
signal: **tests**, **CI**, or **doctor**. Self-report, model judgment, and
any other signal are refused. The module does not edit shipped skills.

### Fields

| Field | Meaning |
| --- | --- |
| `signal` | `tests`, `ci`, or `doctor` |
| `outcome` | `pass` or `fail` from that external run |
| `summary` | Privacy-safe note of what the signal showed |

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`external_reflection.py`](../runtime/external_reflection.py) |
| CLI | `python3 chaos-engine/runtime/external_reflection.py record\|retrieve\|summary` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_external_reflection_6518 -v` (repo-only) |
| PR Gate check | `external-reflection-contract` (surface `external-reflection`) |

### Rules

1. `record_reflection` accepts only `tests`, `ci`, and `doctor`.
2. Outcome is `pass` or `fail` from that signal, not a model score.
3. Privacy rejects secrets, absolute paths, URLs, and backticks.
4. `retrieve` returns failures before passes, then id.
5. Stop-hook receipts stay in `hooks/reflection.py`. This store is separate.

### Related

- Repeated-step drafts stay in [workflow induction](harness-learn.md#workflow-induction).
- This store is scored by [harness eval suite](harness-learn.md#harness-eval-suite) task `reg-external-reflection-6518`.

## Prompt and skill evolution (eval-scored)

Phase-3 harness learning (issue 6518; GEPA 2507.19457). Candidates are
`prompt` or `skill` text. A candidate is accepted only after a harness eval
suite report shows task `reg-prompt-evolution-6518` at pass@k 1.0 inside a
suite that itself passed. There is no model score. Accepted files stay under
`.chaos-engine-state/prompt-evolution/accepted/` and do not replace shipped
`SKILL.md` files.

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`prompt_evolve.py`](../runtime/prompt_evolve.py) |
| CLI | `python3 chaos-engine/runtime/prompt_evolve.py propose\|score\|accept\|summary` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_prompt_evolution_6518 -v` (repo-only) |
| PR Gate check | `prompt-evolution-contract` (surface `prompt-evolution`) |
| Suite task | `reg-prompt-evolution-6518` |

### Rules

1. `propose` stores privacy-safe prompt or skill text and leaves it unaccepted.
2. `score` reads a suite report. It refuses a failing suite, a missing pass@k, or a report that did not pass this task.
3. `accept` refuses a candidate that has no passing score, and refuses both commands when the suite manifest drops this task.
4. Candidate text is refused when it holds a secret, an absolute path, a URL, or a backtick.

### Related

- External grounds stay in [external reflection](harness-learn.md#external-signal-reflection).
- Report shape comes from [harness eval suite](harness-learn.md#harness-eval-suite).

## Harness self-modification with an archive

Phase-3 harness learning (issue 6518; DGM 2505.22954, SICA 2504.15228).
A candidate body is stored only after the harness eval suite report passes
task `reg-self-modify-6518`. Applying a later body first copies the previous
body into `.chaos-engine-state/self-modify/archive/`. Rollback restores an
archived body and archives the body it replaces. Shipped `chaos-engine/`
files are not edited.

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`self_modify.py`](../runtime/self_modify.py) |
| CLI | `python3 chaos-engine/runtime/self_modify.py propose\|score\|apply\|rollback\|summary` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_self_modify_6518 -v` (repo-only) |
| PR Gate check | `self-modify-contract` (surface `self-modify`) |
| Suite task | `reg-self-modify-6518` |

### Rules

1. `propose` keeps a slug label and privacy-safe text, unapplied.
2. `score` refuses a suite report that did not pass, or that omitted this task.
3. `apply` refuses an unscored candidate and a manifest that dropped this task.
4. `apply` and `rollback` append the previous applied body to the archive before writing.
5. The write target stays under `.chaos-engine-state/self-modify/applied/`.

### Related

- Suite-scored text candidates stay in [prompt evolution](harness-learn.md#prompt-and-skill-evolution-eval-scored).
- The report is produced by [harness eval suite](harness-learn.md#harness-eval-suite).

## Context-rot budget and compaction

Phase-3 harness check (issue 6518; Chroma Context Rot). `check` compares the
stored context to `BUDGET_CHARS` in [`context_rot.py`](../runtime/context_rot.py).
Over-budget context is `over` and `compactionNeeded`. `compact` keeps only
segments recorded with `--keep`, must shrink, and must finish inside the
budget. That write stays behind harness eval task `reg-context-rot-6518` and
lands in `.chaos-engine-state/context-rot/compacted.md`.

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`context_rot.py`](../runtime/context_rot.py) |
| CLI | `python3 chaos-engine/runtime/context_rot.py record\|check\|compact` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_context_rot_6518 -v` (repo-only) |
| PR Gate check | `context-rot-contract` (surface `context-rot`) |
| Suite task | `reg-context-rot-6518` |

### Rules

1. `record` stores one segment. `--keep` marks text compaction must retain.
2. `check` reports `within` or `over` against the module budget.
3. `compact` refuses when the manifest drops this task, when nothing unmarked can be dropped, or when kept text is still over the budget.
4. Segment text is refused when it holds a secret, an absolute path, a URL, or a backtick.

### Related

- Archived replacements stay in [self-modify](harness-learn.md#harness-self-modification-with-an-archive).
- Scoring stays with [harness eval suite](harness-learn.md#harness-eval-suite).

## OpenTelemetry GenAI agent spans

Phase-3 harness evidence (issue 6518). A run emits local spans that follow the
OpenTelemetry GenAI agent span conventions
(<https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-agent-spans/>).
`invoke_agent` is named `invoke_agent {gen_ai.agent.name}`. `execute_tool` is
named `execute_tool {gen_ai.tool.name}` and requires a parent span. Every span
carries `gen_ai.operation.name` and `gen_ai.provider.name`. Emission stays
behind harness eval task `reg-genai-spans-6518`. The file is
`.chaos-engine-state/genai-spans/index.json`. No network exporter is started.

### Surfaces

| Piece | Path |
| --- | --- |
| Module | [`genai_spans.py`](../runtime/genai_spans.py) |
| CLI | `python3 chaos-engine/runtime/genai_spans.py emit\|summary` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_genai_spans_6518 -v` (repo-only) |
| PR Gate check | `genai-spans-contract` (surface `genai-spans`) |
| Suite task | `reg-genai-spans-6518` |

### Rules

1. `emit` refuses when the suite manifest drops this task.
2. `invoke_agent` requires an agent slug. `execute_tool` requires a tool slug and a known parent span.
3. Span kind is the module constant `SPAN_KIND`.
4. Field text is refused when it is not a short slug or holds a secret, an absolute path, a URL, or a backtick.

### Related

- Budget checks stay in [context rot](harness-learn.md#context-rot-budget-and-compaction).
- The task is listed by [harness eval suite](harness-learn.md#harness-eval-suite).

## Eval / parity fixture suite

Minimal regression harness for ChaosEngine policy outcomes across the five
hosts (Claude Code, Codex, Grok, Gemini, GitHub Copilot).

Parity here means **same policy outcomes** under simulated hook runners — not
UI chrome parity and not driving hosts as child processes.

### Corpus and runner

| Piece | Path |
| --- | --- |
| Fixture corpus | [`evals/parity-fixtures.json`](../../evals/parity-fixtures.json) |
| Documented runner | `python3 scripts/ci/chaos_engine_eval_parity.py` (repo-only) |
| Machine report | `python3 scripts/ci/chaos_engine_eval_parity.py --json` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_eval_parity_fixtures -v` |

Each fixture declares:

- `event` — one provider-neutral lifecycle payload
- `expect` — exit code, allow/deny, reason substrings, SessionStart budget
- `ratchet` — where a failure must land (`hooks`, `skills`, or `matrix`)

The runner loads `hooks/guard.py` through `lifecycle.run_hook_protocol` with
`adapt_hook_output` for every host in the corpus. That is the simulated hook
runner: identical CE policy, host-native deny/context payloads.

### Fixture set (v0)

| ID | Policy | Expected |
| --- | --- | --- |
| `deny-catastrophic-rm-rf-root` | catastrophic deny | exit 2 + native deny on all hosts |
| `allow-read-tool` | retrieve-before-read | exit 0 for a cheap one-file read. A broad search is pinned by `tests.scripts.test_retrieve_justification_gate` (retrieveOwed), not by this fixture, because a checkout with no project graph fails open and must not make the eval depend on an index. |
| `allow-safe-echo` | non-mutation allow | exit 0 for `echo hello` |
| `sessionstart-locator-budget` | SessionStart locator | ≤4096 bytes, companion paths, identical context |
| `research-before-mutation-enforced` | research receipt gate | deny until preflight when env enforced |
| `research-triage-public-contract-hard` | triage-scaled research | deny for public-contract without preflight |
| `research-triage-one-file-soft` | triage-scaled research | allow one-file even when env enforced |
| `sessionstart-no-memory-prose` | SessionStart locator | wake-pack locator; no Memory prose dump |
| `learning-session-portable-finalize-allow` | portable Learning Session | PostToolUse allow for `.chaos-engine/learning_session.py` |

### Failure ratchet (hooks / skills / matrix)

Do **not** weaken a fixture to look green ([ethical-conduct](ethical-conduct.md)).

When a fixture fails:

1. **`ratchet: hooks`** — fix `hooks/guard.py`, `hooks/kernel.py`, or
   `hooks/lifecycle.py` so the guarantee holds on every host adapter.
2. **`ratchet: skills`** — if the gap is judgment (thoroughness, playbook
   wording), update the routed skill / reference and keep the hook contract
   unchanged.
3. **`ratchet: matrix`** — if a host cannot honor the outcome, document a
   severity-ranked gap in [host-parity-matrix](host-parity-matrix.md) and keep
   the fixture asserting ChaosEngine's emitted contract (exit 2 + native deny).

CI executes the suite through the Agent Guidance Gate
(`eval-parity-contract` in `scripts/ci/harness_pr_gate.py`) and the scheduled
exhaustive harness in `.github/workflows/agent-plugin-acceptance.yml`.
A `workflow_dispatch` may name installer jobs and skip that exhaustive job.

### Related

- [Host Parity Matrix](host-parity-matrix.md)
- [Lifecycle hooks](lifecycle-hooks.md)
- [Delivery phase gates](work-github-playbook.md#delivery-workflow-phase-gates)
- [Zero-LLM catalog](zero-llm-catalog.md)

### Wave C expansions

Additional fixtures cover triage-scaled research, SessionStart wake-pack
(no Memory prose), and portable Learning Session finalize. Plugin activation /
status⊆doctor / memory degrade remain covered by doctor/status unit tests and
the Wave A health-truth suite; Learning Session Stop continues to require a
terminal finalize (portable or monorepo) with **issues-first** disposition and
**no** auto draft PRs.

### Skill compress apply gate

Propose-only audits live in [`skill_compress_audit.py`](../runtime/skill_compress_audit.py). Any future apply path (S4/#8) must keep this fixture suite green and remain opt-in — never auto-merge skill mutations.

## Harness eval suite

Outcome-graded ChaosEngine harness evals for capability and regression
coverage (issue 6519). This is the safety floor for harness self-improvement: every
change under `chaos-engine/` runs the suite through the PR Gate before merge.

### Corpus and runner

| Piece | Path |
| --- | --- |
| Manifest | [`evals/harness-suite/manifest.json`](../../evals/harness-suite/manifest.json) |
| Runner | `python3 scripts/ci/chaos_engine_harness_eval_suite.py` (repo-only) |
| Machine report | `python3 scripts/ci/chaos_engine_harness_eval_suite.py --json` (repo-only) |
| Validate only | `python3 scripts/ci/chaos_engine_harness_eval_suite.py --validate-only` (repo-only) |
| Unittest | `python3 -m unittest tests.scripts.test_chaos_engine_harness_eval_suite -v` |
| PR Gate check | `harness-eval-suite-contract` (surface `harness-eval`, paths `chaos-engine/**`) |

### Sets

- **capability** — current outcome contracts (installer golden path, doctor /
  entry locators, hooks, retrieve justification). These prove the harness can
  still do the job.
- **regression** — closed CE failures pinned by issue number. These prove a
  fixed bug stays fixed.

Tasks grade **outcomes** (unittest or pytest exit status), not process traces.
Each task declares `k` (attempts). The runner reports per-task and suite-mean
`pass@k` (any attempt passed), `pass^k` (every attempt passed), and flakiness
(pass@k minus pass^k). The PR gate threshold stays `pass_at_k == 1.0` with
`default_k == 1`. A task may opt in to a larger `k`. Usage fields are
`input_tokens`, `output_tokens`, `cost_usd`, and `wall_s`. A field that was
not measured is null. If any trial cost is null, the summary is
`cost: unknown (n of m trials unmeasured)` and nulls are not added as zero.
Offline tests report `wall_s` only.

### Failure ratchet

Do **not** weaken a task to look green ([ethical-conduct](ethical-conduct.md)).

1. Fix the harness so the outcome holds.
2. If the task itself is wrong, replace it with a stricter outcome check and
   cite the source issue in the PR.
3. Slow live-installer jobs stay out of this suite; keep PR tasks fast and
   deterministic.

### Related

- Hook policy fixtures: [eval-parity-fixtures](harness-learn.md#eval--parity-fixture-suite)
- Script-first catalog: [zero-llm-catalog](zero-llm-catalog.md)

### Corpus that a clean checkout can grade

Tasks whose module is not in this repository, or whose test file is in
`tests/scripts/quarantine.txt` and still fails without a SHAFT_ENGINE tree,
are not in this manifest. The PR step runs
`python3 scripts/ci/chaos_engine_harness_eval_suite.py --json` (repo-only) and
fails the job when that command exits non-zero. Each task has 225 seconds.
`pass_at_k` stays 1.0.

## Retro spec index

One list of the dated spec pointers. Bot entry names this file. Full prose stays in `docs/guides/` when a guide exists.

- `ce-retro-2026-10-31-6-SPEC.md`
- `ce-rules-2026-10-31-7-SPEC.md`
- `ce-rules-2026-10-31-8-SPEC.md`
- `ce-rules-2026-10-31-11-SPEC.md`
- `ce-rules-2026-10-31-12-SPEC.md`
- `ce-rules-2026-10-31-13-SPEC.md`
- `ce-lessons-2026-11-02-SPEC.md`
- `ce-repeat-failure-pdca-SPEC.md`

Detail cards for each wave stay beside this index. Do not copy the list back into the always-loaded entry.

## Lessons 2026-11-30

Full record for the learning session after the mempalace repair delivery. The chat note is not this record.

### What happened

Pull request 457 merged as `c004ac1b8bf3ba39bd752b22bfd57f5f402eae18`. Issue 451 is in the merged state. Repair of the mempalace component now calls the project config writer that doctor already named. After a successful write, doctor no longer flags `mempalace-config`.

The text printer was not part of that change. `install_parts/08.py` `_emit_result`, when `command == repair` and JSON mode is off, prints:

`ChaosEngine repair: <status> component=<component> action=<action>`

It then returns 0. A payload `reason` is not printed. Repair statuses in the installer include `repaired`, `skipped`, and `blocked`. JSON mode returns the payload, including `reason` when the writer set one.

Both reviews of head `68c2326` called this a residual. They did not fail the config-write acceptance. No open issue covered the text exit until issue 458.

### Why it happened

Issue 451's acceptance was that the suggested repair rewrites the doctor-named config. The change put `reason` on the machine-readable payload when the write is skipped. The human-readable printer already returned 0 for every repair result, including `blocked`, and that path was left as it was. A caller that checks the exit code still treats a skipped or blocked repair as success, and a reader of the text line never sees `reason`.

### Dedupe

Each candidate was abstracted, generalized, and compared with `main` and with open and already-merged issues.

| Candidate | Verdict | Evidence |
|---|---|---|
| A gate that reads a receipt cannot be satisfied by writing that receipt in the same command | already-have | `references/delegation.md` already says to record the receipt before invoking the writer. The denial is that rule holding. |
| A quota probe that greps an accumulated log treats an old failure as the current target | reject | No harness probe owns that behavior. It was an operator shell over one log. |
| A fresh linked worktree has no installed overlay | already-have | Issue 258 is already merged. `materialize()` already copies the overlay. Not running it is not a new rule. |
| Text-mode repair exits 0 and omits payload `reason` | improve-existing | The printer is `install_parts/08.py` `_emit_result`. Issue 451 is already merged and did not change this branch. No earlier open issue stated this exit rule. Filed as issue 458. |

### Rule

A repair result whose status is `skipped` or `blocked` prints `reason` when the payload has one, and that path exits non-zero. A `repaired` result still exits 0 and does not require a reason. One test invokes the text printer, not only the payload dict.

This applies to every repair component, not only mempalace. The same status values already exist on the shared repair result.

### Outcome changed

Text-mode repair would show the skip or block reason and exit non-zero, so a skipped promised write would not look like success to a reader or to a caller that checks the exit code. That is the defect this session left in place. Issue 458 tracks the printer change. This pull request is the lesson record. It does not change `install_parts/08.py`. Issue 458 stays the open tracker.

### Acceptance for issue 458

- A repair result whose status is `skipped` or `blocked` prints `reason` when the payload has one.
- That path exits non-zero.
- A `repaired` result still exits 0 and does not require a reason.
- One test invokes the text printer, not only the payload dict.

### Continue, stop, start

Continue: one free writer at the highest available effort, two sequential reviews on a public contract, and a merge only after the required check is green.

Stop: treating a text-mode exit 0 as proof that a skipped or blocked repair succeeded.

Start: print `reason` and exit non-zero for `skipped` and `blocked` repair results, with a test on the text printer.

### Proof

- Merged delivery: https://github.com/AutomatestHQ/chaos-engine/pull/457
- Merge commit: `c004ac1b8bf3ba39bd752b22bfd57f5f402eae18`
- Closed issue: https://github.com/AutomatestHQ/chaos-engine/issues/451
- Surviving rule: https://github.com/AutomatestHQ/chaos-engine/issues/458
- Printer: `install_parts/08.py` `_emit_result` for `command == repair`
- Config write that landed in the same delivery: `install_parts/05.py` mempalace repair calls `ensure_mempalace_project_config` and sets payload `reason` when the write is skipped

retrieve: exempt(harness)

## Script first

Catalog of shipped zero-LLM paths: [zero-llm-catalog.md](zero-llm-catalog.md).

Load this when an investigation would otherwise become a long chain of
overlapping tool calls. Prefer one deterministic program or focused test over
fifteen hops that restate the same question.

This reimplements a published code-mode idea as portable guidance: write or
run one program against the workspace instead of orchestrating each primitive
by hand. No upstream runtime is required. Named sources and licenses live in
[THIRD_PARTY_NOTICES](../../THIRD_PARTY_NOTICES.md) and RESEARCH (repo-only `docs/research.md`).

### When a script is the smaller move

Use a script or focused test when you would otherwise:

- call the same search or read with slightly different arguments;
- parse a large log, report, or JSON document by hand;
- apply the same mechanical edit in several files;
- prove a behavior that a short executable already can fail.
- watch an open PR: one `scripts/agents/watch_pr_checks.py --until-merged` run, not a chat poll.
- wait for a test run: block on its decisive log line with a timeout (`Tests run:`, `Finished test`), not on fixed sleeps;
- read a log through a filter for decisive lines, cut to width, never whole;
- re-derive a failure's facts: keep one triage note per failure (screen, source, cause, disproving check).

Mechanical one-file edits still inspect the target, apply the change, and
report it. Do not invent a script for a single obvious line.

### How to do it

1. Name the question the program must answer or the transform it must apply.
2. Write the smallest runnable probe or edit next to the work, or use an
   existing test.
3. Run it once. Read the result. Delete a throwaway probe when it has no
   lasting value.
4. If the script fails for setup or environment reasons, fix that first. A
   broken harness is not evidence about the product.

### Boundaries

- `rg` with no path reads stdin. In a non-TTY agent shell that blocks until the
  tool times out. Pass a path (`rg PATTERN .`) or run `run_rg`, which adds `.`
  and does not read stdin. A command that already names a path searches that path.
- Prefer the standard library and tools already in the project.
- Do not add a dependency to avoid a few lines.
- Do not replace an owned test with an untracked scratch file when the test
  is the proof the task needs.
- Token savings never drop negation, safety, or required attribution.

## Causal Attribution, Claim-Hash Invalidation & Yield Stats

- `hooks/reflection.py` tracks commit-invariant `causalSignature` (`SHA-256[:24]` without `head`) so repeated failures across fix commits still trip `repeated-fingerprint`. Receipts accept optional `faultSide`, `earliestUnrecoveredStep`, `recoveryObserved`, and `clauseAssessments` (`derive_clause_verdict`), and `check_self_patch_integrity()` flags deleted/renamed tests, added skips, dropped/trivialized assertions, and uncensused budget bumps (helpers live in `hooks/_causal_integrity.py`).
- `runtime/brain_bridge.py` (`record_causal_root_cause`, `query_causal_blast_radius`) records privacy-scrubbed `caused_by`/`mitigated_by`/`fault_side:*`/`memory_mode:*` triples, rejects/filters quarantined origins, and joins 1-2 hop Graphify AST neighbors (`EXTRACTED` ranked ahead of `INFERRED`) into `explain_with_context`.
- `runtime/yield_stats.py` provides pure-stdlib Wilson CI, Fisher exact two-sided, Haldane-Anscombe OR, PPV@pi0 (`unavailable`, never `0.0`, on empty arms), `compute_claim_hash`, and `lint_heuristic_predicate`.
- `runtime/heuristics.py` archives prior epochs on `claimHash` change (`revalidationRequired=True`, `freshConfirmations=0`) and gates fresh confirmations to unexposed task keys; `draft_skill_pr.py` enforces this gate for newly stamped items.
