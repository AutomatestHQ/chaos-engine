# Brain node

One local brain node serves many repository clients from a single user machine fact bank, while keeping repository call graphs isolated per checkout.

## Scoping rules & storage boundaries

- **Shared user facts vs per-project facts:** Every hit carries explicit `scope` and `project` metadata. A `user` fact (e.g., toolchain preference or global OS quirk) resolves across repositories; a `project` fact stays scoped strictly to its owning project directory.
- **Graphify stays per-repository:** Structural call-graph edges written for repository A are never returned from repository B (`Graphify` indices live inside project-bound store paths).
- **Graceful standalone fallback:** When `~/.config/chaos-engine/brain.json` is absent, `brain status` reports `off` without opening a socket, and each project uses its local stores (`Memory`, `MemPalace`, `Graphify`, Domain Vault, and offline BM25 `harness-index.json`).

## Why zero external daemons are required

Issue 536 and [brain-vendors.md](../decisions/brain-vendors.md) confirm that Hindsight, Obsidian Sync, Hermes, Muse, and Tailscale are strictly optional rather than runtime prerequisites. Portable ChaosEngine workflows run offline using Python 3.14+ stdlib (`tool.py retrieve`, `tool.py kb`, `hook_daemon.py`).

## Next steps

- [Memory and retrieval](../explanation/memory-and-retrieval.md)
- [Brain vendor decision](../decisions/brain-vendors.md)
