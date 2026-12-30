# Caliber v2.1 Motion, 20-Tip Polish & 12-Component Contract

Opt-in add-on (`data-geometry="caliber-v1"`, `+0 B` L1). Zero em-dashes in UI chrome.

## Motion & UX Laws (`[11]..[20]`)

11. `ConfirmPulse` (no `scale(0)`).
12. `SharedElementMorph` (`transform`/`opacity` only; no `all`/`top`/`left`/`right`/`bottom`/`width`/`height`/`margin`/`padding` transitions).
13. `OpticalIconSwap` (cross-fade + micro-scale in fixed box).
14. `RubberBandBoundary` (`d' = 0.55*d*R / (d + 0.55*R)`).
15. `MaskedDirectionalReveal` (`rtl_logical: true`).
16. `StagedFocusScrim` (explicit close control).
17. `FrequencyZeroGate` (`0ms` high-freq & `prefers-reduced-motion: reduce`).
18. `FittsHitTargetGuard` (`48dp` Android / `44pt` iOS / `40px` Web / `36px` Desktop).
19. `HicksProgressiveDisclosure` (`<= 1` primary CTA per card/screen).
20. `DohertyFlowBudget` (`<= 100ms` sync feedback, `<= 400ms` settle).

## Polish (`[T01]..[T20]`), Viewport & Focus

`text-align: start`, `font-weight: 400` body, `1.15` display line-height, slate-tinted shadows, sentence-case controls (preserve Space-Separated Title Case brands), persistent `<label>`, verb+object CTAs, `margin-inline-end: auto` opposite Save, right-aligned `tabular-nums slashed-zero` metrics, `100svh` (never bare `100vh`), `:hover` inside `@media (hover: hover)`, styled `:focus-visible` (no naked `outline: none`), logical CSS properties only.

## 12 `CaliberKit` Components (8 States)

`CaliberSquircleBadge`, `CaliberActionButton`, `CaliberCalmPill`, `CaliberCardSurface`, `CaliberSharedModalSheet`, `CaliberSegmentedSwitch`, `CaliberStatusIndicator`, `CaliberDisclosurePanel`, `CaliberToastBanner`, `CaliberSearchCommandBar`, `CaliberMetricTile`, `CaliberEmptyErrorState`.
States: `default`, `hover`, `focus_visible`, `active`, `disabled`, `loading`, `empty`, `error`.
Surfaces: Light `#FFFFFF`/`#F8FAFC` (`#526378` SC 1.4.11 border, `#0F172A` ink); Dark `#0F172A`/`#162033` (`#64748B` `3.75:1` border, `#F8FAFC` ink). Enforced via `design_qc.py caliber` (33-hex legacy blocklist + scoped `#E11D48` dark-app code-only rule, strict 6-token partition, Zero-CLS `<picture>`/SVG `width`/`height`, IBM Plex typography).

## `[K01]..[K05]`, `[R01]..[R05]`, `[P01]..[P04]` & Firewall

- `[K01]..[K05]`: 3-tier elevation (`L0->L1->L2`), 3-role type triad, `60/30/10`, status pills, `R_outer = R_inner + padding`.
- `[R01]..[R05]`: `375px`/`320px` scroll tables, `clamp()` KPIs, search reflow, `48dp`/`44pt` toolbar, `env(safe-area-inset-bottom)` fixed bars.
- `[P01]..[P04]`: `0ms` cached shell, `1*RTT <= 400ms` parallel launch (`Promise.all` / Kotlin `async` / Swift `TaskGroup`); ban waterfalls (`depth > 2`).
- `DESIGN.md` cap: `< 5,000` tokens. Prod strip: `dialkit`, `__caliber_tuner__`, `impeccable.style`.
- Clean-room SPDX: Reels 1-2 & Video 5 re-implemented clean-room (`0` copied lines). Firewalled: Reel 3 (`nathancole.ai` `"POLISH"`), Reel 4 (`375px`), Reel 6 (`5 tokens`), `impeccable.style` telemetry/World Builder, CC-BY/vendor copy, `$249` Interface Craft, `transitions.dev` Pro, `Mobbin`/`Refero` MCPs.
