# Portable `DESIGN.md` Token Package & Pinned-Component Fast-Path

Optional portable design-system handoff for web, UI, and deck tasks (`+0 B` L1; zero prebuilt third-party binaries or telemetry).

## 9-Section `DESIGN.md` Schema

1. **Identity & Brand Voice** — tone, domain, audience.
2. **Color Tokens** — light/dark semantic palette mirrored in `tokens.css` (WCAG contrast ratios measured).
3. **Typography Scale** — font families (with licence provenance), sizes, line heights, measure.
4. **Spacing & Grid** — base unit, breakpoints, container widths.
5. **Elevation & Borders** — radii, hairlines, shadows.
6. **Motion & Reduced-Motion** — durations, easings, `prefers-reduced-motion` fallback.
7. **Component Primitives** — states (`default`, `hover`, `focus-visible`, `disabled`, `error`).
8. **Iconography & Media Rules** — SVG stroke rules, alt-text & aspect-ratio locks.
9. **Provenance & Verification** — SPDX licences for fonts/assets and `design_qc.py` command.

## Context & Edit Fast-Path Rules

- **Pinned-Component Fast-Path:** When the caller explicitly pins a component or file path, skip broad repository retrieval and read only the pinned target plus `DESIGN.md` / `tokens.css`.
- **Structured Edit Validation:** Validate edit-block schema and balanced tags before writing to disk; never dump raw partial tag fragments into transcripts.
- **BYOK Proxy SSRF Guard:** Any external asset/preview fetcher must reject RFC1918, loopback, link-local, and CGNAT targets unless explicitly loopback-authorized.
