# Anti-Slop Design.md & Wireframe Tournament (UNS-CE-E1)
Clean-room spec for `unslop_design_md_and_wireframe_tournament_governor.py`. Zero upstream code reused.
- Profiles: `enterprise_saas`, `docs_editorial`, `terminal_tui`, `studio_course`, `arcade_gaming_hud`, `vr_spatial`.
- `design.md`: `## Stop using` (14 bans paired with positive anchors) + `## Preferences` (6 anchors).
- Stage-1 greyscale: `chroma <= 0.008`, `>= 3` tiers (`min_delta_L >= 0.14`), focal `[0.18, 0.46]`, `grid % 4 == 0`, `align >= 0.75`, `jakob >= 0.75`.
- OKLCH: Ottosson OKLCH -> linear sRGB `[0, 1]` gamut + WCAG 2.2 contrast + dark-surface polarity delta.
- Tournament: `N == 10` compact trait dicts (`<= 140` tok), layout Jaccard diversity `>= 0.25`, savings `>= 0.80`.
