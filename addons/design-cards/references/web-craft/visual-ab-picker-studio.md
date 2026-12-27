---
name: visual-ab-picker-studio
description: Build zero-CDN, live-animated Side-by-Side Visual A/B Picker Studios so owners pick visual direction from moving stages instead of prose.
---

# Side-by-Side Visual A/B Picker Studio

Load when a video, motion, brand, or UI task has `2..7` visual decisions and the owner wants side-by-side comparison before full production.

## Iron Rules

1. **Moving Stages Side-by-Side:** Render `Option A` and `Option B` (`repeat(2, minmax(0, 1fr))`, stacked `< 900px`) inside locked `16:9` (or `9:16`) CSS/SVG/Canvas viewports with real CLI output, lockup SVGs, and embedded fonts.
2. **One Variable Per Pair (`2..7`):** Isolate one orthogonal axis per pair; keep aspect ratio, type scale, and tokens constant across `A` and `B`.
3. **Zero-CDN & WOFF2 OTS Gate:** Inline every `.woff2` and SVG (`0` external `https://` assets). Run `verify-woff2` before base64 encoding; a 1-byte truncated Brotli stream fails Chromium OTS SFNT decode.
4. **`HB5` Glyph & Caliber v2.0 Partition:** Ban `U+2014` em-dashes in display/caption copy. Enforce `0%` `#005596` in Chaos visuals, `0%` `#C4162A` in `SHAFT Engine`, `#FFFFFF` calm plates, Space-Separated Title Case.
5. **Interactive Inspection & 1-Click Ballot:** Include `Pause / Resume Motion` (`prefers-reduced-motion: reduce`), `Expand 16:9 Zoom` (`Esc`/backdrop), per-pair select state, and `Copy My A/B Picks` emitting `Pair 1 (<Axis>): 1A, Pair 2 (<Axis>): 2B, ...`.

## Verify

```bash
python3 addons/design-skills/scripts/visual_ab_studio_governor.py verify-woff2 <font.woff2> --sha256 <64hex>
python3 addons/design-skills/scripts/visual_ab_studio_governor.py audit-html <studio.html> --product-line chaos-engine
```
