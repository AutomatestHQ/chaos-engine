---
name: micro-polish
description: Use when a web UI, slide or still is functionally done but feels off, before final QC.
---

# W04 Micro-polish

## Use when

The last pass before delivery on a web UI, a slide or a still. It pairs
with [D04 web interface audit](../web-interface-audit.md) and
[W01 anti-generic lint](anti-generic-lint.md).

## Rules

1. Concentric radius: inner radius = outer radius - padding. Nested
   corners share one centre.
2. Optical alignment beats geometric alignment: nudge play triangles,
   icon-plus-label buttons and asymmetric glyphs until they look centred.
   Optical alignment mirrors in RTL: directional icons (arrows, play,
   chevrons) flip; non-directional icons do not.
3. Layered shadows for elevation: two or more soft, transparent shadows
   rather than one hard shadow or a depth-only border. Keep borders for
   structure and state.
4. Hit target >= 44px on touch (at least 40px in dense desktop UI).
   Extend small controls with a pseudo-element, and never let two hit
   areas overlap.
5. Hover and focus are designed states: every interactive element has a
   visible hover and a visible `:focus-visible` ring.
6. Surfaces: on the web apply all of the rules. On slides and stills
   apply concentric radius, optical alignment and layered shadows.

## Image hover-reveal

A hero image that reveals a second state under the pointer.

1. Decorative only: no text, link or CTA is hover-gated. The base image
   stands alone and carries the message.
2. The two states are pixel-registered: derive state B from state A (same
   seed and frame, or inpainting). Verify with a 50% overlay or a diff.
3. Native first: CSS `mask-image` or `clip-path` driven by pointer CSS vars
   (`--x`, `--y`) set on `pointermove`. Use WebGL only when a shader is
   needed and its licence is commercial and unbranded.
4. Performance: animate mask, transform and opacity only; rAF-throttled,
   lerped, paused offscreen; durations from W02 tokens.
5. Fallbacks: under `(hover: none)` play one slow auto reveal or show the
   static image, never tap-gated. Reduced motion shows the static image.
   The reveal layer is not focusable; the CTA keeps `:focus-visible`. The
   sweep direction mirrors in RTL.
6. Other media: video and Shorts use a scripted cursor-path HTML motion
   hero; decks and stills use a before/after split or wipe.

## Named Micro-Interaction Vocabulary (Clean-Room, Zero Copied Bytes)

| Pattern | Physics / Trigger | RTL (`[dir="rtl"]`) Mirror | Hover / Reduced-Motion |
| --- | --- | --- | --- |
| `pen-underline` | `scaleX(0 -> 1)` stroke draw, `200ms` ease-out | Flip `transform-origin` `inline-start` | `@media (hover: hover) and (pointer: fine)`; `0.01ms` |
| `arrow-relay` | Outgoing arrow exits, incoming enters `4px`, `180ms` | Negate X translate, flip glyph | Hover-gated; opacity swap under reduce |
| `lift-and-tilt` | `translateY(-2px)` + soft shadow tier bump, `<= 180ms` | Symmetric (no tilt flip) | Hover-gated; static border highlight |
| `closing-brackets` | 4-corner SVG/CSS reticle converges `8px -> 0px` | Symmetric | Triggered on focus/hover; instant opacity |
| `plus-to-cross` | `rotate(0 -> 45deg)` disclosure toggle, `160ms` | Symmetric | Click/focus; `0.01ms` |
| `self-drawing-check` | `stroke-dashoffset` draw-on completion, `220ms` | Symmetric (tick orientation intact) | State commit; instant check reveal |
| `blur-state-swap` | Cross-fade `blur(4px) -> 0` + opacity `0 -> 1`, `180ms` | Symmetric | Reduced motion drops blur, keeps fade |
| `selection-hop` | Shared-axis active indicator pill slide, `220ms` | Logical `inset-inline-start` | Reduced motion snaps pill via opacity |
| `damped-error-shake` | 4-step decay `+-11 -> -+7 -> +-3.5 -> -+1.2 -> 0px` | Symmetric | `aria-invalid="true"` + live region; border pulse under reduce |
| `tabular-number-roll` | `tabular-nums` digit cross-slide, `200ms` | Digits stay LTR inside isolate | Instant digit update under reduce |

Do-Not-Adopt firewall (require explicit `design-qc: allow` waiver on utility/docs cards): `confetti-burst`, `gooey-metaball`, `3d-glare-tilt`, `iridescent-edge-shimmer`, `cursor-ring`.

## Verify

- [ ] Hover-reveal: 50% overlay shows no drift; the page works with the
      reveal removed; captures under `(hover: none)`, reduced motion and
      `dir="rtl"`; `design_qc.py hovergate <src>` passes.

- [ ] For each nested rounded element, inner = outer - padding.
- [ ] Crops of icon buttons look centred at 2x zoom, in LTR and RTL, and
      only directional icons are flipped.
- [ ] Every control measures >= 44px on touch, with no overlapping hit
      areas.
- [ ] Tabbing through the page shows a focus ring on every control.

## Sources

- Adapted with attribution from
  [make-interfaces-feel-better](https://github.com/jakubkrehel/make-interfaces-feel-better)
  @35545ea by Jakub Krehel, MIT.
- Hover-reveal pattern studied from a no-code tool's cursor-mask effect
  (proprietary, reference only; no script or asset used).
- [WCAG 2.2 target size](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)
