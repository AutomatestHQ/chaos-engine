---
name: brand-system
description: Use when work needs brand tokens, logo usage, or voice rules shared across web, image, and video output.
---

# D02 Brand system

## Use when

Any visual output must look like the same product: colors, type, spacing,
radius, motion, logo, and tone. Run before D03, D07, D09, D10, and D14.

## Inputs

The project's brand files when they exist (a `brand/` folder, a theme JSON,
CSS custom properties, a logo set). The ChaosEngine source keeps its own
palette in `addons/design-qc/brand/` (the pack that ships with the
add-on; `docs/brand/` is the repo source and is mirrored into that pack).
Project packs may point at their own files.

## Token schema (`theme.json`)

```json
{"color": {"bg": "#0f1115", "surface": "#171a21", "text": "#e8eaf0",
           "muted": "#a3a9b8", "accent": "#5b8cff", "danger": "#ff5d5d"},
 "type": {"display": "Inter Tight", "body": "Inter", "mono": "JetBrains Mono",
          "scale": 1.25, "base": 16},
 "space": [4, 8, 12, 16, 24, 32, 48, 64], "radius": {"sm": 4, "md": 8},
 "motion": {"enter": {"ms": 400, "ease": "cubic-bezier(0.05,0.7,0.1,1)"},
            "exit": {"ms": 200, "ease": "cubic-bezier(0.3,0,0.8,0.15)"}},
 "contrastPairs": [{"fg": "#e8eaf0", "bg": "#0f1115", "kind": "text"}]}
```

## Rules

- No color, font, radius, or easing outside the tokens. A new need becomes a
  new token with a reason, reviewed by the owner.
- Light and dark themes are both specified; a role missing in one theme is a
  defect.
- Logo: keep clear space of at least the logo's cap height on every side,
  respect the minimum size, use the light or dark lockup that passes contrast.
  Never recolor, stretch, outline, or add effects.
- Voice: plain, specific, verifiable. Name the reader's outcome, then the
  feature. No hype words the evidence cannot back.
- Fonts need a recorded licence (OFL or owned) before use in renders.

### Exceptions and imports

- Semantic exception: an off-brand hue is allowed only for one named
  semantic use (for example test-fail red and test-pass green), recorded in
  the palette with that use and contrast-checked like any token.
- Imported material gets a documented off-palette -> palette remap table
  before it ships.
- Logo on dark: white single-colour logo; the colour logo only on a white
  card.

## Brand card

When a brand already has guidelines, keep a one-page brand card: a short,
checkable digest that agents load first and treat as binding. Every value
is measured from approved, live material (pixel-sampled hex, fonts read
from the source or a PDF export, computed contrast), never invented. A
generic or third-party template is never a brand source. Sections, in order:

- Header: version, date, owner role, website, sources and "not sources".
- Logo: files, clear space, minimum size per context, allowed backgrounds.
- Palette by role, allowed text pairs and banned pairs with their ratios.
- Type: families per role and script, glyph gaps with fallbacks, absolute
  scale per canvas, floors, mixed-script rule (D05).
- Grid and layout set; media, social and identity zones (LTR and RTL UI).
- Imagery, icons, voice; then the check commands.

Extensions made while designing are written back into the card.

## Identity set

- One master profile mark and one master cover, adapted per platform
  (Facebook, LinkedIn, Google account), never redrawn per platform.
- Per size: overlay the avatar circle (mark inside 92 % of it) and the
  platform's profile and logo zones for LTR and RTL UI; check the photo at
  250, 96, 64, 40, 32 and 24 px.
- Email signature: nested-table HTML with inline styles (no `<style>` or
  classes), images as marked slots with width and height (no hosted URL),
  small text measured on the rendered preview at its displayed size.

## Self-audit before delivery

Before every handoff, audit the deliverable against the brand card: one row
per rule, PASS or FAIL with the measurement and the evidence file. Then
re-review your own renders at full size and at the smallest display size;
fix and report anything that contradicts an earlier claim.

Push back with reasons, then accept an owner override cleanly. Social
surfaces show the exact master mark and cover, pixel-identical, from the
same files. Never invent copy, numbers or titles: verify against owner
sources and mark new copy (for example FAQ questions) for owner sign-off.

## Workflow

