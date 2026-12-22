# Deep Gap, Conflict & Wave Reasoning

Load for backlog grooming, multi-epic programs, audits, and wave plans.

## 1. Evidence-Over-Narrative Grounding
- Read live `origin/main` paths, line numbers, helpers, and open PRs first; never trust titles/summaries alone.
- Check partial landings; extend existing modules rather than duplicating.
- Detect pin-holds and active PR locks before touching contested lines.

## 2. Five-Layer Holistic Gap Audit
Audit every proposal across all 5 layers before locking specs:
1. **Lifecycle & State**: cold install, upgrade, partial failure, rollback, cleanup; unique session IDs, absolute error paths, zero temp/backup drift.
2. **Self-Healing & Feedback**: detect missing/misconfigured parts at runtime, auto-heal with root-cause errors, persist retro lessons to ChaosBrain.
3. **Cross-OS & Non-Admin**: verify commands, paths, and hooks on Linux, macOS (Intel/Apple Silicon), and Windows (PowerShell 7+/Git Bash) without admin.
4. **Provider Parity & Immutability**: validate official host specs; keep upstream ChaosSkills immutable and isolate overrides in ChaosBrain DSL.
5. **Context Economics**: merge overlapping skills into canonical hubs, ratchet always-loaded budgets down, move deep playbooks to on-demand L2 cards.

## 3. Two-Axis Conflict Resolution
- **Semantic (`S1..Sn`)**: flag clashes on hub topology, indexes, rule precedence (consult-first vs. radio-silence), duplicate linters, and guard order (advisory vs. blocking). Assign **one** owner; rebase downstream specs onto it.
- **Physical File Ownership**: map streams to exact paths. Serialize files touched by 2+ streams (`W1 -> W2 -> W3`) with zero concurrent edits. Protect pin-holds via line disjointness or exit exclusion.

## 4. Topological Wave DAG & Disjoint Swimlanes
- Order minimal sequential waves (`Wave 0..N`) strictly from real contract/file edges.
- Split multi-REQ tickets so independent items ship early while rebased ones wait.
- Assign file-disjoint parallel lanes (`0A || 0B || 0C`) per wave for zero conflicts.
- Set deterministic exit gates: verify commands, budget caps, cross-OS checks, pin-hold exclusions.

## 5. Consultant & Grooming Discipline
- Default to read-only analysis + trade-offs with **one** pick before changing shared defaults.
- Keep backlog grooming static (zero test-suite execution); record verify commands in acceptance gates.
