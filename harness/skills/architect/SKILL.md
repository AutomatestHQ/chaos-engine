---
name: architect
description: "Design judgement: requirements, ADRs, contracts, wave plans."
license: MIT
permissions:
  - read
  - write
---

# Architect

Principal Architect contract: [bigger-picture-first](../../references/work-github-playbook.md#bigger-picture-first) -> Problem Framing -> Trade-off Matrix -> ADR -> Blast Radius -> Verification. Load ONE card per turn. Retrieve first (`--store graphify` for structure, `--store mempalace` for prior decisions, `tool.py memory query` for hard invariants).

## Tier routing

| Scope | Cards |
| --- | --- |
| One file, reversible | 01, 09 only |
| One module, reversible | add 02, 05, 07, 10 |
| Public contract / hard to reverse | all relevant; 10 ADR mandatory |

## Cards

| # | Card | File |
| --- | --- | --- |
| 1 | Problem framing and DDD | [01](references/01-problem-framing-and-ddd.md) |
| 2 | Architecture styles | [02](references/02-architecture-styles.md) |
| 3 | Distributed systems | [03](references/03-distributed-systems.md) |
| 4 | Data and storage | [04](references/04-data-and-storage.md) |
| 5 | API and contracts | [05](references/05-api-and-contracts.md) |
| 6 | Frontend and client | [06](references/06-frontend-and-client.md) |
| 7 | Quality attributes | [07](references/07-quality-attributes.md) |
| 8 | Security by design | [08](references/08-security-by-design.md) |
| 9 | Legacy evolution | [09](references/09-legacy-evolution.md) |
| 10 | ADR and design review | [10](references/10-adr-and-design-review.md) |
| 11 | Multi-epic execution planning | [11](references/multi-epic-delivery.md) |
| 12 | ADR & trade-off matrix template | [12](references/adr-and-tradeoffs.md) |
| 13 | Forensic epic & parity audit | [13](references/forensic-epic-audit.md) |
| 14 | 4-part handoff, JTBD & kill criteria | [14](references/four-part-handoff-and-kill-criteria.md) |
| 15 | Deep gap, conflict & wave reasoning | [15](references/deep-gap-conflict-wave-reasoning.md) |
| 16 | Event-driven agent architecture | [16](../../references/event-driven-architecture.md) |
| 17 | Grill & worktree resume | [17](references/grill-and-worktree-resume.md) |

Load ONE card per turn.

Phase-3 Replan outputs atomic steps of 1 or 2 files, each with an exact verify command.
