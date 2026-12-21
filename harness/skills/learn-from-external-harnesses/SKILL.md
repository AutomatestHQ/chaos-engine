---
name: learn-from-external-harnesses
description: "Scan and map ideas from external repos or agent harnesses."
---
# Learn from external harnesses

Study pinned external sources without running their code, installers, or hooks. Full §1–§8 checklist, filing gate, speaker table, and worked example: [references/study-procedure.md](references/study-procedure.md).

## Workflow

1. **Intake & pin:** name source URL/path, question, local harness target, 40-hex commit SHA, licence/SPDX, and prior studies (`previous pin: none` or delta).
2. **Inventory local first:** check local skill index, rules/hooks, and anti-bloat gates first.
3. **Inventory source:** list skills, rules, hooks, always-on cost with `path + SHA`; never copy prompts or code. Check per-file SPDX (MIT importing GPL/AGPL taints) and reject `pickle` caches.
4. **Map & decide:** assign every idea one verdict below, produce an explicit **do-not-adopt** list, and output a tracked disposition or ticket proposal (no silent edits or auto-merged PRs).
5. **Periodic prune:** track trigger counts on review cadence; retire zero-use items and dedupe by intent.

## Verdict & filing gate

| Verdict | Action | Ticket / REQ? |
| --- | --- | --- |
| `already-have` | Cite local owner; add nothing | Never |
| `improve-existing` | Smallest edit to existing owner | Yes, if `use-case:` + dedupe pass |
| `new` | Only if all anti-bloat gates (§6) pass | Yes, cap 3 REQs unless owner raises |
| `reject` | Record reason (licence, bloat, duplicate, second runtime) | Never |

If no row survives as `improve-existing` or `new`, return a short disposition with no lessons spec and no new issue. Safety findings may still file under #417's near-miss rule. Every owner preference cites message id + verbatim quote.
