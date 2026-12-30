---
description: Use when Grok, Copilot, Cursor, or OpenCode may not honor an exit-2 hard block and the compensating checklist applies.
---

# Host Parity Matrix v0

Living adapter-outcome matrix for ChaosEngine across 8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets: Claude Code, Codex, Grok CLI / Grok Build, GitHub Copilot CLI, OpenCode, Antigravity, Cursor, Gemini CLI, Grok Bot, and OpenBot; independent bots (GPTs and others) follow the Grok Bot column via the bot entry.

Parity means the same workflow *outcomes* across supported hosts (not UI chrome parity).
Machine-checkable capability pins also live in `scripts/ci/agent_harness_parity.json`.

## Harness parity (permanent)

Any lasting behavior or policy — including the Learning Session after every confirmed final delivery (with or without a failure, surprise, or owner ask), the ban on traffic proxies ([no-proxy](no-proxy.md)), and token optimization as Kanban eliminate-waste ([eliminate-waste](eliminate-waste.md)) — MUST live in the portable ChaosEngine overlay: hooks, skills,
installer/doctor, and host guidance adapters (`AGENTS.md` / `CLAUDE.md` /
`GEMINI.md` equivalents). Never leave lasting harness rules only in one
agent's memory or routines. Unchanged `chaos-engine/` sources are not a
valid Learning Session skip on any host.

## One implementation for every host

Claude, Codex (the GPT host), Copilot, Gemini, Grok, OpenCode, Cursor,
Antigravity, Grok Bot, and OpenBot run one portable implementation. Every ChaosEngine harness change — guidance, adapters, hooks, installer, or config — is provider-agnostic and works through every supported host adapter. A host-only file is a thin adapter and never owns policy. Refuse a change that works through one adapter and silently no-ops the others. Do not add a separate GPT adapter, and do not copy a rule
into a host skill, a host guard, or a second policy file. A new harness
rule is one shared row in `scripts/ci/agent_harness_parity.json`: every
host column names the same evidence path, and one test runs that decision
for every host in `hosts`. File reads and file searches follow this rule
through `hooks/retrieve_justification.py` and `hooks/guard.py`. A cheap read does not wait for a store. A broad search is allowed and owes one retrieve for that session. Downloading a GitHub Actions job log (`gh api` `.../actions/jobs/<id>/logs`, `gh run view --log` / `--log-failed`, or curl of that logs URL), including a filter pipeline or a write into a scratch directory, is not a project read and does not require MemPalace or Graphify. Opening a checkout file in that same command still does. `tool.py
--help` is the same CLI on every host.

A new host is receipt-compatible only when previous routes are a subset
(`host_routes_cover` in `hosts.py`). Rollback writes `priorHostReceipt` bytes
through the still-current candidate before the old core runs. Those checks
already live in `tests/scripts/test_chaos_engine_hosts.py`
(`test_added_host_route_upgrades_without_rewriting_shared_routes`) and
`tests/scripts/test_chaos_engine_generation_runtime.py`
(`test_offline_rollback_validates_previous_before_core_swap`).
Copilot CLI repo-settings hook decisions are covered by
`tests/scripts/test_copilot_cli_hook.py`.
Do not reimplement them.

Legend: P = parity (outcome available), A = adapter-shaped equivalent, G = gap (see below), N = not applicable.

## Matrix

