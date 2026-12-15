# 15. Deep Gap, Conflict & Wave Reasoning

Load for backlog grooming, multi-epic programs, cross-cutting reviews, and multi-stream wave plans.

## 1. Evidence-Over-Narrative Grounding
- Read live `origin/main` paths, line numbers, existing helpers, and open PRs before proposing edits; never trust issue titles or summaries alone.
- Verify partial landings first; extend existing modules over creating parallel duplicates.
- Detect upstream pin-holds and active PR locks before touching contested lines.

## 2. Five-Layer Holistic Gap Analysis
Audit every proposal across all 5 layers before locking specs:
1. **Lifecycle & State Safety**: cold install, upgrade, partial failure, rollback, and post-success cleanup — unique session IDs, absolute actionable error paths, zero leftover temp/backup drift.
2. **Self-Healing & Feedback Loops**: detect missing/misconfigured components on first runtime use, auto-heal deterministically with root-cause errors, and write retrospective lessons back to persistent ChaosBrain stores.
3. **Cross-OS & Least-Privilege**: verify commands, paths, and hooks across Linux, macOS (Intel + Apple Silicon), and Windows (PowerShell 7+ / Git Bash) without admin/root elevation.
4. **Provider & Abstraction Parity**: validate against official host specs; keep upstream ChaosSkills immutable and isolate user/project overrides in ChaosBrain DSL.
5. **Context & Token Economics**: merge overlapping guidance into one canonical hub, ratchet always-loaded budgets down, offload deep playbooks to L2 cards.

## 3. Two-Axis Conflict Detection & Resolution
- **Axis 1 — Semantic (`S1..Sn`)**: flag disagreements on topology (moved/merged hubs), canonical registries/indexes, precedence (consult-first vs. radio-silence), duplicate linters, and guard order (advisory vs. blocking). Declare **one** canonical owner and rebase downstream specs onto the settled contract.
- **Axis 2 — Physical File-Collision Ownership**: map every workstream to exact file paths. Any file touched by 2+ workstreams gets a strict serialized chain (`W1 -> W2 -> W3`) — zero concurrent edits on one file. Protect external pin-holds via line-level disjointness or explicit exclusion from zero-backlog exit.

## 4. Topological Wave DAG & Disjoint Swimlanes
- Group work into minimal sequential waves (`Wave 0..N`) driven only by real contract/file dependencies.
- Split multi-REQ tickets so independent requirements land early while rebased ones wait for hub/contract settlement.
- Assign strictly file-disjoint parallel swimlanes (`0A || 0B || 0C`) per wave for zero merge conflicts.
- Define deterministic wave and program exit gates: exact commands, numeric budget caps, clean-room cross-OS checks, and explicit pin-hold exclusions.

## 5. Consultant & Grooming Discipline
- Default to read-only analysis + trade-off comparison with **one** default pick before mutating shared defaults or cross-cutting architecture.
- Keep backlog grooming strictly static: zero test-suite execution during grooming; record verification commands inside acceptance gates for delivery runs.
