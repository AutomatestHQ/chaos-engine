# External Harness Intake

Study pinned external sources without executing their code, installers, or hooks. Full checklist, filing gate, and worked example: [study-procedure.md](study-procedure.md).

## Workflow
1. **Intake & pin:** source URL/path, question, target, 40-hex SHA, SPDX license, prior pin.
2. **Local first:** check local skill index, rules/hooks, and anti-bloat gates.
3. **Inventory:** list skills/rules/hooks with `path + SHA`; never copy code/prompts; check per-file SPDX (reject GPL/AGPL taint and `pickle`).
4. **Decide:** assign verdict (`already-have`, `improve-existing`, `new`, `reject`), add do-not-adopt list, file tracked proposal (no silent edits).
5. **Prune:** retire zero-use items and dedupe by intent.

| Verdict | Action | Ticket? |
| --- | --- | --- |
| `already-have` | Cite local owner | Never |
| `improve-existing` | Smallest edit | If `use-case:` + dedupe pass |
| `new` | Anti-bloat (§6) pass | Cap 3 REQs |
| `reject` | Record reason | Never |

No surviving row → short disposition, no new issue. Safety findings may file under #417.
