# Shared & Multi-Repo Brain Creation

Create an isolated ChaosBrain for one repository or a federated shared brain across any `N` coupled repositories (any stack, OS, or supported host).

## 1. Topology & Git Isolation

- **Single repo:** `<repo>/.chaos-engine-user/` + `.chaos-engine-state/` (`overlay.commit` false).
- **Federated (`N >= 2`):** Per-repo `[GPKMW]` pillars plus `<shared-brain-dir>` outside member repos.
- Never edit tracked `.gitignore` in member repos; add `.chaos-engine-user/`, `.chaos-engine-state/`, `.memory/`, `.mempalace/`, `graphify-out/`, `.agents/` to `.git/info/exclude`. Verify clean `git status`.

## 2. Scope & Privacy Firewall

- List member repos explicitly in `<shared-brain-dir>/manifest.json` (`<repo-a>`, `<repo-b>`).
- Maintain an explicit exclude list for unrelated sibling workspaces, caches, archives, and temp worktrees; skip `tests/fixtures`, `test/fixtures`, `evals/live-tasks` in technology scans.
- Scan `<shared-brain-dir>` to verify zero excluded directories appear in any store.

## 3. Per-Repo Foundation (`[GPKMW]`)

For each member `<repo>`:
1. **Graphify / KG / MemPalace / Memory:** Refresh `graph.json`, `brain-map.md`, `knowledge_graph.sqlite3`, MemPalace drawers, and `.memory/` v5 invariants.
2. **Layered Wiki & DSL:** Run `tool.py kb bootstrap-layers` (`discover-contexts`, `build-product-kb`, `init-dsl`, `build-dsl`, `sync`), then `tool.py vault lint --project <repo>`. Add non-standard modules or docs under `contexts[]` in `wiki/dsl/spec.json`.

## 4. Shared Brain Root & Discovery

- In `<shared-brain-dir>`: store `manifest.json`, stdlib cross-OS `brain.py` (`refresh [--stores]`, `status`, `query`, `brief` resolving `tool.py` via `CHAOS_ENGINE_HOME`, repo `.chaos-engine/tool.py`, or user-install fallback), aggregated MemPalace, Cross-Repo KG + `tunnels`, Graphify, `.memory/`, and 3-arm wiki (`product/`, `business/`, `technology/`, `dsl/`) + drift matrix.
- Target from any cwd with `--project <shared-brain-dir>` on `tool.py brain` and `tool.py vault lint`.
- Drop `<repo>/.chaos-engine-user/instructions/shared-brain.md` (`marker: shared-brain=<path>`) and optional `<org>-brain` skill in user-scope overlay; guard external overlays across OS drives.
- Gate: `status` `HEALTHY`, `vault lint` `ok: true`, `query`/`brief` pass, clean `git status`, zero privacy hits.
