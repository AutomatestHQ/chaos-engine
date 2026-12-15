# Explore

`explore` builds a cited Markdown knowledge base in the user-owned overlay. The command is `tool.py explore`. There is no second CLI and no live model call.

## Overlay

`overlay.path` defaults to `.chaos-engine-user`. The skeleton is `knowledge/`, `skills/`, `instructions/`, `sources/`, and one `README.md`, created only when those paths are missing. Lifecycle commands never modify an existing overlay file. The user-scope skeleton is `~/.config/chaos-engine/user-overlay/` and honours `CHAOS_ENGINE_USER_HOME`.

`overlay.commit` defaults to false. A default install then adds the overlay to `.gitignore` or `.git/info/exclude`. Set `overlay.commit` true to leave that line off.

`freshness.maxAgeDays` defaults to 30. Older facts are reported stale.

## What the commands do

`explore add` writes `sources/manifest.yaml` with `id`, `type`, `url`, `auth`, `scope`, `pinned`, and `visibility`. A private source with no connector transport is `needs-auth` plus the connector name. It does not ask for a secret.

`explore lint` fails when a fact block lacks `source_id` or `locator`, or a knowledge document is missing from `knowledge/INDEX.md`.

`explore sync` rewrites only documents whose bytes changed. A second run with no source change writes zero bytes. Changing one OpenAPI operation rewrites that one endpoint document.

`explore export --public` keeps `internal` documents out. It runs the client-name scrub, the MemPalace privacy check, and the secret scan, and refuses on any hit.

`explore promote` moves a draft out of `skills/_drafts/` and records `verifiedBy` and `verifiedAt`. Drafts are not routed.

## Trust

Trust stays `trusted`, `verified`, or `quarantined`. A deterministic extract from a pinned manifest or OpenAPI operation is re-derived and stamped `verified` with the source hash. Web pages, tickets, design text, and model-written summaries stay `quarantined`. Instruction-like text is stored with `injection-suspect`. Fetched content is never shell-executed.

Overlay retrieve may show a quarantined fact only with a `[quarantined]` label. `tool.py entry` prints a pointer line, not the overlay body.

## Dedupe, budgets, and resume

Near-duplicates use stdlib word shingles of size 5. Jaccard at or above 0.8 is a duplicate. There is no embedding library.

The web reader is read-only and same-origin. It honours `robots.txt`. The page cap is 20. The rate is 1 request per second. It does not submit forms. It records routes, titles, accessible names, form field names, and visible text under `knowledge/app/screens/`.

Budgets are 20 pages, 40 files, and 8000 tokens. A large repo samples inside the file budget: manifests and CI files first, then other files, and it stops at the file cap. Each finished source is checkpointed through the same ledger as `tool.py checkpoint`. Resume does not fetch a completed source again. Compare deterministic bytes without `retrieved_at` or model-written prose.

## Languages

Non-English facts keep the original text and add one summary line. When no translator runs, that line repeats the original and `summary_lang` is the source language.

## Practice skills and industry

Draft practice skills link `packs/java`, `packs/shaft`, `skills/test-engineering/references/web-e2e-automation.md`, `skills/test-engineering/references/mobile-testing.md`, and `skills/test-engineering/references/api-integration-testing.md`. They do not copy those packs. Every rule line has a citation (an upstream URL or a `path:line`). Generated skills use Agent Skills front matter (`name`, `description`).

Industry is inferred as telecom, banking, or insurance with a confidence score. An override flag replaces the guess. Glossary lines need a source. The consult answers use those citations.

## Search

`tool.py retrieve --scope overlay` and the default mix read the overlay. MemPalace rooms are `kb_domain`, `kb_app`, `kb_technical`, and `kb_skills`. Graphify indexes `knowledge/`, `wiki/`, and cited `path::Symbol` code anchors (`tool.py brain explain <symbol>`). Sync refreshes the local overlay index. A miss is `miss`, `stale-index`, or `empty-scope`. Doctor prints `overlay-index: fresh` or `overlay-index: stale`.

## Optional Obsidian Setup (`raw/` + `wiki/`)

The overlay ships an Obsidian-compatible Knowledge Vault (`overlay.vault_mode`, default `true`) requiring zero plugins or external services:

- `raw/` + `raw/assets/`: immutable drop zone for PRDs, PDFs, transcripts, and images (`guard.py` blocks agent edits/deletes on existing `raw/**` files).
- `wiki/` (`index.md`, `log.md`, `domain/`, `entities/`, `concepts/`, `decisions/`): compiled Markdown notes with YAML frontmatter and `[[wikilinks]]`, mapped to MemPalace `kb_domain` and `kb_app`.
- Workflow loop: drop sources (`raw/` or `tool.py vault ingest`), run `tool.py vault scan-raw`, compile notes, file analyses back with `tool.py vault file-back`, regenerate `wiki/index.md` via `tool.py vault rebuild-index`, and validate links/frontmatter/staleness/duplicates/secrets via `tool.py vault lint`.
- Optional viewer: open `.chaos-engine-user/` (or set `overlay.path` to an external vault such as `~/Documents/Vault`) in Obsidian Desktop, VS Code, or GitHub, and set Obsidian's attachment folder to `raw/assets`.

Host discovery is in [explore-hosts.md](explore-hosts.md). Provenance rules are in [memory-provenance.md](../../harness/references/harness-learn.md#memory-provenance-trust-and-quarantine).