| Surface | Claude Code | Codex | Grok | Gemini | Copilot | OpenCode | Cursor | Antigravity | Grok Bot | OpenBot |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Install / doctor human UX | P | P | P | P | P | P | P | P | P | P |
| Host onboarding / activation path | A marketplace/plugin | A marketplace/plugin | A file/hook | A file/hook | A file/hook | A AGENTS.md | A AGENTS.md | A file/hook | A bot entry | A AGENTS.md |
| Router skill (`chaos-engine`) | P | P | P | P | P | P | P | P | P | P |
| Lifecycle hooks | A | A | A | A | A | A | A | A | G | G |
| Exit-2 / blocking denial fidelity | A | A | A | A | G | G | G | G | G | G |
| SessionStart identity and locators / progressive disclosure | A | A | A | A | A | G | A | A | G | G |
| Skills discovery | A | A | A | A | A | A | A | A | A | A |
| Companions (Caveman + Ponytail) | P | P | P | P | P | P | P | P | P | P |
| Self-improve skill (Learning Session) | P | P | P | P | P | P | P | P | P | P |
| Retrieval soft-degrade (Memory/MemPalace/Graphify) | P | P | P | P | P | P | P | P | P | P |
| Work-item to merge playbook | P | P | P | P | P | P | P | P | P | P |
| Opt-in Orchestrator Parallel Protocol (`single` default) & Local-Env Alignment | P | P | P | P | P | P | P | P | P | P |
| Learning Session | P | P | P | P | P | P | P | P | P | P |

## Universal / Any AI Client

The ten named hosts are not the whole set. Any other AI client uses the same outcomes through a capability tier, not a vendor column. Examples: Windsurf, Cline, Roo Code, Aider, Zed, JetBrains Junie, Kiro, Amazon Q, Continue, OpenHands, a generic CLI or chat agent, and future clients.

| Tier | Capability | Do |
| --- | --- | --- |
| Tier 1 (Native hooks + shell) | Lifecycle hooks and a shell | Wire host hooks to `.chaos-engine/hooks/kernel.py`. Run `tool.py` directly. |
| Tier 2 (Instruction discovery + shell, no native hooks) | Loads project instructions and can run a shell; no hook runtime | Load `AGENTS.md`, then `.chaos-engine/skills/chaos-engine/SKILL.md`. Self-enforce `tool.py entry`, `tool.py retrieve`, `tool.py delete-check`, `tool.py ethics-check`, `tool.py pre-done`, `tool.py dod`. |
| Tier 3 (Prompt/chat-only, no shell) | Prompt or chat only | Read `.chaos-engine/skills/chaos-engine/SKILL.md`, `identity.md`, and `companions/*.md`. Emit structured patches and a manual verification checklist. |

| Surface | Universal / Any AI Client |
| --- | --- |
| Lifecycle hooks and `tool.py` | Tier 1: wire `hooks/kernel.py` and run the CLI. Tier 2: self-enforce the six `tool.py` commands above. Tier 3: read the skill, identity, and companions; emit patches plus a manual checklist. |

## Measured gaps (severity)

