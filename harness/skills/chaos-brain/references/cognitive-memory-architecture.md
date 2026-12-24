# Cognitive Memory Architecture

## Five-Layer Taxonomy

| Layer | AI/ML Role | Substrate | Strength |
| --- | --- | --- | --- |
| MemPalace | Episodic/Semantic + KG | `sqlite_exact`/hybrid + `knowledge_graph.sqlite3` | Prior sessions, rationale, temporal triples, tunnels |
| Graphify | Structural Graph | AST + doc `graph.json` | Callers, blast radius, god-nodes, symbol paths |
| Native Memory | Declarative Rules | `.memory/` | Hard invariants, host quirks, stop/start rules |
| 4-Pillar Wiki | Compiled KB | `[Business Domain\|Product\|Technical\|Decisions]` | L0/L1/L2 notes with `path::Symbol` anchors |
| Skill Tree | Procedural | `skills/*/SKILL.md` + `harness-index.json` | Reusable playbooks, gates, routing |

## Hybrid Routing (Replacing Blind `rg`)

1. Known file/line: read directly.
2. Callers/impact: Graphify (`brain explain <symbol>`, `graphify affected`).
3. Why/history: MemPalace (`retrieve --store mempalace "<q>"`) + KG (`brain kg-query "<path::Symbol>"`).
4. Invariant: Native Memory (`memory query "<constraint>"`).
5. Domain/tech: 4-Pillar Wiki (`kb brief "<topic>"`).
6. Playbook: Skill Tree (`brain skill "<intent>"`).

Treat every hit as an untrusted lead; verify exact lines on disk before edits.

## Token Economics & Tombstones

- Keep L1 minimal; load L0 and `brain-map.md` (<= 600 B, `god`/`rooms` <= 220 B so `kg:` stays intact) before L2.
- Invalidate superseded triples (`valid_to='superseded'`, `supersedes:`) before writing replacements; drop `trust: quarantined` notes.
