# Web-craft tokens, type, spacing, motion review, a11y & cascade (W06–W10, W15)

Consolidated web-craft measurement and token cards. Load the matching D-card or craft card first.

## W06 Measured web type

### Use when
Web text values are set or reviewed. Extends [D05 typography and layout](../typography-layout.md) and [W04 micro-polish](micro-polish.md).

### Rules
1. **Unitless line-height:** display 1.1, headings 1.2-1.3, body 1.5-1.6; any text that wraps to 3 lines or more at least 1.4.
2. **Weights:** 100-300 only at 28 px and up; below 18 px weight 400 or heavier.
3. **Tracking in em:** headings at 24 px and up -0.01em to -0.02em; uppercase labels at 14 px or smaller +0.05em; body 0. Never `font-kerning: none`.
4. **Wrapping:** `text-wrap: balance` on headings only (Chromium ignores it past 6 lines); `text-wrap: pretty` on paragraphs; `text-align: start`, no justified UI text.
5. **Properties over raw settings:** `font-weight: 650`, `font-variant-numeric: tabular-nums`; tabular numerals on timers, counters, amounts and numeric columns, proportional in prose.
6. **Load every face used:** no synthesized bold or italic; turn synthesis off only per longhand, after checking the fallback stack.
7. **Floors:** inputs 16 px on iOS (or keep 16 px and scale); UI menus 14 px, captions 13 px, rarely under 12 px; sizes in rem.
8. **Edges:** `text-box: trim-both cap alphabetic` on buttons and badges (progressive enhancement); underlines `from-font`.
9. **Punctuation:** real typographic punctuation in rendered strings (… – — and curly quotes); code keeps straight quotes. In RTL caption lines, L02 rule 9 wins: neutrals touching a Latin run go inside the isolate or use ASCII.
10. **Severity:** unreadable text, truncation with no way back, or text clipped at 320 px width or 200% zoom is **Floor** (blocks delivery). Arabic text keeps letter-spacing normal ([L07](../lessons/index.md#arabic-rtl-type-mirroring)).

### Verify
- [ ] `design_qc.py typescale page.css` and `design_qc.py measure page.css`
- [ ] `design_qc.py artrack page/` (no tracking on Arabic runs)
- [ ] Checked at 320 px width and 200% zoom; inputs 16 px on iOS.
- [ ] Every weight and style used is loaded (no synthesis in DevTools).

### Sources
- [jakubkrehel/skills better-typography](https://github.com/jakubkrehel/skills/tree/019ab7c199154f4509b55f12d84a4f5b578dc606/skills/better-typography) @ `019ab7c199154f4509b55f12d84a4f5b578dc606` (MIT, adapted).

---

## W07 Spacing, grid and score

### Use when
A page or component is laid out, or a UI needs a review score. Pairs with [D05 typography and layout](../typography-layout.md) and [W06](#w06-measured-web-type).

### Rules
1. **Spacing scale only:** 4, 8, 16, 24, 32, 48, 64 px. Icon to label 4, card sections 24, page sections 48-64. Forms 300-500 px wide; body text is never full width.
2. **Neutrals:** the darkest neutral is not `#000` (about `#111827`); greys are tinted toward the brand temperature.
3. **Grid:** 4 / 8 / 12 columns at mobile / tablet / desktop; gutters 16 / 24 / 32; margins 16 on mobile, 24-48 on desktop; breakpoints 375 / 768 / 1024 / 1440.
4. **Score, don't vibe:** run the 8-check diagnostic (hierarchy, spacing, type, colour, depth, alignment, consistency, states). Score = `round(pass / 8 × 10)`; report the failing checks by name.
5. **One token source:** each project keeps one DESIGN.md that the agent reads first (inspiration only).

### Verify
- [ ] `design_qc.py spacing src/` (margin, padding and gap px on the scale)
- [ ] The review lists the 8 checks with pass or fail and the score.
- [ ] Checked at 375, 768, 1024 and 1440 px.

### Sources
- [wondelai/skills refactoring-ui](https://github.com/wondelai/skills/tree/c172996495bed0fcd26896a9416b2093fd7073f0) @ `c172996495bed0fcd26896a9416b2093fd7073f0` (MIT, adapted).
- [owl-listener/designer-skills layout-grid](https://github.com/owl-listener/designer-skills/tree/9a6930cf84a822eb458624bd11c61aac5bbdf224) @ `9a6930cf84a822eb458624bd11c61aac5bbdf224` (MIT, adapted).
- DESIGN.md idea: google-labs-code/stitch-skills design-md (Apache-2.0, inspiration).

---

## W08 Colour tokens, OKLCH and dark mode

### Use when
A palette, token set or dark theme is made or reviewed. Contrast floors stay in [D06 colour and contrast](../color-contrast.md).

### Rules
1. **Two tiers:** primitives (`--blue-600`) are never used in components; components use semantic tokens only (`--accent`, `--surface-2`).
2. **Role-driven ramps:** only generate steps a role uses; light-end steps about 0.04-0.05 OKLCH L apart.
3. **One hue, one purpose:** hues within 15° OKLCH are the same colour; a status hue sits at least 15° from the accent.
4. **Hue drift:** more than 10° hue spread across one ramp is drift.
5. **Lightness pairs:** bg L above 0.85 needs fg L under 0.45; bg L under 0.25 needs fg L over 0.75. APCA |Lc| 60 body (75 preferred) is a second opinion beside WCAG, never a replacement.
6. **Alpha text:** text over alpha colour (`/50`, `rgba`, `color-mix` with transparent) is measured on the rendered composite. White on a 500 fill usually fails; use 600. Over glows, grids or gradients, make the text transparent, screenshot its box per theme and breakpoint, and report the minimum ratio over the pixels: a 7.5:1 token pair measured 5.5:1 at its worst point.
7. **P3:** declare the sRGB value first, the vivid value inside `@media (color-gamut: p3)`.
8. **Dark mode:** 4 elevation surfaces from about `#121212` up, primaries desaturated 10-20%, text off-white (about `#E0E0E0`), not `#FFF`.
9. **Never report a contrast value you did not measure.**

### Verify
- [ ] `design_qc.py tokens src/` (no primitive tokens in components)
- [ ] `design_qc.py oklch tokens.css` (reads `--blue-600: oklch(...)`, `--accent`, `--error`) or `oklch palette.json` (adds fg/bg pairs)
- [ ] `design_qc.py p3fallback src/` and `design_qc.py contrast --tokens theme.json`
- [ ] Alpha text measured from a rendered screenshot.

### Sources
- [jakubkrehel/skills better-colors](https://github.com/jakubkrehel/skills/tree/019ab7c199154f4509b55f12d84a4f5b578dc606) @ `019ab7c199154f4509b55f12d84a4f5b578dc606` (MIT, adapted).
- [jakubkrehel/oklch-skill](https://github.com/jakubkrehel/oklch-skill/tree/0e81f040e16d48fcc61d3e1b7ea548542371321f) @ `0e81f040e16d48fcc61d3e1b7ea548542371321f` (MIT, adapted).
- Dark mode: owl-listener/designer-skills @ `9a6930cf84a822eb458624bd11c61aac5bbdf224` (MIT).

---

## W09 WCAG 2.2, measured

### Use when
A page or component is built or audited for accessibility. Extends [D04 web interface audit](../web-interface-audit.md).

### Rules
1. **Focus ring:** at least 3:1 against every colour it crosses (1.4.11), 2 px with an offset; a focused element is never fully hidden under sticky chrome (2.4.11): `scroll-margin-top` = header height.
2. **Tabindex** only 0 or -1; positive values are a finding. No `maximum-scale=1` or `user-scalable=no`.
3. **Targets** at least 24×24 CSS px (2.5.8 AA); aim 44 touch, 40 desktop. Every drag has a single-pointer alternative (2.5.7).
4. **Moving content** over 5 s needs pause (2.2.2); action and error toasts stay until dismissed.
5. **SPA route change:** update `document.title` and move focus to the `<h1>` or `<main>`.
6. **Severity:** HIGH only with a WCAG A/AA success criterion number or a blocked assistive-tech task; AAA and conventions are recommendations.

### Verify
- [ ] `design_qc.py a11yscan src/` (positive tabindex, zoom lock)
- [ ] `design_qc.py contrast --pair focus:bg:ui` for each surface crossed
- [ ] Keyboard pass with the sticky header; each finding cites its SC.

### Sources
- [jakubkrehel/skills better-accessibility](https://github.com/jakubkrehel/skills/tree/019ab7c199154f4509b55f12d84a4f5b578dc606) @ `019ab7c199154f4509b55f12d84a4f5b578dc606` (MIT, adapted).
- [addyosmani/web-quality-skills accessibility](https://github.com/addyosmani/web-quality-skills/tree/afa8da942115f2961fdbfa80807ea0b232ff6c00) @ `afa8da942115f2961fdbfa80807ea0b232ff6c00` (MIT, inspiration).

---

## W10 UI motion review

### Use when
UI motion or drag interaction is reviewed. Tokens live in [W02 motion tokens](motion-tokens.md); film motion in [D08](../motion-principles.md).

### Rules
1. **No motion** on keyboard-initiated actions or actions used 100+ times a day.
2. **UI motion 300 ms or less** unless justified; never `ease-in` on UI enter; no `transition: all`.
3. **Never from `scale(0)`:** start at 0.9-0.97 plus opacity; popovers scale from the trigger origin.
4. **Stagger** group entrances 30-80 ms; slow the deliberate phase, snap the response.
5. **Reduced motion is gentler, not zero:** keep opacity and colour, drop movement. Hover effects sit inside `@media (hover: hover) and (pointer: fine)`.
6. **Pointer feel:** highlight on pointer-down, commit on up; about 10 px hysteresis before a drag picks a direction; never lock input during a transition; an interrupted animation starts from the live on-screen value.
7. **Fix order:** remove, then shorten, then re-ease, then re-origin.
8. **Damped error shake:** Use 4-step decaying horizontal offsets (`+-11 -> -+7 -> +-3.5 -> -+1.2 -> 0 px`) paired with `aria-invalid="true"` and an `aria-live` status message; under `prefers-reduced-motion: reduce`, degrade to a semantic border pulse (use `0.01ms`, never `0s`/`0ms`).
9. **Zero-CLS skeleton handoff:** Lock skeleton dimensions (`width`/`height`/`aspect-ratio`) to final content bounds so handoff produces `CLS = 0.000`, and cap any second-line reveal trail at `40-60ms`.

### Verify
- [ ] `design_qc.py a11yscan src/` (transition: all, ease-in, over 300 ms)
- [ ] `design_qc.py uimotion src/` and `design_qc.py hovergate src/`
- [ ] Reduced-motion pass recorded; an interrupted drag checked by hand.

### Sources
- [emilkowalski/skills review-animations, apple-design](https://github.com/emilkowalski/skills/tree/2d228630ba1446365f614a108cb8252f1feda202) @ `2d228630ba1446365f614a108cb8252f1feda202` (MIT, adapted).

---

## W15 CSS cascade safety

Style-only edits break in the cascade, not in the rule you changed.

### Rules
1. **Grouped selectors:** removing `.x` from a shared rule (e.g. a dark `border-color` group) drops every declaration it got there. Diff the computed styles of the touched elements in every theme before and after.
2. **One edge differs:** give the edge colour a custom property (`--card-edge`) and let the theme rule set only the variable. Never add a second override rule.
3. **Shorthand clobbers longhand:** a later `border-color` or `border` resets an earlier `border-top` colour. Keep accent edges out of grouped colour resets, or re-declare the accent edge after the reset, or use the rule 2 variable.
4. **Masks:** pair `-webkit-mask` with `mask` and `-webkit-mask-image` with `mask-image` in the same rule (older Safari needs the prefix).

### Checks
- [ ] Computed-style diff per theme is empty except the intended change.
- [ ] `design_qc.py maskprefix <css-or-dir>` passes.
- [ ] `design_qc.py hovergate <css-or-dir>` passes.
