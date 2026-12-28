# Cross-Agent Skill Sync & Privacy Firewall

Synchronize skills and L2 cards cleanly between ChaosEngine and external agent skill directories using `tool.py skill-sync`.

## Commands

```bash
# Inspect and dry-run import with subtract-before-add deduplication
chaos-engine tool skill-sync --import-from /path/to/ext-skills --verify-privacy --dry-run

# Export verified ChaosEngine cards/skills to a companion skill pack behind the privacy gate
chaos-engine tool skill-sync --export-to /path/to/pack --verify-privacy
```

## Subtract-Before-Add & Exit-2 Privacy Firewall

`skill-sync` exits `2` and refuses transfer on any hit:
- Machine/workspace paths (`<workspace>/`, `<home>/`, `<Users>/`, `C:\<Users>\`).
- PII, email addresses, secret tokens (`sk-`, `ghp_`, `AKIA`, PEM keys), or `runtime.client_name_scrub` denylist hits.
- Non-slug `SKILL.md` names (must be lowercase `a-z0-9-`, `<= 64` chars, matching parent folder).
- Non-commercial licenses (`non-commercial`, `noncommercial`, `-nc`, `proprietary`, `all rights reserved`).

## Single-Source Scope & Archive Hygiene

- **One repo per scope:** keep generic harness/orchestration/`design-skills` here and domain media/hardware pipelines in their owning repo (no mirror-brain repos).
- **Archives as evidence:** separate private handoffs from public specs, use neutral placeholders (`the owner`, `<brand>`), and mark archived counts/routes historical on import.

## Dual-Surface Skill Persistence & Untainted Pre-Connector Staging

- **Dual-Surface Persistence (Hosted Skill Store + Upstream Git PR):** After owner approval, when a session targets a hosted assistant's external multi-file skill store, persist verified workflow fixes to both the hosted store (preserving 100% of bundled multi-file trees rather than single-file overwrites) and upstream repository branches via Pull Request—never auto-patching or editing bundled/plugin/user-home ChaosEngine skill directories in place.
- **Pre-Connector Untainted Subagent Asset Staging:** On sandboxes where reading confidential cloud storage isolates outbound network egress, fetch public SHA-256-pinned static CLI binaries and public-archive reference assets inside a clean subagent before reading private connector files, and enforce O(1)-disk chunked streaming on resource-constrained workers. See [agentic-media-cognitive-loop.md](agentic-media-cognitive-loop.md) for the full 3-machine cognitive loop, Stage-0 ground-truth audit, and clean-source re-master law.

## Nightly two-way sync
- Keep nothing reusable agent-local: audit local skills vs upstream `main`, route by scope, patch gaps only via `ChaosEngine/` PR (never secrets/PII, run `gitleaks`), then stage newer upstream skills back with `MANIFEST.json`.
- Central nightly sync runs `python3 scripts/ci/check_bot_compat.py` (repo-only) against `AutomatestHQ/chaos-engine`'s canonical `harness/runtime/reserved-names.json`.

## Multi-Agent Provenance Merge Protocol (`BOT-10` / `BOT-11`)
- Re-read the current kept skill folder right before saving; never overwrite a newer file blindly.
- Compare kept file SHA-256 hashes against `references/PROVENANCE.json` (`source_repo`, `commit_sha`, `files[]`) and run a three-way merge (upstream base, kept copy, new upstream).
- Write only to the canonical path (`scripts/`, `references/`, `assets/`); never emit a legacy remapped copy (`templates/`, `schemas/`, root `qa.yaml`) alongside it.
- Run `python3 scripts/ci/check_bot_compat.py --drift-check --roots <store> --strict` (repo-only) to catch dual-path drift or leftover `*.tmp` files before finalizing.
