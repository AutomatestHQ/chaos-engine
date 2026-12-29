---
name: ui-delivery
description: Use when a change touches user-visible UI, layout, styling, or themes: red-then-green e2e, measured geometry, viewport x theme matrix.
---

# UI delivery

User-visible UI changes (layout, styling, themes, responsive). Pair with [deep research](deep-research.md); `design-skills` [add-on](addons.md) adds cards.

## Plan

- Name surface, every theme, and matrix below.
- Cite sources (NN/g, WCAG 2.2, Baymard, web.dev, MDN); map each to a concrete change or to existing compliance in PR checklist.
- Check workflows (`rg -n "pull_request|playwright|e2e" .github/workflows`): push-only suite or `--grep` subset is a CI coverage gap. IDE changes need headless display + evidence.

## Red, then green

Run UI/e2e tests against a build of the base branch first; each must fail for the stated reason. Put failing assertions in PR. A test never seen red is not evidence.

## Measure, do not eyeball

Assert geometry in e2e: `scrollWidth <= innerWidth`, gap/grid sizes and empty-cell counts from `getBoundingClientRect()`, computed font sizes. Screenshots never replace an assertion.

## Wide tables

- Scroll the table, not the page: wrap `<table>` in `<div role="region" tabindex="0" aria-labelledby="{id}">` with `overflow-x: auto` and 3:1 `:focus-visible` outline (1.4.10 keeps `scrollWidth <= innerWidth` at 320; 2.1.1 tab stop).
- Keep table semantics: `<caption>`/heading, `<th scope>`, no `display` override, no `role="grid"`, no card stacking.
- Restructure instead for paragraphs or lists, rows differ, layout, or too many columns.
- Verify: axe `scrollable-region-focusable`, Tab reaches the named region, ArrowRight scrolls it, every theme (Roselli, Pickering, GOV.UK, USWDS, MDN).

## Visual matrix

Playwright shots before and after, every theme, at 390x844, 768x1024, 1440x900, 2560x1440, 3840x2160; sweep from 320 to 3840 for horizontal scroll. Check empty regions, crowding, overlap, nav readability (2560 and 3840 are required).

## Test-contract changes

When a guard blocks a valid change, narrow it to the real invariant. Never delete it; prove it still fails on the original bad case and list under `Test contract changes`.

## Review

Terminal adversarial review is mandatory when a UI PR changes a test contract or PR CI skips the surface. Time pressure is not a skip reason. Run both delivery-cycle reviews with diff, red-then-green log, and matrix shots.

## PR body and report

- `CI coverage`: if skipped, write "PR CI green does not cover `<surface>`" and attach the local run.
- `Post-merge deploy`: name workflow and `gh workflow run <file> --ref <default>`.
- Consumer repos use separate worktree ([task isolation](workflows/04-worker-keep-alive-keep-alive.md#task-isolation)).
- Run `design_qc.py` `mirrorgate`, `directivescan`, `axebarrier` (`document.fonts.ready`, double-rAF, `data-theme`, contrast settlement before `AxeBuilder.analyze()`).

## Caliber v2.1 & 10-Host UI Governance (`#1431`)

10 hosts (8 hook hosts + Grok Bot, OpenBot) via opt-in `ui_brand_gate: true` in `tool.py pre-done --gate` / `quality_gate.ui_brand_pre_done_findings` (`audit_brand_surfaces.py` / `check_caliber_brand.py`):
- **6-token partition:** `#FFFFFF` Calm Canvas; `#00335C` Deep Navy (light-only); `#005596` Krypton Sapphire (SHAFT-only, 0% Chaos*); `#C4162A` Cyber Garnet (Chaos*-only; dark `#0F172A` borders need SC 1.4.11 >=3:1 contrast); `#526378` Anodized Titanium (Chaos*-only); `#0F172A` Stealth Obsidian (`chaosHubVariant1` `#0F172A` locked).
- **Names & VR icon:** Space-Separated Title Case across all 6 Chaos apps (`Chaos Control`, `Chaos Terminal`, `Chaos VR`, `Chaos Hub`, `Chaos Engine`, `Chaos Cut`; ban `ChaosControl`). `Chaos VR` Green Lantern + Voxel Emerald: `max_allowed_radius_dp <= 31.0`, `47.25 x 42.75dp`, `21.46%` ink.
- **Gates:** `[11]..[20]` motion; `[T01]..[T20]` polish; `[R01]..[R05]` 375px guards; `[P01]..[P04]` cold-start.
