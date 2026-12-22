---
name: ui-delivery
description: Use when a change touches user-visible UI, layout, styling, or themes: red-then-green e2e, measured geometry, viewport x theme matrix.
---

# UI delivery

Load for user-visible UI changes (layout, styling, pages, themes, responsive). Pair with [deep research](deep-research.md) for best-practice asks. Optional `design-skills` [add-on](addons.md) adds cards.

## Plan

- Name the surface, every theme (e.g. dark/light), and the matrix below before editing.
- Cite sources (NN/g, WCAG 2.2, Baymard, web.dev, MDN) and map each practice to a concrete change or to existing compliance in a PR-body checklist.
- Check PR workflows (`rg -n "pull_request|playwright|e2e" .github/workflows`): a push-only suite or `--grep` subset is a CI coverage gap. IDE changes need a real headless display and evidence folder.

## Red, then green

Run new/edited UI/e2e tests against a build of the base branch first; each must fail for the stated reason (missing element, fixed nav font, measured gap). Put failing assertions in the PR. A test never seen red is not evidence.

## Measure, do not eyeball

Assert geometry in e2e tests: `scrollWidth <= innerWidth`, gap/grid-cell sizes and empty-cell counts from `getBoundingClientRect()`, and computed font sizes per viewport. Screenshots never replace an assertion.

## Wide tables

- Scroll the table, not the page: wrap `<table>` in `<div role="region" tabindex="0" aria-labelledby="{caption-or-heading-id}">` with `overflow-x: auto` and 3:1 `:focus-visible` outline (WCAG 2.2 1.4.10 exempts tables so `scrollWidth <= innerWidth` holds at 320; 2.1.1 needs the tab stop).
- Keep table semantics: `<caption>` or labelled heading, `<th scope>`, no `display` override, no `role="grid"`, no card stacking.
- Restructure instead when cells hold paragraphs or lists, rows differ, it is layout, or there are too many columns.
- Verify: axe `scrollable-region-focusable` passes, Tab reaches the named region, ArrowRight scrolls it, every theme (Roselli, Pickering, GOV.UK, USWDS, MDN).

## Visual matrix

Capture Playwright shots before and after, every theme, at 390x844, 768x1024, 1440x900, 2560x1440, 3840x2160; sweep from 320 to 3840 for horizontal scroll. Inspect for empty regions, crowding, overlap, nav readability (2560 and 3840 are required).

## Test-contract changes

When a guard blocks a valid change, narrow it to the real invariant. Never delete it; prove it still fails on the original bad case and list under `Test contract changes` in PR body.

## Review

Terminal adversarial review is mandatory when a UI PR changes a test contract or PR CI skips the surface. Time pressure is not a skip reason. Run both delivery-cycle reviews with diff, red-then-green log, and matrix shots.

## PR body and report

- `CI coverage`: if PR CI skips the surface, write "PR CI green does not cover `<surface>`" and attach the local run.
- `Post-merge deploy`: for manual deploy (`workflow_dispatch`), name the workflow and `gh workflow run <file> --ref <default>`.
- `Org/repo rename`: trigger a full `gh workflow run` rather than `gh run rerun --failed` when coverage or deploy jobs already passed under the previous slug.
- Consumer repos use a separate worktree ([task isolation](workflows/04-worker-keep-alive-keep-alive.md#task-isolation)).
- Run `design_qc.py` `mirrorgate`, `directivescan`, and `axebarrier` (`document.fonts.ready`, double-rAF, `data-theme`, contrast settlement before `AxeBuilder.analyze()`).
