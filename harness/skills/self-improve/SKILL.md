---
name: self-improve
description: "Post-delivery Learning Session, self-improvement, retrospective."
---

# self-improve — ChaosEngine learning & adapting

Full procedure and retrospective format: [references/session-procedure.md](references/session-procedure.md).

## When

- **Primary:** Learning Session after every final delivery (*self-improvement*, *retrospective*, *recursive learning session*). Never arm `gh pr merge --auto`.
- **Not:** every casual turn, and never the Learning Session PR's own merge.

## Dual track

| Track | Destination | Reference |
| --- | --- | --- |
| Harness (skills, hooks, stores, installer/doctor) | GitHub issue only (never local queue or chat) | [activation.md](references/activation.md) |
| Product (enhancements for product under dev) | Queued issues via `learning.py --track product` | [product-track.md](references/product-track.md) |

- Taxonomy: [observation-taxonomy.md](references/observation-taxonomy.md). Adopt/reject: [research-adopt-reject.md](references/research-adopt-reject.md). Meta-calibration: [meta-skill-calibration.md](references/meta-skill-calibration.md). Skill sync: [cross-agent-skill-sync.md](references/cross-agent-skill-sync.md). Trace-to-skill: [trace-to-skill-and-placement.md](references/trace-to-skill-and-placement.md). Rule promotion: [owner-gated-rule-promotion.md](references/owner-gated-rule-promotion.md).
- Roadmap: [self-improve-master-plan.md](../../references/harness-learn.md#chaosengine-self-improve-master-plan). Firewall: [context-firewall.md](../../references/context-firewall.md).
- Offline cadence: `meta_optimize.py review` ([meta-optimize](../../references/meta-optimize.md)); opt-in PRs: `draft_skill_pr.py` ([draft-skill-pr](../../references/draft-skill-pr.md)).

## How & retrospective close

Wrap `learning.py`; never auto-install patches or write unverified output into trusted memory/skills. Lessons need named outcomes. Write-backs: Memory (`tool.py memory save --stdin`), MemPalace KG (`tool.py brain kg-add|tunnel`), Graphify maintenance flag ([retrieve-first](../../references/retrieve-first.md#the-completion-half)).

Write the learning retrospective only after the merge SHA exists and after subagents and monitors have exited. A non-required check must not start the note and must not be the only reason the note waits. Abstract/generalize corrections and failures, dedupe against `main` + open/closed issues, then file surviving rules under the #417 gate via `gh` on configured upstream (`CHAOS_ENGINE_UPSTREAM_REPO` or repository git remote) for CE or the project that uses ChaosEngine after owner approval. Close with `nothing actionable` (when empty) or `awaiting approval:` drafts + Evidence pack (`runtime/ticket_evidence.py`: date, tip SHA, PR/issue URLs, CI URLs, log excerpt, checkpoint; fail closed without `<!-- evidence-pack: waived -->`), followed by the mandatory **User-Aided RSI Closing Brief** (Tracked Findings with clickable GitHub URLs or `nothing actionable`, `## User-Gated Decisions` table `Decision | Options | Recommendation` via read-only `owner-consult` when trade-offs are non-trivial or explicit `None — zero undecided user-gated decisions`, and an explicit owner approval prompt).
