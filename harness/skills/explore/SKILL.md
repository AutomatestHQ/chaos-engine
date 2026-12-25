---
name: explore
description: "Refresh project KB, onboarding maps & DSL via tool.py explore."
license: MIT
---

# Explore

Run `tool.py explore`. Do not copy overlay files into core paths.

The knowledge base and drafted skills live in the user-owned overlay (`.chaos-engine-user/` unless `overlay.path` says otherwise). Install, upgrade, rollback, and uninstall do not edit a file that is already there.

Commands:

- `tool.py explore add <url-or-path>`
- `tool.py explore lint`
- `tool.py explore sync <openapi.json>`
- `tool.py explore export --public`
- `tool.py explore promote <name> --verified-by <name>`
- `tool.py explore crawl <url>`
- `tool.py explore inventory <repo>`
- `tool.py explore eval`
- `tool.py vault status|scan-raw|rebuild-index|lint|file-back|ingest` (Ingest -> Compile -> Query -> File-Back -> Lint loop; `<overlay>/raw/` is immutable, compiled notes live in `<overlay>/wiki/` with `[[wikilinks]]` and YAML frontmatter)
- `tool.py kb build-kb|impact <query>|lint` (synthesize `capabilities/`, `journeys/`, `rules/`, and `requirements/` notes with `code_citations:` + AST surface extraction)
- `tool.py intake <ref-or-url> [--seed-plan]` (hydrate Jira, Azure DevOps, GitHub, or GitLab issues into `<overlay>/raw/intake/`)
- Onboarding new or unfamiliar repositories: [codebase-onboarding.md](references/codebase-onboarding.md)
- Shared multi-repo brain creation (any N repositories): [shared-multi-repo-brain.md](references/shared-multi-repo-brain.md)
- Recovery evidence & unknowns ledger: [recovery-evidence.md](references/recovery-evidence.md) (label recovered claims `observed`, `derived`, or `inferred` with source and coverage)
- Deterministic docs & dependency hydrator (0 network I/O): `scripts/readknit_hydrator.py`
- CodeGraph governor: `scripts/codegraph_cleanroom_governor.py`

`overlay.commit` defaults to false. `overlay.vault_mode` defaults to true. `freshness.maxAgeDays` defaults to 30. There is no live model call.

Guides (repo-only): `docs/guides/explore.md`, `docs/guides/explore-hosts.md`.
