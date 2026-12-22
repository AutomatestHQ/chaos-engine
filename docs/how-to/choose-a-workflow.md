# Choose a workflow

Source of truth: [execution workflows](../../harness/references/execution-workflows.md).

ChaosEngine defaults to **single mode**: one engineer explores, implements, tests, opens a Draft PR, triggers one fresh-context adversarial review beside CI, and promotes to Ready when green. Multi-agent execution stays strictly opt-in.

```mermaid
flowchart TD
    accTitle: Workflow selection
    accDescr: A tight change stays solo. Large multi-epic work runs solo wave-by-wave by default, or orchestrated only when the owner opts in.
    Start[Incoming Task] --> Intake{External ticket or greenfield?}
    Intake -->|Ticket URL / key| Hydrate[tool.py intake URL --seed-plan]
    Intake -->|Local task| Scope{Scope & coupling}
    Hydrate --> Scope
    Scope -->|1 file / bugfix| Direct[Solo Direct Fix + Verify]
    Scope -->|Feature / multi-wave| Single[Solo Waves + Fresh Review on Draft PR]
    Scope -->|Disjoint parallel slices + owner opt-in| Orch[--orchestrated Team + Wave Merge]
```

## Decision matrix

| Work shape | Recommended command / posture | Why |
| --- | --- | --- |
| **Single file / clear regression** | Direct fix + focused `pytest` / test run | Zero orchestration overhead |
| **Multi-wave feature or epic** | Default **single mode**: commit green waves on a fresh branch, open Draft PR, then run one fresh-context review | Eliminates subagent drift and merge conflicts |
| **Ticket from Jira / Azure / GitHub / GitLab** | `python3 .chaos-engine/tool.py intake <ref> --seed-plan` | Normalizes ACs and seeds live `ce-plan` steps |
| **Independent disjoint modules (opt-in)** | Add `--orchestrated` (`execution.mode = "orchestrated"`) | Bounded parallel implementers with shared plan |
| **Domain / endpoint blast radius check** | `tool.py kb impact <symbol-or-route>` | Lists rules, journeys, and missing test pyramid layers |

## Next steps

- [Delivery loop](../explanation/delivery-loop.md)
- [How ChaosEngine thinks](../explanation/how-chaosengine-thinks.md)
- [Keywords glossary](../reference/keywords.md)
