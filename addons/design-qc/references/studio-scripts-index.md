# Design Skills Studio Scripts Index

Canonical index of every executable script in `addons/design-qc/scripts/` so every studio tool is discoverable within `<= 2` hops of [SKILL.md](../../design-skills/SKILL.md).

## Core QC & Web Gates

- `design_qc.py` — Master CLI entrypoint dispatching design, motion, web, audio, and deck QC checks (`--step` / subcommands).
- `caliber_v21_qc.py` — Caliber Design System v2.1 validator (`design_qc.py caliber`): 33-hex legacy blocklist + scoped `#E11D48` dark-app code-only rule, strict 6-token partition, WCAG 2.2 SC 1.4.11 (`#64748B` dark / `#526378` light), Disney 12 UI physics, Zero-CLS `<picture>`/SVG dimensions, and IBM Plex typography.
- `surface_qc.py` — Surface-level QC subcommands (`spacing`, `tokens`, `a11yscan`, `p3fallback`, `oklch`, `sidecar`, `thumb`, `pptxlint`, `arabiccss`, `alprefix`, `ogimage`, `cxnglue`, `pptxparity`, `deckgap`, `slidediff`, `mirrorgate`, `directivescan`, `axebarrier`).
- `web_and_media_qc.py` — Stdlib-only objective web UI (`purge_and_verify_static_mirrors`, `scan_built_html_directives`, `SETTLED_THEME_AXE_BARRIER_JS`, `validate_settled_theme_axe_test`) and 10-point short-form video storyboard gate (`audit_short_storyboard_spec`).
- `craft_qc.py` — Craft quality checks and pack verification runner.
- `linkcheck.py` — Verify local and external links across rendered HTML/Markdown deliverables.
- `hosted_cms_gates.py` — Static gates for hosted CMS HTML/CSS templates and embed constraints.
- `hosted_cms_live.py` — Live Playwright/browser audit helper for hosted CMS previews.
- `hostile_cms_css.py` — CSS specificity and reset resilience scanner for hostile CMS wrappers.
- `liveseo_gates.py` — Structured metadata, canonical, OpenGraph, and SEO tag verification.

## Short-Form Video, Audio & Portrait Pipeline

- `short_pipeline.py` — Brand-kit `1080x1920` short pre-validator, WCAG V07 caption scrim auto-tuner, and `--audit-storyboard` 10-point QC runner.
- `dub_and_caption.py` — Word-timed dubbing alignment and bilingual SRT/WebVTT caption helper.
- `presenter_matte.py` — Presenter foreground matte extraction and alpha cleanup for composite frames.
- `portrait_rig.py` — Talking-head portrait framing, head-clearance, and motion-rig helper.
- `synth_bgm_sfx.py` — Procedural background music bed and UI SFX synthesizer for short-form edits.
- `motion_graphics_gate.py` — Motion graphics timing, hold, flash, and easing verification gate.
- `human_cue.py` — Human-review cue marker extraction and inspection helper.
- `uncaptioned_speech.py` — Detect speech segments lacking active caption coverage (pairs with [`speech-clip-content-qa.md`](../../course-studio/references/speech-clip-content-qa.md)).
- `content_studio_contracts.py` — Caption-first no-ASR guard, CSS custom-property ID sanitizer, SHA-256 motion-package validator, Arabic-safe social copy epistemic linter, and format-separated outlier scorer.
- `sfx_manifest_qc.py` — Perceptual sync-point & voiceover-pocket SFX manifest validator (`ce-sfx-manifest/v1`, see [`audio-mix-loudness.md`](../../design-cards/references/audio-mix-loudness.md#sfx-sync-metadata-contract-ce-sfx-manifestv1)).
- `collage_bakeoff_qc.py` — 14-arc narrative storyboard QC (Beat-1 hook, camera anti-monotony, C-roll `anchor_freeze`, A-roll continuity) and 4-axis style bake-off / 5-cliché anti-slop scorer.

## Branding, Proofing, Decks & Watchers

- `brief_contract.py` — Validate structured creative brief contracts before production begins.
- `design_round.py` — Manage iterative design review rounds and screenshot capture sets.
- `blind_ab_pair.py` — Generate randomized blind A/B pairs for impartial visual/audio preference checks.
- `c2pa_provenance.py` — Attach and verify C2PA content provenance metadata on generated media assets (workflow & `PROVENANCE.md` template: [`ai-asset-provenance.md`](../../artcraft-suite/references/ai-asset-provenance.md)).
- `deck_audit.py` — Audit presentation slide decks (`.pptx`/source) for spacing, contrast, and typography parity.
- `glyph_coverage.py` — Check font files for required Latin/Arabic/UI glyph coverage before rendering.
- `title_scope_gate.py` — Verify title-card scope, word count, and visual hierarchy budgets.
- `sync_brand_pack.py` — Synchronize brand kit tokens, fonts, and color palettes into project deliverables.
- `watch_pack.py` — Watch brand/asset packs and rebuild derived deliverables on change.
- `creative_divergence_qc.py` - Pure-stdlib contrastive brief, anti-repeat seed ledger, O(1) SVG legibility/occlusion, opt-in handmade jitter (caliber-v1 protected), and prose self-obedience lint.
- `motion_studio_stack_governor.py` — Pure-stdlib license/team-size firewall, Three.js r188 / R3F disposal check, Caliber v2.0 SVG lint, Lottie CWE-95 expression blocker, and draft-only creator action gate.
