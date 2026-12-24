# Lifecycle and Continual Learning

## Memory Lifecycle

| Op | Mechanism | Contract |
| --- | --- | --- |
| `CREATE` | `brain kg-add`, `vault` | Anchor to `path::Symbol` or source; scrub secrets |
| `READ` | `retrieve`, `brain explain\|kg-query`, `memory query` | Bounded excerpts; verify cited lines |
| `UPDATE` | Active summary first; history below | Keep provenance and timestamps |
| `INVALIDATE` | `valid_to='superseded'` / `supersedes:` first | Prevent contradictory recall |
| `DEDUP` | Hash/triple dedup + `stores prune --dedup` | Zero duplicate drawers or triples |
| `DELETE` | `prune_mempalace_drawers`, diff-scoped Graphify | Drop ghosts of removed files |

## Commit-Anchored Staleness

- Markers pin commit SHAs (`stores status` / `stores refresh --if-stale`); diff-scoped Graphify updates bounded diffs; `vault lint` flags stale anchors and broken links.

## Continual Learning Loop

Every delivery is a training episode: `Session` (capture root causes & verified fixes) -> `Living Wiki` (4-pillar vault & KG sync) -> `Upstream Skill` (promote recurring patterns via `skill-forge` / `self-improve`).

## Install-Scope Parity

- **User-scope:** resolve binaries via `user_paths.data_dir()/.chaos-engine-dependencies.json`; exclude runtime dirs (`node`, `java`, `cache`, `payload`, `projects`, `store-registry`) in MemPalace; non-git `$HOME` vaults index `wiki/` only (no `$HOME` walk or `~/graphify-out/graph.json`).
- **Project-scope:** shared `.git/chaos-engine/` stores; strip trailing `--project DIR` before dispatch.
- **Federated:** route cross-repo contracts via `shared-brain=...`.
