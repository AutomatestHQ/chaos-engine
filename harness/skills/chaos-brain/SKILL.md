---
name: chaos-brain
description: "Route 5-layer cognitive memory, continual learning & vault."
license: MIT
---

# ChaosBrain

Five-layer cognitive memory router. Query the narrowest layer before blind `rg`.

| Layer | Store | CLI (`tool.py`) |
| --- | --- | --- |
| Episodic/Semantic | MemPalace | `retrieve --store mempalace "<q>"`, `brain kg-query "<anchor>"` |
| Structural Graph | Graphify | `brain explain <symbol>`, `graphify affected` |
| Declarative | Native Memory | `memory query "<constraint>"` |
| 4-Pillar Wiki | `[Business Domain\|Product\|Technical\|Decisions]` | `vault status\|rebuild-index\|lint`, `kb brief "<q>"` |
| Procedural | Skill Tree | `brain skill "<intent>"`, `catalog` |

Hybrid: semantic + lexical + graph first; verify cited lines on disk before edits.
Continual learning: each delivery is a training episode (`Session -> Wiki -> Skill`) with tombstones.
Maintain: `brain status\|map\|explain`, `stores status\|refresh`, `vault status\|rebuild-index\|lint`.

Refs: [architecture](references/cognitive-memory-architecture.md), [lifecycle](references/lifecycle-and-continual-learning.md), [brain-retrieval](../brain-retrieval/SKILL.md).
