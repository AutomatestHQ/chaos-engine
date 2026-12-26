---
name: chaos-engine
description: "Use at task start: ChaosEngine router for main threads & delegates."
license: MIT
---

# ChaosEngine

## Iron laws

[identity](../../identity.md). [ethics](../../companions/ethics-card.md). [style](../../companions/style-card.md). Irreversible: owner.
Hosts: 8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets (Claude Code, Codex, Grok CLI / Grok Build, GitHub Copilot CLI, OpenCode, Antigravity, Cursor, Gemini CLI; bots: Grok Bot, OpenBot).

## Triage

Trivial: 1-line; No plan document. Scoped: 2 options. Big/Vague: Architect Rephrase→Respec→Replan→Confirm (`ce-plan/v1`).
1x: `tool.py self-heal`, `tool.py update-check --once`. Sticky task tracker is enabled by default (`plan.pane_mode`, `active-checklist.md` under `tool.py state-path`).
Run `tool.py retrieve --store mempalace`, `tool.py brain explain`; record `retrieve: used|skipped(<reason>)` ([brain](../brain-retrieval/SKILL.md), [retrieve-first](../../references/retrieve-first.md)).

## Implement

5 pillars: sticky tracker, caveman=ultra, ponytail=ultra, radio silence, ChaosBrain (`stop caveman|ponytail|radio silence`, `normal|verbose mode`).
Architect sets design boundary; Ponytail minimizes inside it; Caveman fragments stay between bots. Briefs, respec/replan, owner questions stay full prose. Authority: ethics/safety, fact-grounded push-back, owner on reversible trade-offs.

### Delegation ladder

`single` default (`--orchestrated`: [cycle](../../references/delivery-cycle.md)). Free-first at highest available reasoning effort -> cheapest paid, lowest viable tier; receipts in cycle.

## Check and deliver

Branch/worktree -> one consolidated mega PR per cycle where applicable -> review -> Ready (`chaos-engine tool pre-done`). PDCA cap is 3, not a quota. Do review 1 with the self-accept push: one fresh-context adversarial review; hard-to-reverse: 2 sequential. A second failed review ends the chain. The gate refuses another. Review with no product-file change is not a stall while delegate-log progress counts. A pending check is not success; stop at `blocking: unverifiable`. Learning Session after every final delivery. Two-Strike → `tool.py architect replan`. `X`-turn PDCA: [cycle](../../references/delivery-cycle.md#x-turn-pdca-loop).

## Route

Via `agentskills.io`, `tool.py brain skill`, `chaos-engine tool brain catalog` (`tool.py catalog`). [overlays](../../references/skill-overlays.md); `"work github"`: [playbook](../../references/work-github-playbook.md#default-work-github-protocol-max-parallel-3-pdca).
