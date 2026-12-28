# Hosted-Assistant Bot Runtime Contract (`#1302`)

Normative rules for every skill exported to hookless hosted assistant bots (flat shared store, no repo checkout, no `tool.py`, no ChaosEngine hooks). `MUST` blocks export; `SHOULD` warns.

| ID | Level | Rule |
| --- | --- | --- |
| `BOT-01` | MUST | Kebab-case `name` (`<= 64` chars), unique across all skill repos, never collides with runtime reserved/managed/plugin names (use an explicit export alias instead of silently dropping). `AutomatestHQ/chaos-engine` owns the canonical `harness/runtime/reserved-names.json` registry. |
| `BOT-02` | MUST | Single-line `description` (`<= 160` chars), never ends mid-sentence or with `, and.`, starts with `"Use when "` and reads grammatically as `"Use when <clause>"` with the distinguishing trigger in the first 40 chars. Never mechanically prepend `"Use when "`. |
| `BOT-03` | MUST | `<= 100` files total including `SKILL.md` (`SHOULD <= 80`). `SKILL.md` `SHOULD <= 3,584 B`; each helper file `SHOULD <= 100 KB` (or split; never silently drop). |
| `BOT-04` | MUST | Helper files live strictly under `scripts/`, `references/`, or `assets/`. Export (`tool.py skill export-bot`) maps `templates/`, `schemas/`, `rules/`, `brand/` -> `assets/<dir>/` (non-destructive copy; source files remain untouched) and root helpers -> `references/`. Never ship identical content at two paths. |
| `BOT-05` | MUST | Self-contained: zero unresolved `../` links outside the skill folder, zero unguarded `chaos://` URIs, zero `tool.py` calls without a hookless fallback. Sibling references name the skill slug, not a repo path. |
| `BOT-06` | MUST | Hookless safety: skills that delete, send, publish, or handle secrets MUST state guardrails inline (owner confirmation before delete/send/publish, zero secrets/PII in public skills). |
| `BOT-07` | MUST | Generic & privacy-clean: public skills omit client names, prices, machine names, personal emails, Drive IDs, and home paths (linter ignores hex git commit SHAs). |
| `BOT-08` | MUST | No new redirect-only pointer skills. Existing pointers retire in 4 stages: (1) Absorb trigger into target description, (2) Deprecate (`deprecated: true` + one-line redirect), (3) Verify zero refs after one nightly sync, (4) Remove via dedicated delete-guard PR. |
| `BOT-09` | SHOULD | Scripts resolve data relative to `__file__`, CLI args, or env vars — never hardcoded `parents[3]` repo walks. |
| `BOT-10` | SHOULD | Every exported skill writes `references/PROVENANCE.json` (`source_repo`, `commit_sha`, `files[{src,dst,sha256}]`, `dropped[]`). |
| `BOT-11` | SHOULD | Multi-agent edit merge: re-read current kept copy right before save, three-way merge against provenance hashes, never write a remapped path when the canonical path exists. |
| `BOT-12` | SHOULD | Include a concise `"Do NOT use for ..."` boundary only for overlapping skill clusters (standalone skills do not require one). |

Central nightly sync runs `python3 scripts/ci/check_bot_compat.py` (repo-only; using `harness/runtime/reserved-names.json`; wired in `.github/workflows/release-daily.yml` and `.github/workflows/ci.yml`).
