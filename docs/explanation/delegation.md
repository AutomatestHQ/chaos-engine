# Delegation

Source of truth: [delegation ladder](../../harness/skills/chaos-engine/SKILL.md#delegation-ladder), [roles](../../harness/references/roles.md).

The router owns delegation policy; this explanation covers how **single mode** and **orchestrated mode** fit together without adding ceremony to ordinary work.

```mermaid
flowchart LR
    accTitle: Delegation posture
    accDescr: Solo single-mode owns delivery end-to-end, while Draft PR verification adds one fresh-context adversarial reviewer; multi-writer orchestration stays opt-in.
    Solo[Single Mode Solo Author] -->|Draft PR opened| Rev[Fresh-Context Adversarial Reviewer]
    Rev --> Gate[Fix Findings & Promote Ready]
    OptIn[Opt-In --orchestrated] --> Team[Bounded Implementer + Reviewer + Tester]
```

## Roles & separation of concerns

- **Single mode (default):** Eliminates handoff friction, stale branch conflicts, and multi-writer drift across cohesive multi-wave deliveries. One clean fresh-context adversarial reviewer audits the opened Draft PR diff against CI and acceptance criteria before Ready promotion.
- **Orchestrated mode (`--orchestrated`):** Enabled explicitly by the owner for genuinely file-disjoint streams or large multi-team tasks using the five canonical roles (`orchestrator`, `implementer`, `reviewer`, `tester`, `mechanical-helper`).
- **Verification separation:** A writer never self-certifies active security scan findings or skips independent review on high-stakes/public contracts.

## Next steps

- [Choose a workflow](../how-to/choose-a-workflow.md)
- [Delivery loop](delivery-loop.md)
- [Keywords glossary](../reference/keywords.md)
