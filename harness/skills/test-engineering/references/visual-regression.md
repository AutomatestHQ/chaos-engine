# Visual Regression Testing

Prevent unintended layout, CSS, and rendering drift across viewports and themes.

## Deterministic Captures
- Disable or freeze CSS animations (`animations: "disabled"` in Playwright) and wait for fonts/network idle before snapshots.
- Pin timezone, locale, viewport size, and deviceScaleFactor (`1` or `2` consistently across Linux CI containers).
- Generate Dockerized/CI-matched baselines so font anti-aliasing on developer macOS/Windows never breaks Linux CI snapshots.

## Masking Dynamic Regions
- Mask timestamps, UUIDs, rotating avatars, and charts (`mask: [page.getByTestId("clock")]`).
- Seed deterministic mock data instead of loosening pixel diff thresholds (`maxDiffPixelRatio <= 0.01`).
- Organize screenshots by `(route, viewport, theme)` and capture critical component states (`empty`, `loading`, `error`, `overflow`).
