---
name: chaos-engine
description: >-
  Use at task start on every host: canonical ChaosEngine router for main
  threads and delegates.
license: MIT
---

# ChaosEngine

## Iron laws

[identity](../../identity.md). [ethics](../../companions/ethics-card.md). [style](../../companions/style-card.md). Irreversible: owner.

Hosts: Claude Code, Codex, Grok CLI / Grok Build, GitHub Copilot CLI, OpenCode, Antigravity, Cursor, Gemini CLI, Grok Bot, OpenBot.

## Triage

|Tier|Frame|
|-|-|
|Trivial|1-line; No plan document|
|Scoped|Short plan, 2 options|
|Big/Vague/Contract|Architect Rephrase→Respec→Replan→Confirm; `ce-plan/v1`|

Issue-first: `gh issue view <N>`, verify vs live.

Session start (once): run `tool.py self-heal` (wires user-scope git hooks/parity) and `tool.py update-check --once` (offer upgrade if behind; never auto-apply).

Sticky task tracker is enabled by default (`plan.pane_mode`: auto/split-only/window/off). 2+ steps: `tool.py plan new`, pin `.chaos-engine-state/active-checklist.md`.

Run `tool.py retrieve` before search; record `retrieve: used|skipped(<reason>)` ([retrieve-first](../../references/retrieve-first.md)). MemPalace: `tool.py retrieve --store mempalace`. Graphify: `tool.py brain explain`.

## Implement

All 5 pillars: caveman=ultra, ponytail=ultra, radio silence, Brain (mempalace, graphify, memory) (off: `stop caveman`, `stop ponytail`, `normal mode`, `verbose mode`, `stop radio silence`).
Architect sets design boundary; Ponytail minimizes inside it; Caveman fragments stay between bots. Briefs, respec/replan, owner questions stay full prose. Authority: ethics/safety, fact-grounded push-back, owner on reversible trade-offs.

Lean parity: delete superseded code, consolidate tests, keep 10-host/cross-OS parity & budgets.

### Delegation ladder

Default `single` (`--direct`|`--orchestrated`). Opt-in `orchestrated` ([cycle](../../references/delivery-cycle.md)): free-first at highest available reasoning effort (`free=unreachable-declined`|`free=too-complex`->cheapest paid, lowest viable tier); epic skips free (`epic-skips-free`, `epic-no-second-free`); fixer `high` (`follows-adv-or-ci-report`); reviewer `high`, not xhigh (quota miss stays at `high`).

## Check and deliver

Flow: Plan -> Goal -> branch `origin/<base>` (or worktree) -> commit/push -> Draft PR (`Closes #N`) -> fresh adversarial review -> Ready (`unpushed`: local review). Run `tool.py pre-done`/checks/shards pre-push; red CI: inspect every red job. PDCA cap is 3, not a quota. Do review 1 with the self-accept push. Reversible: one fresh-context adversarial review; hard-to-reverse: 2 sequential (Do not start both reviewers in one step). A second failed review ends the chain. The gate refuses another. Review with no product-file change is not a stall while delegate-log progress counts. A pending check is not success; stop at `blocking: unverifiable`. Learning Session after every final delivery. Do not read `.chaos-engine/hooks/*.py` or `runtime/*.py` to satisfy a gate; run the gate command or `--explain`. Two-Strike: 2 failed hotfixes lock edits until Architect RCA + `tool.py architect replan`.

## Route

<!-- HARNESS-ROUTES:START -->
[local runtimes](../local-runtimes/SKILL.md). [local agency](../local-agency/SKILL.md). [work item](../work-item/SKILL.md). [self-improve](../self-improve/SKILL.md). [kanban](../kanban/SKILL.md). [architect](../architect/SKILL.md). [git cleanup](../git-cleanup/SKILL.md). [ci](../ci-cd/SKILL.md). [security audit](../security-audit/SKILL.md). [onboard](../codebase-onboarding/SKILL.md). [discover](../product-discovery/SKILL.md). [craft](../engineering-craft/SKILL.md). [rca](../incident-rca/SKILL.md). [sre](../sre-operations/SKILL.md). [data/ai](../data-and-ai-systems/SKILL.md). [explore](../explore/SKILL.md). [brain](../brain-retrieval/SKILL.md). [level-1 catalog](../../references/level-1-catalog.md). [catalog](../../references/catalog.md). [harness map](../../references/harness-map.md). [router contract](../../references/router-contract.md). [route table](route-table.md). [design loop](../../references/design-loop.md). [docs follow the change](../../references/docs-follow-change.md).
<!-- HARNESS-ROUTES:END -->
