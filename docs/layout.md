# Repository layout

One map of this checkout. The installer copies the tree into `.chaos-engine/` and leaves out `docs/`, `tests/`, and the other origin-only paths.

Root stays a small front door: seven non-dot directories (`addons/`, `docs/`, `evals/`, `harness/`, `installer/`, `scripts/`, `tests/`). Root `bootstrap.py`, `install.py`, and `tool.py` are thin SHIM_POLICY forwarders. Public one-liners `install.sh` and `install.ps1` stay at the repository root.

| Path | What it is |
| --- | --- |
| `harness/` | Source overlay: `identity.md`, `companions/`, `schemas/`, `profiles/`, `manifests/`, `skills/`, `references/`, `hooks/`, `rules/`, `runtime/`, `packs/`, `plugin-adapters/`, `agent-plugins/`, `vendor/`, and `tool.py`. |
| `harness/skills/` | Agent skills. Start at `harness/skills/chaos-engine/SKILL.md`. |
| `harness/references/` | On-demand contract pages linked from skills. |
| `harness/runtime/` | Python modules the entry points load by path. Not an import package. |
| `harness/hooks/` | Lifecycle hook runtime. |
| `harness/rules/` | Rule modules. |
| `harness/packs/` | Optional packs. |
| `harness/plugin-adapters/` | Adapters that project a plugin into a host. |
| `harness/agent-plugins/` | Plugin package sources. |
| `harness/vendor/` | Vendored upstream skill bodies. |
| `installer/` | Installer sources: `bootstrap.py`, `install.py`, `cli.py`, `bootstrap_parts/`, `install_parts/`, and `bin/`. |
| `addons/` | Add-on trees such as design-skills. |
| `docs/` | Maintainer notes, evidence, this map, and the generated inventory. Not installed. |
| `docs/guides/` | Human guides: overview, roles, architecture, per-tool pages. Not installed into adopter projects. |
| `docs/brand/` | Origin identity masters; not installed. |
| `evals/` | Evaluation fixtures, including `evals/experiments/`. |
| `scripts/` | Repository CI helpers. |
| `tests/` | Pytest suite. Not installed. |
| `graphify-out/` | Derived Graphify index. Gitignored. Not installed. |
| `install.sh`, `install.ps1` | Public one-liners stay at the repository root. Checkout CLI is `harness/tool.py` (root `tool.py` forwards); installed consumers use `.chaos-engine/tool.py`. |