1. Look for existing brand sources (the brand card first); do not invent a brand when one exists.
2. If none exist, derive a minimal token set from the shipped CSS and mark it
   "proposed" for owner review.
3. Publish tokens as CSS variables for web and HyperFrames, and as Python or
   JSON constants for Manim and image templates.

## Verify

- `design_qc.py contrast --tokens theme.json` passes for every declared pair.
- `python3 scripts/ci/check_caliber_brand.py` passes for all `caliber-v1` first-party SVGs and manifests.
- Sampled frames or images use token colors only (eyedropper or palette
  extraction, documented in the PR).
- Logo clear space and minimum size measured on the rendered asset.
- Every brand-card value traces to a named source asset.
- A delivery ships with its brand self-audit table (all rows PASS).

## Caliber Design System v2.1 Brand Card (`caliber-v1`)

- **Version & Source:** Caliber Design System v2.1 (`data-geometry="caliber-v1"`, `docs/brand/palette.json` `schemaVersion: 4`, mirrored into `addons/design-qc/brand/` with 100% SHA-256 parity).
- **Universal Plate:** Every color product mark sits on an opaque `#FFFFFF` Calm Canvas tile (`rx="220"` at `1024x1024`; `1px #CBD5E1` keyline on light surfaces; `rx="7.5"` on `32x32` favicons). Dark surfaces use `#0F172A` Stealth Obsidian behind the `#FFFFFF` tile.
- **Strict 6-Token Color-Partition Law:**
  - `#0F172A` Stealth Obsidian (`17.85:1` AAA): primary dark-mode canvas across all dark apps, docs, SVGs, and `ChaosHub` wings.
  - `#FFFFFF` Calm Canvas: light base canvas and universal icon tile.
  - `#00335C` Deep Navy (`12.90:1` AAA): light-mode structural steel and circular social avatar discs only (never full dark-mode background slabs).
  - `#005596` Krypton Sapphire (`7.67:1` AAA): **Automation Signature — strictly `SHAFT` and parent `Automatest` (`0%` in any `Chaos*` asset).**
  - `#C4162A` Cyber Garnet (`6.01:1` AA): **AI Signature — strictly `Chaos*` and parent `Automatest` (`0%` in `SHAFT`).**
  - `#526378` Anodized Titanium (`6.15:1` AA): Chaos secondary machined metal (`0%` in `SHAFT` or `Automatest`) and light-mode interactive border.
- **WCAG 2.2 SC 1.4.11 Borders & 33-Hex Legacy Blocklist:** Dark interactive/focus borders use `#64748B` (`3.75:1 >= 3.0:1` on `#0F172A`; `#526378` is `2.90:1` fail on dark). Light interactive borders use `#526378` (`6.15:1` on `#FFFFFF`). All 33 retired legacy hexes (including `#06080D`, `#10141C`, `#FF3B4D`, `#FFB547`, `#0EA5E9`, `#14B8A6`, `#E11D48`) are blocked; `#E11D48` has a narrow dark-app code-only carve-out (`.kt`/`.java`/`.py`/`.swift` Chaos dark CTA/jump-pill, never SVGs/XML/CSS/HTML/`chaos-hub`/marks).
- **UI Physics, Zero-CLS SVGs & Typography:** Enforce Disney 12 UI physics (`ConfirmPulse`, `SharedElementMorph`, `OpticalIconSwap`, `reduced_motion_ms: 0`, `rtl_logical: true`, `@media (prefers-reduced-motion: reduce)`), explicit `width`/`height` on `<picture>` dual-theme `<img>` and `<svg>` elements, and IBM Plex typography (`IBM Plex Sans`, `IBM Plex Sans Arabic`, `IBM Plex Mono`).
- **Vector Geometry:** Pure `M/L/H/V/Z` polygonal `<path>` commands plus `<rect>` tile/slit primitives; zero curves, blur filters, or external image embeds.
- **Check Command:** `python3 addons/design-qc/scripts/design_qc.py caliber <path> && python3 scripts/ci/check_caliber_brand.py && python3 scripts/ci/render_brand_mark.py --check`.

## Sources

Re-expressed with attribution from Anthropic `brand-guidelines` and
`theme-factory` (Apache-2.0); see INVENTORY.md.
