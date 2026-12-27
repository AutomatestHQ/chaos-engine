# Kid-Safe Educational Game Studio (Caliber v2.0 Design Card)

> Scope: Offline HTML5 / Three.js (`r188`) PWA & Godot 4.6+ kid-safe educational games.
> Zero L1 context delta (`+0 B` `always-loaded-budget.json` = `7,083 B` untouched).

## 1. Visual & Accessibility Invariants
- Palette: Caliber v2.0 Duo tokens only (`#162033` Slate Night, `#00335C` Deep Navy, `#C4162A` Signal Crimson, `#F8FAFC` Paper White). Zero legacy blue.
- WCAG 2.3.1 Photosensitive Epilepsy (PSE) gate: hard clamp `<= 3.0 Hz` luminance flash frequency across VFX, transitions, and celebrations.
- Age `3-7`: `>= 56 px` touch target, `>= 16 px` gap, paired icon + audio cues, zero mandatory text reading.
- Age `8-12`: crisp geometric badges, non-punitive retry loops, zero dark-pattern timers.

## 2. Pedagogy: ECD Stealth Assessment + Cold-Start FSRS
- Competency evidence emits directly from gameplay actions (placement, routing, balancing, pattern completion).
- Hard reject `quiz_popup_interrupt` and chocolate-covered-broccoli modals.
- Cold-start spaced repetition: Leitner-to-Default-FSRS with `daily_new_cap <= 7`; personal FSRS fitting stays locked until `review_count >= 1000`.

## 3. Clean-Room 10-Family / 11-Repo SPDX Firewall
- Zero upstream code copied; only architectural invariants and API bounds referenced. 10 technology families span 11 repos (`jrouwe/JoltPhysics` + `jrouwe/JoltPhysics.js`).
- Hard blocks: `materialmaker.org` `CC-BY-SA` graphs, display-bound `--export-material`, Autodesk `Fbx SDK` / `fbx2ozz` (enforce `gltf2ozz`), Effekseer `DXLib` samples, `EXT_meshopt_compression` version `!= 0`.
- `OFL-1.1` fonts must pass subsetting/renaming compliance before bundling.

## 4. Mobile WebGL2 Runtime Budget
- `particles <= 2048`
- `voxel_chunks <= 64`
- `fixed_dt_s == 1/60` (`0.0166667 s`)
- `max_frame_clamp_s <= 0.050`