| ID | Host(s) | Severity | Gap | Evidence / next |
| --- | --- | --- | --- | --- |
| GAP-EXIT2 | Copilot, Cursor, OpenCode | high | `HostCapability.process_exit2_honored=False` for Copilot; Cursor and OpenCode also ignore exit 2. ChaosEngine still returns deny exit 2 + native deny payload (`decision`/`permissionDecision`). Owner doctor surfaces `blockingGap`. Antigravity denies with `decision=deny`, and Stop uses `decision=continue` on exit 0. | Proven by `tests/scripts/test_chaos_engine_exit2_fidelity.py`; fields on HOST_CAPABILITIES. |
| GAP-SESSIONSTART | — (cleared) | info | ChaosEngine emits the same SessionStart context on all seven SessionStart hosts (Claude, Codex, Gemini, Grok, Copilot, Cursor, and Antigravity), including the identity Truth and Principles bullets, under `SESSION_START_MAX_BYTES`=4096. Grok copies that context into `systemMessage` and, when drift or unfinished-task lines would exceed the budget, falls back to the identity path line. A host that ignores SessionStart output still loads companions via the entrypoint. Codex post-compaction: after a root session compacts, Codex runs SessionStart with `source: "compact"` before the next model request and adds `hookSpecificOutput.additionalContext` to that continuation ([Codex hooks](https://developers.openai.com/codex/hooks)). | Proven by `tests/scripts/test_chaos_engine_sessionstart_locator_parity.py`. |
| GAP-HOOK-TRUST | Grok | medium | Project hook trust (`/hooks-trust`, projectTrusted) is host-gated. `/hooks-trust` is the advisory only for a bound project whose `grok inspect --json` says `projectTrusted` is false. Inspect failure is `CE_GROK_INSPECT_FAILED`. Unbound `projectRoot` is `CE_GROK_PROJECT_UNBOUND`. Those two do not mention `/hooks-trust`. A trusted project with `launch.py` hooks loaded is healthy. A trusted project missing an event names that event and does not ask for `/hooks-trust`. Doctor stays healthy and reports sync-advisory. Never flip overall doctor to recovery-required for Grok trust alone when hosts verify is healthy. | Host onboarding card + grok_runtime_status (advisory). |
| GAP-GROK-LEAN | Grok | medium | Dual Claude-compat + native `.grok` hooks double CE context; installer merges lean `[compat.*]` into user `~/.grok/config.toml`; optional `--lean-grok-skills`; skill adapters stay pointers. | [`grok_lean_config.py`](../runtime/grok_lean_config.py) + doctor sync-advisory. |
| GAP-IMPL-COMPANIONS | all | medium | Implementation must load Caveman+Ponytail at ultra via portable overlay; not optional and not SessionStart-only. Doctor **self-heals** missing companions from CE vendor (official publish); agentic handoff with official repair/install only if heal fails. | `rematerialize_companions` + doctor. |
| GAP-IDENTITY-MD | all | medium | Durable `.chaos-engine/identity.md` with protected Truth markers. SessionStart injects the Truth and Principles body (path locator if the file is missing or over `SESSION_START_MAX_BYTES`). Claude reads that body from `hookSpecificOutput.additionalContext`, including SessionStart `source=compact`. Instruction files still point at the file. Doctor create-on-heal. | [`identity_md.py`](../runtime/identity_md.py) + seed [`identity.md`](../identity.md). |
| GAP-MARKETPLACE-CLI | Claude, Codex | low | Marketplace/plugin auto-activation needs host CLI on PATH; absent CLI still installs adapters but activation is manual. | Onboarding cards. |
| GAP-COPILOT-DETECT | Copilot | low | The wizard list is soft (`gh` / `code` / `cursor`). Host completion does not select Copilot from those programs. Name `copilot` with `--hosts` or `CHAOS_ENGINE_HOST`. | Onboarding card and [docs/install.md](../../docs/install.md#clients-this-command-can-complete). |
| GAP-GEMINI-NODE | Gemini | low | Hook launcher needs Node.js; unsupported native events remain explicit capability gaps. | Onboarding card + launch.js. |
| GAP-OPENCODE-HOOKS | OpenCode | info | The directory plugin `.opencode/plugins/chaos-engine/` uses `Plugin.define` and calls `hooks/launch.py`. `ctx.tool.hook("execute.before")` throws when the guard denies. `ctx.session.hook("prompt")` can change the admitted text. Other current hooks only observe and do not deny. Prompt hooks do not run for synthetic messages or compaction. `session.created` does not inject text. The V1 names tool.execute.before, tool.execute.after, session.created, and session.idle are not registered. Exit 2 stays unproven. A missing opencode binary is blocking: unverifiable. | `runtime/hook_surfaces.py`; `tests/scripts/test_hook_parity.py`. |
| GAP-CURSOR-HOOKS | Cursor | info | `.cursor/hooks.json` version 1 calls `hooks/launch.py` for the ten agent events plus beforeShellExecution, afterShellExecution, beforeMCPExecution, afterMCPExecution, beforeReadFile, afterFileEdit, beforeTabFileRead, afterTabFileEdit, afterAgentResponse, afterAgentThought, and workspaceOpen. Deny renders `permission`, `additional_context`, and `followup_message`. `failClosed` is true on `preToolUse`, `beforeShellExecution`, and `beforeReadFile`. Exit 2 stays G until a live probe. One guard run per event stays unclaimed until a posted trace count. Cursor PostToolUse deny is fail-open: the adapter drops `decision` and `reason`. Observe events exit 0 and do not deny. A missing cursor-agent login is blocking: unverifiable. | `runtime/hook_surfaces.py`; `tests/scripts/test_hook_parity.py`. |
| GAP-ANTIGRAVITY-HOOKS | Antigravity (`agy`) | info | `.agents/hooks.json` registers a named `"chaos-engine"` hook calling `hooks/launch.py`. PreToolUse and PostToolUse use the scoped `hooks/matchers.json` groups (including `run_command`, `run_workflow`, and `swarm`), not `.*`. Flat arrays are `SessionStart`, `PreInvocation`, `PostInvocation`, and `Stop`. The `PostInvocation` flat handler observes and does not deny: a guard deny prints `{}` and does not set `terminationBehavior` or `decision`. It does not spawn a subagent. Antigravity treats non-zero hook exits as fail-open, so PreToolUse, Stop, and PreInvocation denies emit exit-0 JSON (`decision: "deny"`, `decision: "continue"` + `reason`, or `errorMessage` + `terminationBehavior: "terminate"`). A Stop with `fullyIdle: false` or terminal `terminationReason` does not emit `decision: "continue"`. SessionStart/PreInvocation inject context via `injectSteps`. MCP stays CLI-first: Antigravity reads `~/.gemini/config/mcp_config.json` or `plugins/<name>/mcp_config.json`, not `.mcp.json`, and a plugin bundle is `plugins/<name>/plugin.json`. | `runtime/hook_surfaces.py`; `tests/scripts/test_antigravity_support.py`. |
| GAP-GROKBOT-HOOKS | Grok Bot | medium | Enforcement is instruction-plus-custom-rules. No hook runtime: auto-loads nothing from the checkout. At task start it reads the core card and both companion cards itself, then runs one retrieve. A missing Custom rule is not a healthy enforcement report. A settings screen this session cannot open is blocking: unverifiable, not a pass. Doctor does not report hook health and does not record Custom rules as present. `worktree_overlay.py verify` reports it as instruction-only. | `hosts.INSTRUCTION_ONLY_HOSTS`; research receipt. |
| GAP-OPENBOT-HOOKS | OpenBot | medium | Instruction-only host with no hook runtime and no OpenBot proxy. It injects `AGENTS.md`, or `CLAUDE.md` when that is the only file, at most 32000 characters, only when the provider descriptor does not already name that file. Claude and Codex keep their own hooks and do not get a second injected copy. Grok lists no workspace instruction file, so OpenBot injects the text; hook execution is the Grok child user-level PreToolUse hook. A failed `grok inspect` or `hooks: []` is not a healthy hook result. A healthy doctor does not mean the hooks ran. A `grok inspect` that cannot be run, or an OpenBot prompt capture that cannot be made, is blocking: unverifiable, not a pass. Doctor warns when the instruction file is longer than 32000 characters. The router pointer Grok discovers is `.grok/skills/chaos-engine/SKILL.md`; it points at the portable router and does not copy rule text. | `hosts.INSTRUCTION_ONLY_HOSTS`; `.grok/skills/chaos-engine/SKILL.md`; explicit retrieve receipt. |
| GAP-BOT-ENTRY | Independent bots (GPTs, Claude Projects, others) | medium | No checkout auto-load and no hooks: start from [bot entry](bot-entry.md) (`tool.py entry`, or an exported entry file for bots without repository access). Residual risk: a hookless bot can still submit a person-only assessment if it skips `tool.py ethics-check`. | `hosts.INSTRUCTION_ONLY_HOSTS`; research receipt. |
| GAP-GROK-BUNDLED | Grok | info | Grok product bundled skills (pdf/pptx/imagine/game-*) and session GitHub MCP cannot be deleted from the install tree. CE does not vendor them; doctor strips user GitHub MCP when gh is healthy and documents this limit. | prefer-cli-over-mcp. |
| GAP-GROK-CAVEMAN | — (cleared) | info | Always-on CE card (`caveman=ultra` in `hooks/lifecycle.py`) is the Grok communication constitution. Do not copy Caveman skill bodies into `AGENTS.md`. | Closed: locator-only host guidance plus lifecycle ultra selector. No proxy. |
| GAP-CLAUDE-IMPORT | Claude surfaces that do not expand `@AGENTS.md` | medium | A Claude surface that does not expand `CLAUDE.md`'s `@AGENTS.md` import, and has no installed overlay, sees only that one import line. That explains a report that Claude ignored the rules. Installed Claude Code stays the strongest hook mapping. | Tracked `CLAUDE.md` stays exactly `@AGENTS.md` (`test_fresh_import_pointers_are_exactly_one_import`). |

## Official hook docs read 2026-11-27

Pins in `evals/host-doc-conformance.json` follow the pages below. A missing official event is registered only when `LIFECYCLE_EVENTS` already handles it and the adapter already renders that payload. Provider-only events that need new policy stay in the pin and are not stripped for consistency.

| Host | Doc read 2026-11-27 | Registered this pass | Recorded, not registered |
| --- | --- | --- | --- |
| Claude Code | https://code.claude.com/docs/en/hooks | PreSkillShellCommand, UserPromptExpansion, PermissionRequest, Setup, InstructionsLoaded, MessageDisplay, PostToolBatch, PermissionDenied, Notification, TaskCreated, TaskCompleted, StopFailure, TeammateIdle, ConfigChange, CwdChanged, DirectoryAdded, FileChanged, WorktreeCreate, WorktreeRemove, PreModelSwitch, PostModelSwitch, Elicitation, ElicitationResult | none |
| Codex | https://learn.chatgpt.com/docs/hooks | PreCompact, PostCompact, PermissionRequest, PreModelRequest, PostModelRequest, Interrupt | none. PostToolUseFailure is not on the page. |
| Grok | https://docs.x.ai/build/features/hooks | PreCompact, PostCompact, PermissionDenied, StopFailure, Notification | none |
| Gemini CLI | https://geminicli.com/docs/hooks/ | BeforeModel, AfterModel, BeforeToolSelection, Notification | none |
| Copilot | https://docs.github.com/copilot/reference/hooks-reference | permissionRequest, subagentStart, userPromptTransformed, errorOccurred, notification | none |
| Cursor | https://cursor.com/docs/hooks | beforeShellExecution, afterShellExecution, beforeMCPExecution, afterMCPExecution, beforeReadFile, afterFileEdit, beforeTabFileRead, afterTabFileEdit, afterAgentResponse, afterAgentThought, workspaceOpen | none |
| OpenCode | https://opencode.ai/docs/build/plugins/server | prompt, context, compaction, generate, title, experimental.model.resolve, model.request, http.request, http.response, experimental.ws.handshake, experimental.ws.send, experimental.ws.receive, retry, fork, evaluate, create.before, execute.before, execute.after | tool.execute.before, tool.execute.after, session.created, session.idle |
| Antigravity | https://antigravity.google/docs/hooks.md | PostInvocation | none |

The previous Grok URL `https://docs.x.ai/docs/guides/grok-build/hooks` returned HTTP 404. The live page lists PascalCase only. Snake_case `GROK_HOOK_EVENT` values stay convenience spellings, not a second command. That page says exit code 2 denies and every other failure is fail-open. A live PreToolUse probe passed, so Grok `process_exit2_honored` is true. Stop cannot block.

Codex says the same command in two files for one event can run twice. This tree writes Codex hooks only in `.codex/hooks.json`. `plugins/chaos-engine/hooks/hooks.json` stays an empty `hooks` object, and `.codex/config.toml` has no `[hooks]` table. No second ChaosEngine command was registered for one host event, so none was removed. Grok also reads `.claude/settings.json` and `.cursor/hooks.json`. That fan-out is the host, not a second copy of the Grok command.

Codex PreToolUse deny stays exit code 2 with the deny JSON on stdout. Codex blocks that exit only when stderr has a non-empty plain-text reason. Empty stderr is a failed hook and the tool still runs. ChaosEngine writes the reason to stderr and does not switch the deny to exit 0.

## Guard runs measured (#108, #123)

No dedupe ships from these counts. `CE_HOOK_TRACE` stays off unless set, and one call writes one line. Do not register Stop a second time, and do not drop the second Stop in `launch.py`. A repository rooted under `/tmp` is not project-trusted, so Grok loads no project hooks there.

| Host | Version | OS | Event | Runs | Reason |
| --- | --- | --- | --- | --- | --- |
| Grok | 1.0.92 | not recorded | Stop | 2 | Session `01a1fbcc-68a1-7ff3-8f60-d3b1bb2c8846`, `hook_count=1`, two `CE_HOOK_TRACE` lines. One project Stop command. Host double dispatch, not an install defect. |
| Cursor | not measured | not measured | not measured | not-measured | `cursor-agent` still requires login. This session posted no trace count. |
| Copilot | not measured | not measured | not measured | not-measured | No scripted Copilot count in this session. |
| JetBrains | not measured | not measured | not measured | not-measured | No JetBrains plugin run in this session. |

Live cursor-agent, Copilot, and JetBrains logins are blocking: unverifiable. This archive does not add trace lines for those hosts. Research copy: [2026-11-20 hook parity](../../docs/research/2026-11-20-hook-parity/research-full.md).

## Official self-heal

Doctor runs each required third party's **official install command** (or CE vendor rematerialize for Caveman/Ponytail) before agentic handoff. Inventory and heal wiring live in [`official_self_heal.py`](../runtime/official_self_heal.py) + `docs/install.md` (repo-only). Opt-out `--without-*` stays off.

## How to refresh

1. Update rows when adapter contracts or Host Parity Wave B issues land.
2. Keep `scripts/ci/agent_harness_parity.json` as the machine-checked pin set.
3. Prefer outcome language (P/A/G) over host UI chrome comparisons.
4. Re-run the eval / parity fixture suite (`python3 scripts/ci/chaos_engine_eval_parity.py`, repo-only;
   see [eval-parity-fixtures](harness-learn.md#eval--parity-fixture-suite)) after hook or adapter changes.
   Fixture failures ratchet into hooks, skills, or a documented matrix gap — never
   weaken the fixture to look green.

Checked-in memory for one-router / CLI-owned MCP / project-mode Caveman:
`.memory/memory/constraints/host-parity-one-router-cli-owned-mcp-project-mode-caveman.md` (repo-only).
See also the [hook trigger map](hook-trigger-map.md).

## Tool-output replacement

No supported host has a proven PostToolUse replacement for the tool-result
body in this tree. Grok can adapt `additionalContext` for SessionStart and can
show deny text. That does not replace the tool result. This delivery is a
manual store ([tool_output_store.py](../runtime/tool_output_store.py), `tool.py output-search`).
It does not claim the original bytes left the model window.

| Host | PostToolUse tool-output replacement |
| --- | --- |
| Claude Code | not proven |
| Codex | not proven |
| Grok | not proven |
| Gemini | not proven |
| Copilot | not proven |
| OpenCode | not proven |
| Cursor | not proven |
| Antigravity | not proven |
| Grok Bot | not proven |
| OpenBot | not proven |

## GAP-EXIT2 compensating UX checklist (Copilot, Cursor, OpenCode)

GAP-EXIT2-SENTENCE: GAP-EXIT2: ChaosEngine still emits decision=block or permissionDecision=deny and exit 2; verify host trust.

Do **not** pretend a hard process exit-2 block on these hosts. ChaosEngine still
emits `decision=block` / `permissionDecision=deny` and exit 2; owners must
verify trust and static surfaces.

- [x] Doctor human output shows `blockingGap` / GAP-EXIT2 warning for Copilot, Cursor, and OpenCode (`format_blocking_fidelity_warnings`). Grok is not in that warning.
- [x] Host parity row `GAP-EXIT2` stays documented with severity and proof test
- [x] After a deny, tell the owner to check project trust / hooks trust (Grok: `grok inspect --json`, `/hooks-trust`) and IDE Copilot trust — not “the tool was hard-blocked by exit code”
- [x] SessionStart / Heal locators remain available when marketplace plugins are absent
- [x] Exit-2 fidelity unit test remains green: `tests.scripts.test_chaos_engine_exit2_fidelity`

