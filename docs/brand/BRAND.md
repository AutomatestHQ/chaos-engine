# ChaosEngine Identity — Caliber Design System v2.0

**ChaosEngine** (*by [Automatest](https://www.automatest.org/)*) uses the **Caliber Design System v2.0** (`data-geometry="caliber-v1"`) across the Automatest and Chaos engineering suites.

The **ChaosEngine** emblem follows the *Kingdom Come Cyborg* archetype: an **Anodized Titanium (`#526378`)** upper-left C-arch and **Deep Navy (`#00335C`)** lower C-base framing a **Cyber Garnet (`#C4162A`)** upper-right logic gate and the untouched Red/White **Cyber-Octagon** (`#C4162A` octagon + `#FFFFFF` horizontal slit) on a universal **Calm Canvas (`#FFFFFF`)** tile.

## Color-Partition Law (Binding)

| Token | Hex | Contrast on `#FFFFFF` | Binding Scope |
| --- | --- | --- | --- |
| Calm Canvas | `#FFFFFF` | — | Universal opaque icon tile (`1px #CBD5E1` keyline on light pages) |
| Tile Keyline | `#CBD5E1` | — | Light-surface tile border and `32x32` `rx="7.5"` favicon stroke |
| Deep Navy | `#00335C` | `12.90:1` AAA | Shared structural steel across Automatest, SHAFT, ChaosEngine, ChaosControl, ChaosTerminal, ChaosCut |
| Krypton Sapphire | `#005596` | `7.42:1` AAA | **Automation Signature — strictly exclusive to `SHAFT` and parent `Automatest` (`0%` in any `Chaos*` mark)** |
| Cyber Garnet | `#C4162A` | `6.04:1` AA | **AI Signature — strictly exclusive to `Chaos*` products and parent `Automatest` (`0%` in `SHAFT`)** |
| Anodized Titanium | `#526378` | `5.98:1` AA | Chaos secondary machined metal (`0%` in `SHAFT` or `Automatest`) |
| Stealth Obsidian | `#0F172A` | `17.40:1` AAA | Dark canvas background and `ChaosHub` Variant 1 swept armored wings |

## Asset map

| Asset | Use |
| --- | --- |
| [`symbol-primary.svg`](symbol-primary.svg) | Canonical `caliber-v1` ChaosEngine mark on `#FFFFFF` tile |
| [`symbol-light.svg`](symbol-light.svg) | Composed mark on Calm Canvas (`#FFFFFF`) with `#CBD5E1` keyline |
| [`symbol-dark.svg`](symbol-dark.svg) | Calm-Canvas-plated mark on Stealth Obsidian (`#0F172A`) |
| [`lockup-light.svg`](lockup-light.svg) | Horizontal lockup on Calm Canvas (`#FFFFFF`) |
| [`lockup-dark.svg`](lockup-dark.svg) | Horizontal lockup on Stealth Obsidian (`#0F172A`) with `#FFFFFF`-plated tile |
| [`symbol-monochrome-black.svg`](symbol-monochrome-black.svg) | One-ink Deep Navy (`#00335C`) mark |
| [`symbol-monochrome-white.svg`](symbol-monochrome-white.svg) | One-ink reverse Calm Canvas (`#FFFFFF`) mark |
| [`favicon.svg`](favicon.svg) | Light browser tab icon (`#FFFFFF` + `#CBD5E1` keyline) |
| [`favicon-dark.svg`](favicon-dark.svg) | Dark browser tab icon (`#FFFFFF`-plated tile) |
| [`favicon-16.svg`](favicon-16.svg) | Dedicated 16 px light micro-mark (`crispEdges`) |
| [`favicon-16-dark.svg`](favicon-16-dark.svg) | Dedicated 16 px dark micro-mark (`crispEdges`) |
| [`specimen.svg`](specimen.svg) | Light, dark, one-ink, and micro-size proof sheet |
| [`installer-ignition-cockpit.svg`](installer-ignition-cockpit.svg) | Animated Caliber installer cockpit (`prefers-reduced-motion` slit pulse) |
| [`palette.json`](palette.json) | Machine-readable Caliber v2.0 tokens (`schemaVersion: 4`) |
| [`brand-manifest.json`](brand-manifest.json) | SHA-256 manifest for first-party Caliber marks (`chaosengine`, `chaosterminal`, `chaoscontrol`, `chaoscut`, `chaoshub`, `shaft`) and client icons |
| [`shaft/`](shaft/) | Pure 2-tone Navy + Sapphire Caliber `SHAFT` marks (`0%` Red / `0%` Titanium) |
| [`chaosterminal/`](chaosterminal/) | Caliber `ChaosTerminal` `>_` marks (`0%` Sapphire) |
| [`chaoscontrol/`](chaoscontrol/) | Caliber `ChaosControl` interlocking clasp + diamond lock marks (`0%` Sapphire) |
| [`chaoscut/`](chaoscut/) | Caliber `ChaosCut` split-frame razor marks (`0%` Sapphire) |
| [`chaoshub/`](chaoshub/) | Caliber `ChaosHub` Variant 1 Stealth Obsidian + Titanium + Cyber-Octagon marks (`0%` Sapphire) |
| [`../assets/social-preview-1280x640.svg`](../assets/social-preview-1280x640.svg) | GitHub Social Preview (`1280x640`, embeds `caliber-v1` verbatim) |
| [`../assets/chaosengine-hero-demo.svg`](../assets/chaosengine-hero-demo.svg) | Animated Live Plan TUI & safety gate showcase (`caliber-v1` header tile) |
| [`../assets/chaosengine-hook-pipeline.svg`](../assets/chaosengine-hook-pipeline.svg) | Animated 5-layer portable hook pipeline diagram (`caliber-v1` header tile) |

## Construction and use

- Every first-party SVG uses `data-geometry="caliber-v1"` and pure `M/L/H/V/Z` polygonal paths (plus `<rect>` tile/slit primitives).
- Never mix `#005596` Krypton Sapphire into any `Chaos*` mark, and never mix `#C4162A` Cyber Garnet or `#526378` Anodized Titanium into `SHAFT`.
- Never place dark-mode marks directly on dark backgrounds without their `#FFFFFF` Calm Canvas tile plate; on light pages add a `1px #CBD5E1` keyline.
- Keep clear space equal to `0.25w` around square marks and `0.5h` around horizontal lockups.
- Run `python3 scripts/ci/check_caliber_brand.py` to enforce geometry, color-partition, legacy-hex absence, and `100%` SHA-256 parity across `docs/brand/` and `addons/design-skills/brand/`.

## OS-Default Theme Standard (`THEME-OS-CE-E1`)

- `system` default -> `light` | `dark` override; live OS listener; zero flash; WCAG 2.2 AA; `0%` Sapphire in `Chaos*`, `0%` Garnet/Titanium in `SHAFT`.
- CLI/TUI: honor `CHAOS_ENGINE_THEME`, `COLORFGBG`, `NO_COLOR` (no `#FFFFFF` block on dark TTY). SVGs: `@media (prefers-color-scheme: light)`.
- Matrix: `chaos-engine` (master), `chaos-control`, `chaos-terminal`, `chaos-hub`, `automatest-website`, `shafthq.github.io`, `shaft`.

## Social preview export

Export [`../assets/social-preview-1280x640.svg`](../assets/social-preview-1280x640.svg) to a temporary PNG outside git so repository size stays lean:

```bash
rsvg-convert -w 1280 -h 640 docs/assets/social-preview-1280x640.svg -o /tmp/social-preview-1280x640.png
```
