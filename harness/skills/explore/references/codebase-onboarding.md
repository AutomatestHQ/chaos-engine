# Codebase Onboarding

5-step loop: Topology -> Domain -> Invariants -> Verification -> Risk Map. Load ONE card.

## Cards

| Need | Load |
| --- | --- |
| Repo layout, entrypoints, dependencies | [repo-cartography.md](repo-cartography.md) |
| Domain model, data, boundaries | [domain-and-data-model.md](domain-and-data-model.md) |
| Runtime, config, lifecycle | [runtime-and-lifecycle.md](runtime-and-lifecycle.md) |
| Tests, CI, quality gates | [test-and-ci-discovery.md](test-and-ci-discovery.md) |
| Synthesize onboarding map | [product-map-synthesis.md](product-map-synthesis.md) |
| Legacy/authorized recovery evidence & unknowns | [recovery-evidence.md](recovery-evidence.md) |
| Build Product/Business `L0-L2` & custom Business DSL layer | [domain-business-dsl-layers.md](../../../references/domain-business-dsl-layers.md) |
| Build a unified shared brain across any N repositories | [shared-multi-repo-brain.md](shared-multi-repo-brain.md) |
| Standalone SE craft, perf & portability | [engineering-craft](../../engineering-craft/SKILL.md), [architect](../../architect/SKILL.md) |

## Rules

- Brain first: Graphify (`tool.py brain explain`) for topology/callers, MemPalace (`tool.py retrieve --store mempalace`) for architecture history, Native Memory (`tool.py memory query`) for invariants.
- Read before edit. Never guess framework; check manifests.
- Record unknowns explicitly; do not fabricate.
- Output one `onboarding-map.md` with evidence paths.
