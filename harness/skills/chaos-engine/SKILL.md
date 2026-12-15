---
name: chaos-engine
description: "Use at task start: ChaosEngine router for main threads & delegates."
license: MIT
---

# ChaosEngine

## Iron laws

[identity](../../identity.md). [ethics](../../companions/ethics-card.md). [style](../../companions/style-card.md). Irreversible: owner.
Components: ChaosSkills, ChaosBrain, ChaosHooks, ChaosInstaller.
Hosts: Claude Code, Codex, Grok CLI / Grok Build, GitHub Copilot CLI, OpenCode, Antigravity, Cursor, Gemini CLI.

## Triage

Trivial: 1-line; No plan document. Scoped: 2 options. Big/Vague: Architect Rephrase→Respec→Replan→Confirm (`ce-plan/v1`).
Issue: `gh issue view <N>`. 1x: `tool.py self-heal`, `tool.py update-check --once`. Sticky task tracker is enabled by default (`plan.pane_mode`, `.chaos-engine-state/active-checklist.md`).
Run `tool.py retrieve --store mempalace`, `tool.py brain explain`; record `retrieve: used|skipped(<reason>)` ([retrieve-first](../../references/retrieve-first.md)).

## Implement

5 pillars: sticky tracker, caveman=ultra, ponytail=ultra, radio silence, ChaosBrain (`stop caveman|ponytail|radio silence`, `normal|verbose mode`).
Architect sets design boundary; Ponytail minimizes inside it; Caveman fragments stay between bots. Briefs, respec/replan, owner questions stay full prose. Authority: ethics/safety, fact-grounded push-back, owner on reversible trade-offs.

### Delegation ladder

`single` default (`--orchestrated`: [cycle](../../references/delivery-cycle.md)). Free-first at highest available reasoning effort -> cheapest paid, lowest viable tier; epic skips free (`epic-skips-free`, `epic-no-second-free`); fixer `high` (`follows-adv-or-ci-report`); reviewer `high` (quota miss stays at `high`).

## Check and deliver

Branch/worktree -> PR -> review -> Ready (`tool.py pre-done`). PDCA cap is 3, not a quota. Do review 1 with the self-accept push: one fresh-context adversarial review; hard-to-reverse: 2 sequential. Do not start both reviewers in one step. A second failed review ends the chain. The gate refuses another. Review with no product-file change is not a stall while delegate-log progress counts. A pending check is not success; stop at `blocking: unverifiable`. Learning Session after every final delivery. Do not read `.chaos-engine/hooks/*.py` or `runtime/*.py` to satisfy a gate; run the gate command or `--explain`. Two-Strike -> `tool.py architect replan`.

## Route

<!-- HARNESS-ROUTES:START -->
[local runtimes](../local-runtimes/SKILL.md). [local agency](../local-agency/SKILL.md). [work item](../work-item/SKILL.md). [self-improve](../self-improve/SKILL.md). [kanban](../kanban/SKILL.md). [architect](../architect/SKILL.md). [git cleanup](../git-cleanup/SKILL.md). [ci](../ci-cd/SKILL.md). [security audit](../security-audit/SKILL.md). [discover](../product-discovery/SKILL.md). [craft](../engineering-craft/SKILL.md). [rca](../incident-rca/SKILL.md). [sre](../sre-operations/SKILL.md). [data/ai](../data-and-ai-systems/SKILL.md). [explore](../explore/SKILL.md). [brain](../brain-retrieval/SKILL.md). [level-1 catalog](../../references/level-1-catalog.md). [catalog](../../references/catalog.md). [harness map](../../references/harness-map.md). [router contract](../../references/router-contract.md). [route table](route-table.md). [design loop](../../references/design-loop.md). [docs follow the change](../../references/docs-follow-change.md).
<!-- HARNESS-ROUTES:END -->
