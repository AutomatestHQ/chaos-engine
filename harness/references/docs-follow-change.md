---
description: Use when a change alters a command, flag, default, or other reader-facing contract, including work already done in the session.
---

# Docs follow the change

A reader-facing contract is a command, flag, default, inference rule, or
behavior a person or agent is told to rely on. When that contract changes,
every surface that states it is updated before the delivery is done. The rule
covers changes already made in the session, not only the edit in front of you.

A refactor that leaves the stated contract unchanged does not get a
documentation edit.

## Surfaces

1. Same repository: the markdown that already shows the contract. For the
   ChaosEngine installer, that is the section directly under the one-liner in
   [INSTALL.md](../../docs/install.md#clients-this-command-can-complete). The short
   README quick start links there instead of repeating it. Those pages
   ship in the same pull request as the code.
2. Companion documentation repository: the external-services inventory row in
   the origin [README.md](../../README.md). Discover that checkout. Do not assume
   a sibling path, and do not edit a stale local branch. Branch from that
   repository's default branch. The installer page is
   `docs/agentic/chaos-engine.mdx`, with the same section under the one-liner.
   That repository gets its own pull request in the same delivery. The portable
   tree does not spell the product name; the origin README does.
3. A second page that repeats the command gets a pointer to the canonical
   section, or the same facts. It does not keep an older contract.
4. Settings, keywords, and status codes: add the registry row in
   `runtime/env_registry.json`, `runtime/install_options.py`,
   `references/keywords.json`, or `runtime/status_codes.json`, then regenerate
   [settings](../../docs/reference/settings.md), [keywords](../../docs/reference/keywords.md),
   and [the agent reference](../../docs/agents/reference.md) with
   `python3 scripts/docs/gen_reference.py` (repo-only). `scripts/ci/docs_drift.py` fails
   the change when a scanned read has no row.
5. Topic-split co-landing (#599, #604): when `references/foo.md` becomes a thin
   router plus topic files, the same change ships `reference_corpus` (see
   `execution_workflows_corpus`), points every section-body pin at that helper
   or the topic file, and leaves `python3 scripts/ci/check_thin_router.py` (repo-only) green.
   Router existence and link-index checks may still name the router. Byte size
   and `scripts/ci/docs_drift.py` do not prove those content pins. Run the
   thin-router check before the first push of a reference split.
6. Contract-test grep before push (#486): before the first push that edits any
   always-loaded instruction surface or deletes/renames a tracked reference or
   companion file, search `tests/` for every test referencing the edited path or
   removed basename and run those tests locally. Offline docs-drift checks do not
   cover cross-cutting contract assertions. Also check downstream adopter
   pin contracts (`tests/scripts/test_overlay_pre_push.py` and
   `harness_pin.txt`) before relocating or resizing `references/*.md` files.
7. Component opt-outs (#487): when adding any `--without-*` component opt-out,
   trace every downstream receipt consumer (host renderers, doctor, repair) and
   every shared setup helper before pushing; skip the disabled component inside
   per-component planning instead of bypassing a multi-component setup helper.

## Proof

The installer pages name every client id, every inference variable, and the
explicit `--hosts` / `-Hosts` / `CHAOS_ENGINE_HOST` forms under the one-liner.
`tests/scripts/test_chaos_engine_host_completion_7813.py` (in this repository,
moved out of `ShaftHQ/SHAFT_ENGINE` in `#8057`) fails when that section is
missing or sits above the command, and
`SHAFT_ENGINE/tests/scripts/test_overlay_pre_push.py` validates downstream
`harness_pin.txt` and reference budget pins before upgrades. This repository's
CI does not run the downstream `SHAFT_ENGINE` test.
