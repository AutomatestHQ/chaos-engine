# Memory and retrieval

Source of truth: [retrieve-first](../../harness/references/retrieve-first.md).

Before running broad `grep` or directory walks, query `tool.py retrieve QUERY`. ChaosEngine combines durable cross-session memory, Graphify structural call graphs, compiled Business KB pages (`tool.py kb`), and all 120+ indexed Level 2 skill reference cards (`harness-index.json`) in a single bounded lookup.

```mermaid
flowchart TD
    accTitle: Retrieve before search
    accDescr: Broad lookups route to Memory, MemPalace, Graphify, or the offline BM25 index first; exact disk files remain authoritative.
    Q[Question or Task] --> R{Named exact file?}
    R -->|No| Store[Memory / MemPalace / Graphify]
    Store -->|Configured store absent| BM25[Offline BM25 L2 + Wiki Index]
    BM25 --> Read[Targeted Line-Range Read]
    R -->|Yes| Read
```

## Tiered lookup & offline resilience

1. **Configured stores (Memory, MemPalace, Graphify):** Answered via bounded subprocess/IPC calls. When two stores disagree or files changed on disk, **the repository source file wins**.
2. **Offline BM25 lexical fallback (`store = "local-index"`):** Whenever external stores are unconfigured (`degraded_external=true`), `tool.py retrieve` ranks Level 1 + Level 2 `skills/*/references/*.md` cards alongside `<overlay>/wiki/` and `docs/business-kb/` notes in milliseconds (`< 15 ms` warm index) without failing open to zero hits.
3. **Domain & code impact:** For product features, `tool.py kb build-kb` synthesizes cited capability, journey, and business-rule notes from source ASTs, and `tool.py kb impact <symbol-or-url>` surfaces matching rules and missing test pyramid layers.

## Next steps

- [Brain node architecture](../guides/brain-node.md)
- [How ChaosEngine thinks](how-chaosengine-thinks.md)
- [Delivery loop](delivery-loop.md)
