# Brain vendor decision

Decision record for Issue 536 (central context node and portable retrieval dependencies).

## Decision

Hindsight, Obsidian Sync, Hermes, Muse, and Tailscale are not required ChaosEngine dependencies. Core installation, `tool.py retrieve`, `tool.py vault`, `tool.py intake`, and `tool.py kb` remain 100% Python 3.14+ stdlib-only and runnable offline on fresh developer workstations and air-gapped runners.

## Architecture constraints carried into `docs/guides/brain-node.md`

1. **one node:** Centralizes user-scoped memories per host without proliferating per-repo background databases.
2. **one bank:** Explicit repository/project isolation (`project` vs `user` filter) prevents cross-repo leaks.
3. **recall-first (`tool.py retrieve`):** Offline BM25 lexical ranking over `harness-index.json`, Level 2 skill cards, and Business KB notes guarantees fast answers even when external stores are absent.
4. **private listener only (`127.0.0.1` / `AF_UNIX` `0600`):** Zero unauthenticated public or mesh network listeners required.
5. **short facts plus deep docs:** Compiled Markdown pages in `<overlay>/wiki/` / `docs/business-kb/` link directly to verified `file:line` source citations.

Related context: Issue 535 and [Brain node guide](../guides/brain-node.md).
