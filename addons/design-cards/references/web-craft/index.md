# Web-craft cards (lint, motion, type, colour, a11y, proof)

These are on-demand rules with checks, adapted or referenced from
reviewed resources. Load the matching D-card or craft card first, then
one web-craft card. The licence verdicts are in
[design resources](../../../design-qc/references/research/design-resources-2026-10.md).

| Card | Use when |
| --- | --- |
| [W01 anti-generic lint](anti-generic-lint.md) | any visual surface risks looking template-made; naming a review pass |
| [W02 motion tokens](motion-tokens.md) | defining UI transitions, open/close motion, or reduced-motion fallbacks |
| [W03 web motion with GSAP](web-patterns.md#w03-web-motion-with-gsap) | scroll-linked or timeline motion on a web page |
| [W04 micro-polish](micro-polish.md) | a web UI, slide or still is done but "feels off"; image hover-reveal |
| [W05 diagram design](web-patterns.md#w05-diagram-design) | a diagram for a still, slide, page or video frame |
| [W06 measured web type](web-tokens-type-a11y.md#w06-measured-web-type) | setting or reviewing line-height, weights, tracking, wrapping, numerals and type floors |
| [W07 spacing, grid and score](web-tokens-type-a11y.md#w07-spacing-grid-and-score) | spacing scale, grid, breakpoints, a scored UI review |
| [W08 colour tokens, OKLCH, dark mode](web-tokens-type-a11y.md#w08-colour-tokens-oklch-and-dark-mode) | palettes, token tiers, OKLCH ramps, P3, dark themes |
| [W09 WCAG 2.2, measured](web-tokens-type-a11y.md#w09-wcag-22-measured) | focus, targets, zoom, moving content, SC-cited severity |
| [W10 UI motion review](web-tokens-type-a11y.md#w10-ui-motion-review) | reviewing UI animation durations, easing, origins, pointer feel |
| [W11 three.js post (inspiration)](web-patterns.md#w11-threejs-post-processing-inspiration) | three.js composer, bloom, resize bugs |
| [W12 social proof](web-patterns.md#w12-social-proof) | testimonials, logos, metrics, case studies on any surface |
| [W13 navigation and pricing layout](web-patterns.md#w13-navigation-and-pricing-layout) | nav bar type, plans page layout |
| [W14 OG image](web-patterns.md#w14-og-image) | link-preview image per page |
| [W15 CSS cascade safety](web-tokens-type-a11y.md#w15-css-cascade-safety) | editing grouped rules, borders, masks or theme overrides |
| [W16 SEO + AI-answer-engine basics](seo-basics.md) | public site crawl, on-page SEO, AI crawlers / llms.txt |

## Portable `DESIGN.md` Token Package & Pinned-Component Fast-Path

Optional portable design-system handoff for web, UI, and deck tasks (`+0 B` L1; zero prebuilt third-party binaries or telemetry):

1. **Identity & Brand Voice** — tone, domain, audience.
2. **Color Tokens** — light/dark semantic palette mirrored in `tokens.css` (WCAG contrast ratios measured).
3. **Typography Scale** — font families (with licence provenance), sizes, line heights, measure.
4. **Spacing & Grid** — base unit, breakpoints, container widths.
5. **Elevation & Borders** — radii, hairlines, shadows.
6. **Motion & Reduced-Motion** — durations, easings, `prefers-reduced-motion` fallback.
7. **Component Primitives** — states (`default`, `hover`, `focus-visible`, `disabled`, `error`).
8. **Iconography & Media Rules** — SVG stroke rules, alt-text & aspect-ratio locks.
9. **Provenance & Verification** — SPDX licences for fonts/assets and `design_qc.py` command.

- **Pinned-Component Fast-Path:** When the caller explicitly pins a component or file path, skip broad repository retrieval and read only the pinned target plus `DESIGN.md` / `tokens.css`.
- **Structured Edit Validation:** Validate edit-block schema and balanced tags before writing to disk; never dump raw partial tag fragments into transcripts.
- **BYOK Proxy SSRF Guard:** Reject RFC1918, loopback, link-local, and CGNAT targets unless explicitly loopback-authorized.
