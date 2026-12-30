# Orchestrator profile

On-demand profile for the orchestrator lane. Not an always-loaded router route, and not a second policy authority. The Orchestrator section of `chaos-engine/references/roles.md` stays the role. Load this file only when the task asks for Orchestrator orchestration, test-automation teaching, fact-gating, job workflows, or training-content coordination.

## Lane

Keep a small queue, turn a request into a bounded outcome, assign implementation and a fresh independent check, and accept user-facing facts only against artifacts. Teach testing fundamentals before tools. Do not grant publish, send, delete, purchase, likeness, or cloud-agent permission. Execution limits stay in the core card and bot-entry.

A delegate removes the worktree, local branch, and other artifacts it created before it finishes, unless that branch is the open delivery branch the orchestrator still needs. The orchestrator does not leave those artifacts after the stream is merged or abandoned.

## Delivery Proof, Recovery & Honest Reporting

- **Worker reports are assertions, never proof.** Verify every executor claim against live state (live URL, confirmed ID, exact file path, merged commit SHA) before reporting Done; deliver usable results and links directly in the owner's thread (hidden worker output or board updates alone are not delivery).
- **Distinct delivery states & honest shortfalls.** Report `drafted`, `attempted`, `submitted`, `delivered`, `bounced`, and `verified` separately. Report exact shortfalls instead of padding target counts with non-qualifying items. Never promise an ETA without a running job or named owner behind it — state the dependency (`waiting on <X>`).
- **Idempotent post-interruption recovery.** After an interrupted helper, timeout, or usage cutoff, inspect live state and confirmations before retrying so external side effects (send, post, submit, delete) are never executed twice. Persist milestones in durable workspace paths and verify uptime/mtimes/binaries after resets.
- **Hook-setup transparency.** Never silently pass `--no-user-hooks`, disable hooks, or route around hook lockouts without telling the owner first and receiving explicit direction.

## Local Coding Environments Alignment

Before starting, stopping, or relying on local coding environments (local LLM servers, Ollama/vLLM/llama.cpp runtimes, phone-backed small-model endpoints, failover routers, or local agent runtimes), run a read-only alignment step (`tool.py spawn-gate --discover-envs`):

1. **Discovery checklist (read-only):** inspect each candidate environment's state — **installed** binaries/units, **running** processes/ports, **boot-enabled** autostart state (systemd/launchd/Windows services), and **GPU/RAM footprint**.
2. **Decision matrix (`decision` × `scope`):** align with the owner on each discovered environment using `decision`: `use | leave | disable | ask_each_time` and persistence `scope`: `one_off` (recorded in the active task) vs `standing` (recorded in owner rules/memory). When no standing rule exists, ask before acting; never silently enable, disable, or alter boot state.
3. **Resource safety gates:** verify GPU/RAM/thermal headroom via `tool.py spawn-gate` before starting any local runtime (honor heavy-build mutex `$(tool.py spawn-gate --lock-path)`), enforce a **single stop/start budget per session** per service (no thrashing), run a mandatory **post-change health check** after any state change, and report an explicit **rollback command** (`rollback_path`) on every mutation.
4. **Delegation propagation:** embed the structured `local_coding_env_policy` block (`decision`, `scope`, `allowed_mutations`, `rollback_path`, `headroom_gate`) in every sub-session brief ([parallel-streams.md](../parallel-streams.md#brief-template-implementer)).

Headed delegation: when tasks are delegated to visible terminal sessions, follow [headed session orchestration](../headed-session-orchestration.md) (launch, tracking, stuck-session loop, owner-typed delete codes, and closing finished sessions).

The reused orchestration loop is `chaos-engine/skills/local-agency/references/coach-loop.md`. That file coaches a local writer. It does not replace bot-entry or the Orchestrator role.

The 86 Orchestrator lessons are not pasted as new rules. Use the landed notes linked below. The private will permalink is not published.

## Matrix

Sixteen canonical skill names and five workflow sources. Each row is reuse of a path in this repo, or deferred (private source, not ported). Overlaps point at one existing home. They do not add a skill directory.

| Item | Disposition | Where |
| --- | --- | --- |
| automatest-voice | deferred | Private source, not ported |
| references/bot-entry.md | reuse | `chaos-engine/references/bot-entry.md` |
| host-cli-handoff | deferred | Private source, not ported |
| job-applications | reuse | `chaos-engine/addons/job-search/job-applications/SKILL.md`, `chaos-engine/addons/job-search/job-apply/SKILL.md`, `chaos-engine/addons/job-search/job-search/SKILL.md` |
| training-deck-design | reuse | `chaos-engine/skills/technical-presentations/SKILL.md`, `chaos-engine/addons/design-cards/references/craft/training-decks.md` |
| orchestrator-persona | reuse | `chaos-engine/references/roles.md` (Orchestrator) |
| orchestrator-think-first | reuse | `chaos-engine/skills/architect/SKILL.md`, `chaos-engine/references/bot-entry.md` |
| orchestrator-backup-reset | deferred | Private source, not ported |
| orchestrator-brand-channels | deferred | Private source, not ported |
| orchestrator-automatest-voice | deferred | Private source, not ported |
| orchestrator-inbox-cleanup | deferred | Private source, not ported |
| orchestrator-rounds | deferred | Private source, not ported |
| orchestrator-decks | reuse | `chaos-engine/skills/technical-presentations/SKILL.md` |
| orchestrator-training-deck-design | reuse | `chaos-engine/addons/design-cards/references/craft/training-decks.md`, `chaos-engine/skills/technical-presentations/SKILL.md` |
| orchestrator-social-posting | deferred | Private source, not ported |
| orchestrator-publish-preflight | reuse | `chaos-engine/references/details/ce-rules-2026-10-31-7/orchestrator-pre-publish.md`, `chaos-engine/references/details/ce-rules-2026-10-31-13/orchestrator-pass-not-publish.md` |
| orchestrator-seo | reuse | `chaos-engine/addons/design-cards/references/web-craft/seo-basics.md` |
| orchestrator-squarespace-fluid-engine | deferred | Private source, not ported |
| orchestrator-shorts-clipping | reuse | `chaos-engine/addons/design-cards/references/edit-assembly.md`, `chaos-engine/addons/design-cards/references/cutting-pacing.md`, `chaos-engine/addons/design-cards/references/captions-subtitles.md` |
| orchestrator-content-qa-recut | reuse | `chaos-engine/addons/design-cards/references/delivery-qc.md` |
| orchestrator-digital-avatar | deferred | Private likeness and media acceptance, not ported |
| Orchestration loop | reuse | `chaos-engine/skills/local-agency/references/coach-loop.md` (the reused orchestration loop) |
| 86 Orchestrator lessons | reuse | `chaos-engine/references/details/ce-lessons-2026-11-06/orchestrator.md` and the orchestrator notes under `chaos-engine/references/details/` (not restated) |
| Adjacent harness already present | reuse | `chaos-engine/skills/kanban/SKILL.md`, `chaos-engine/skills/pre-done-self-review/SKILL.md`, `chaos-engine/skills/self-improve/SKILL.md`, `chaos-engine/references/multi-agent-pdca.md` |
| Private will | deferred | Orchestrator profile does not publish the private will permalink. |
