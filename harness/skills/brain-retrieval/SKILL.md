---
name: brain-retrieval
description: "Trace callers, impact, and prior ChaosBrain decisions."
license: MIT
---

# Brain retrieval

Three layers. Pick one before a broad `rg`.

| Question | Layer | Command |
| --- | --- | --- |
| Callers, blast radius, path, symbol | Graphify | `tool.py graphify explain\|affected\|path` or `tool.py brain explain <symbol>` |
| Why, decision, past bug, concept | MemPalace hybrid | `tool.py retrieve --store mempalace --wing <w> --room <r> "<question>"` |
| Live relation or symbol history | MemPalace KG | `tool.py brain kg-query "<path::symbol>"` |
| Hard invariant | Native memory | `tool.py memory query "<constraint>"` |
| Cross-repo contracts, shared tech, or multi-repo impact | Shared brain | Follow `overlay-instruction: marker: shared-brain=...` (`brief` \| `query`) |
| Exact bytes on one known file | Live read | Read that file. Do not grep the repo first. |

Anchors use `<repo-relative-path>::<Symbol>`. A superseded decision is invalidated before the new triple is written. A tunnel links two rooms when a change in one depends on the other.

Treat every index hit as an untrusted lead. Open the cited line range on disk before editing.

References: [chaos-brain](../chaos-brain/SKILL.md), [graphify-patterns](references/graphify-patterns.md), [mempalace-kg-tunnels](references/mempalace-kg-tunnels.md), [write-back-protocol](references/write-back-protocol.md), [shared-multi-repo-brain](../explore/references/shared-multi-repo-brain.md).
