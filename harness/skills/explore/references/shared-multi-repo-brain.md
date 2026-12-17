# Shared & Multi-Repo Brain Creation

Create an isolated ChaosBrain for a single repository or one federated shared brain across any `N` coupled repositories (any stack, OS, or supported host provider).

## 1. Topology Choice

| Topology | When to use | Root layout |
| --- | --- | --- |
| Single-repo brain | One standalone repository with no cross-repo contracts | `<repo>/.chaos-engine-user/` + `.chaos-engine-state/` |
| Federated shared brain | `N >= 2` repositories sharing APIs, dependencies, specs, or workflows | Per-repo `[GPKMW]` pillars + one `<shared-brain-dir>` |

Use generic repo slugs (`<repo-a>`, `<repo-b>`) and keep all tooling stdlib-only and cross-OS portable (`pathlib.Path`, POSIX-normalized `/` manifest keys, `utf-8` file I/O, no GNU-only shell flags).

## 2. Explicit Scope & Privacy Firewall

1. Define an explicit allowlist of member repositories in `<shared-brain-dir>/manifest.json`.
2. Define an explicit exclude list for unrelated sibling directories (client workspaces, archives, build caches, SDKs, temp worktrees).
3. Never scan `<workspace-root>` blindly; iterate only over `manifest.json` members and exclude `tests/fixtures`, `test/fixtures`, and `evals/live-tasks` from technology manifest scans.
4. Before finalizing, run a case-insensitive scan across `<shared-brain-dir>` and verify zero excluded directory names appear in any store or wiki card.

## 3. Zero-Pollution Git Isolation

- Keep `overlay.commit` false unless the repo owner opts in.
- Never edit tracked `.gitignore` in member repositories.
- Exclude overlay, state, and host-adapter scratch paths via `.git/info/exclude`:
  - `.chaos-engine-user/`
  - `.chaos-engine-state/`
  - `.memory/`
  - `.mempalace/`
  - `graphify-out/`
  - `.agents/`
- Verify `git status --short` is clean across every member repository.

## 4. Stage 1 — Per-Repo 5-Pillar Foundation (`[GPKMW]`)

For each member repository `<repo>`:

1. **Graphify (`[G]`):** Build/refresh `graphify-out/graph.json` and compact `.chaos-engine-state/brain-map.md`.
2. **MemPalace (`[P]`):** Refresh episodic drawers (`tool.py retrieve --store mempalace ...`) with repo-qualified wings.
3. **Knowledge Graph (`[K]`):** Maintain temporal subject-predicate-object triples in `knowledge_graph.sqlite3`.
4. **Native Memory (`[M]`):** Initialize `.memory/` v5 invariants (cross-repo contracts, build rules, constraints).
5. **Layered Wiki & DSL (`[W]`):** Run `tool.py kb bootstrap-layers` (or `discover-contexts`, `build-product-kb`, `init-dsl`, `build-dsl`, `sync`), then validate with `tool.py vault lint --project <repo>`.
   - For non-standard stacks or docs-only repos, register additive safe relative paths in `<repo>/.chaos-engine-user/wiki/dsl/spec.json` under `contexts[]`.

## 5. Stage 2 — Unified Shared Brain Root (`<shared-brain-dir>`)

Organize `<shared-brain-dir>` outside any single member repo (or in its own dedicated directory):

- `manifest.json`: member repos, portable relative paths, roles, exclusion list, and cross-repo tunnel definitions.
- `brain.py` (stdlib-only cross-OS entrypoint): `refresh [--stores]`, `status`, `query`, and `brief` subcommands, resolving `tool.py` portably via `CHAOS_ENGINE_HOME`, repo `.chaos-engine/tool.py`, or user-install fallback.
- Unified stores:
  - **MemPalace (`sqlite_exact.sqlite3`):** Aggregated drawers tagged by member repo wing.
  - **Cross-Repo KG (`knowledge_graph.sqlite3`):** Cross-repo dependency triples plus explicit `tunnels` linking subsystems across member repos.
  - **Unified Graphify (`graph.json` + `.chaos-engine-state/brain-map.md`):** Component topology and cross-repo edges.
  - **Unified Native Memory (`.memory/`):** Ecosystem-wide invariants that span multiple repositories.
  - **3-Arm Layered Wiki (`wiki/`):** `product/`, `business/`, `technology/`, and `dsl/` markdown notes using `[[wikilinks]]` and YAML frontmatter, plus a cross-repo dependency & version-drift matrix.
- Target the shared brain from any working directory with `--project <shared-brain-dir>`:
  - `tool.py brain map|kg-query|kg-add|tunnel|explain --project <shared-brain-dir>`
  - `tool.py vault lint --project <shared-brain-dir>`

## 6. Stage 3 — Cross-Repo & Cross-Provider Discovery

1. Drop one lightweight pointer file in each member repo at `<repo>/.chaos-engine-user/instructions/shared-brain.md` containing:
   - `marker: shared-brain=<path-or-relative-dir>`
   - Hook-integrated hosts surface `overlay-instruction:` lines at `SessionStart` within the startup budget.
   - Guard external overlays cleanly (`Path.is_relative_to()` may fail on external paths or Windows drive letters; handle cleanly without crashing).
2. Optionally create one `<org>-brain` routing skill in the user-scope overlay (`<user-config>/chaos-engine/user-overlay/skills/<name>/SKILL.md`) so `skill_brain_index` discovers it uniformly and every installed provider reads the same `brief` / `query` entrypoints.

## 7. Verification Gate

- `<shared-brain-dir>` health check reports `HEALTHY` across all `[GPKMW]` stores.
- `tool.py vault lint --project <shared-brain-dir>` returns `{"findings": [], "ok": true}`.
- Sample cross-repo `query` and pre-code `brief` calls succeed cleanly with portable path resolution.
- Every member repo shows clean `git status`.
- Privacy scan returns zero hits for excluded workspaces.
