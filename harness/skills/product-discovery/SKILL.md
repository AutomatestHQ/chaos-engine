---
name: product-discovery
description: "Use to turn ambiguous asks into decision-ready specs and slices."
license: MIT
permissions:
  - read
  - write
---

# Product Discovery

Ambiguous asks -> decision-ready specs. Load ONE card.

## Cards

| Need | Load |
| --- | --- |
| Users, problems, outcomes | [problem-and-user-modeling.md](references/problem-and-user-modeling.md) |
| Spec and acceptance criteria | [spec-and-acceptance.md](references/spec-and-acceptance.md) |
| Slicing and prioritization | [slicing-and-prioritization.md](references/slicing-and-prioritization.md) |
| 5-lens committed council | [advisory-panel.md](references/advisory-panel.md) |
| Frontier interviews & GLOSSARY.md | [frontier-glossary-and-slices.md](references/frontier-glossary-and-slices.md) |
| Product, Business & Executable DSL Layers (`L0-L2` + Scouts + BAU) | [domain-business-dsl-layers.md](../../references/domain-business-dsl-layers.md) |

## Rules

- Brain first: check Native Memory (`tool.py memory query`) for hard constraints and MemPalace (`tool.py retrieve --store mempalace`) for prior product decisions.
- No solution before problem statement.
- Every spec has measurable acceptance and non-goals.
- Prefer vertical slices that ship value.
