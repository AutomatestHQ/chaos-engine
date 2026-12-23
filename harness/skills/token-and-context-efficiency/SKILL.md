---
name: token-and-context-efficiency
description: "Optimize token spend, prompt cache, and routing."
license: MIT
permissions:
  - read
---

# Token and Context Efficiency

1. **One Task, One Session:** Fresh thread per task; write a workspace handoff receipt near window limits.
2. **Cache Prefix:** `cache_read` (~0.1x), `cache_write` (~1.25x), `uncached_input` (1x), `output` (3-5x). Keep rules, MCP schemas, and model static mid-loop.
3. **`@` Precision & Routing:** Attach exact files/diffs; route `Ask` -> `Plan` (zero edits) -> `Build` (2x `Fast` only on P0s); interrupt drift early.
4. **Brain Retrieve-First:** Query Graphify (`tool.py brain explain`), MemPalace (`tool.py retrieve --store mempalace`), or Native Memory (`tool.py memory query`) before broad `rg` ([brain-retrieval](../brain-retrieval/SKILL.md)).
5. **Usage & Wake Economy:** No ack-only peer wakes (`thanks`/`got it`). Reuse approved caches/artifacts (models, transcripts, proofs) across resets. One planned expensive pass (ASR, render, crawl), then justified slices. Quote quota % only from current-turn usage output; owner approval before cloud agents, extra machines, or paid services.
6. **CLI Context-Shield:** Project API CLI output (`--jq`/`--format json`); never dump `--schema`/`--usage` or base64 media ([prefer-cli-over-mcp](../../references/prefer-cli-over-mcp.md)).

- Cache & 90% compaction: [references/cache-and-compaction.md](references/cache-and-compaction.md); [async compression](references/async-compression-controller.md)
- Mode routing: [references/mode-and-model-routing.md](references/mode-and-model-routing.md)
- Budget check: [scripts/audit_context_budget.py](scripts/audit_context_budget.py)
