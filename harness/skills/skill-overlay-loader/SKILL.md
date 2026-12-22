---
name: skill-overlay-loader
description: "Discover and load external skill packs and brand overlays."
---

# Skill Overlay Loader

Links `ChaosEngine` to sibling public skill packs (`AutomatestHQ/shaft` `shaft-skills/`, `AutomatestHQ/chaos-cut` `skills/`, `AutomatestHQ/chaos-control` `skills/`, `AutomatestHQ/chaos-terminal` `skills/`) and optional private brand or brain overlays (`SKILL_OVERLAY_PATH`, `CHAOSCUT_BRAND_OVERLAY`, `AUTOMATEST_BRAIN_DIR`, `CHAOSCUT_BRAND_OVERLAY_PATH`).

## Resolution & Audit Helpers (`runtime/skill_overlay.py`)

1. **Resolve order:** Local `ChaosEngine` skills -> `SKILL_OVERLAY_PATH` -> `CHAOSCUT_BRAND_OVERLAY` -> `AUTOMATEST_BRAIN_DIR` -> `CHAOSCUT_BRAND_OVERLAY_PATH` -> adjacent sibling checkouts -> `None` when absent.
2. **Backup check before delete:** `--verify-backup <paths...> --backup-root <dir>` confirms regular-file SHA-256 parity in the destination overlay before requesting a `delete-check` code.
3. **Repo-import manifests (`schema_version: 1`):** `--validate-import-manifest <file.json> [--dest-root <dir>]` validates `source_repo`, `source_commit`, `dest_repo`, and per-entry `source_path`, `dest_path`, 64-hex `sha256`, SPDX `license`, and `disposition` (`public-portable`, `private-overlay`, or `brand-neutral-template`).
