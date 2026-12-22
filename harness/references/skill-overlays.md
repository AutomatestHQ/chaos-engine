# Cross-Repo Skill Overlays, Nested Brand Discovery & Portable Hub Export

Use `.chaos-engine/runtime/skill_overlay.py` (or repo-only `scripts/skill_overlay_ctl.py`) to resolve external public skill repositories (`AutomatestHQ/shaft`, `AutomatestHQ/chaos-cut`, `AutomatestHQ/chaos-control`, `AutomatestHQ/chaos-terminal`) and optional private brand overlays via `CHAOS_ENGINE_SKILL_OVERLAY_PATH`, `CHAOSCUT_BRAND_OVERLAY`, `AUTOMATEST_BRAIN_DIR`, or `CHAOSCUT_BRAND_OVERLAY_PATH` with `+0 B` L1 growth and zero extra `harness/skills` slots.

- **Nested overlay traversal:** Automatically indexes root `SKILL.md`, `skills/*`, `brand/*/skills/*`, `brand/*/from-chaos-cut/**`, and parent `<brain>/skills/*` directories without symlinks or private brand literals.
- **Active-source sync filter:** `filter_active_source_repos(repos)` rejects `archived`, `disabled`, and `fork` repositories before indexing or exporting skills.
- **Portable cloud-host bundler:** `python3 .chaos-engine/runtime/skill_overlay.py export-portable --skill-dir <dir> --out-dir <out> [--max-zip-entries 88]` (or repo-only `python3 scripts/skill_overlay_ctl.py export-portable ...`) normalizes single-line quoted YAML frontmatter, remaps non-portable extensions (`.ts`/`.tsx`/`.mjs` -> `.js`; `.toml`/`.rs`/`.lock`/`.service`/extensionless -> `.txt`), and fails closed if `files + subdirectories > max_zip_entries`.
