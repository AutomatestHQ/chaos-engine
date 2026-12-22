# Accessibility (WCAG 2.2 AA) Testing

Combine automated AST/DOM scanning with keyboard, focus, and OS font-scale viewport verification.

## Automated Scan (axe-core / Playwright)
- Run `AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze()` on key routes and dialogs.
- Assert zero `critical` and `serious` violations; track legacy waivers with expiration dates rather than disabling rules globally.
- Test both light/dark themes and `320px`–`1440px` viewports for reflow (`1.4.10`) and text spacing (`1.4.12`).
- Run a `125%` mobile OS font-scale E2E check (`360px`/`384px` viewport with root `html` `font-size: 125%` / `20px`): assert `document.documentElement.scrollWidth <= window.innerWidth` and verify every `position: fixed` launcher/sheet bounding box stays fully inside `[0, window.innerWidth] x [0, window.innerHeight]` with `>= 44x44` (`48x48` mobile) touch targets (`2.5.8`). Anchor `.sr-only` helpers with `inset: 0; clip-path: inset(50%)` so nowrap text never widens layout overflow.
- In non-privileged Linux containers, prefer Playwright's managed browser context or wrap direct headless Chromium CLI probes with `timeout` and `--no-sandbox --disable-dev-shm-usage --disable-gpu` to avoid D-Bus/Zygote hangs and `/dev/shm` tab crashes.

## Manual & Scriptable Keyboard Flows
- Tab order matches visual reading flow; no keyboard traps (`2.1.2`).
- Modals and mobile bottom sheets trap focus while open, lock background scroll, and restore focus to trigger on `Escape` or backdrop close.
- Interactive elements have visible `:focus-visible` outlines (`2.4.7`, `2.4.11` focus not obscured).
- Accessible names/roles exist for every control (`button`, `link`, form inputs with `<label>`/`aria-label`, icon-only mobile FABs with explicit `aria-label`).
- Color contrast >= `4.5:1` normal text, `3:1` large text and UI components (`1.4.3`, `1.4.11`).
