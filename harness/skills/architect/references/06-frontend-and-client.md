# 6. Frontend and Client

Client state is a cache, not source of truth.

## Rules

- Server state via cache (React Query/SWR); UI state separate.
- Optimistic updates with rollback on error.
- Accessibility: keyboard, screen reader, contrast (WCAG AA), anchored `.sr-only` (`inset: 0; clip-path: inset(50%)`).
- Bundle budget enforced in CI; code split by route; lazy-load optional widget/auth SDKs on interaction (`0 B` initial bundle growth).
- Mobile layout-viewport & `125%` OS font-scale resilience: apply `html, body { max-width: 100%; overflow-x: clip; }`, clamp `rem` header/navbar spacing with `min(<rem>, <vw>)`, compact `@media (max-width: 768px), (pointer: coarse)` floating launchers to `>= 48x48` (`3rem`–`3.25rem`) circular icon FABs anchored via `env(safe-area-inset-*)` + live `visualViewport` offset (`documentElement.clientWidth - (vv.offsetLeft + vv.width)`), and size mobile bottom sheets with `left: 0; right: 0; width: 100%; max-width: 100dvw` (never `100vw`) plus backdrop and body scroll-lock.
- Never trust client input; validate server-side.

## Failure modes

- Stale cache after mutation.
- Memory leaks (subscriptions or `visualViewport` listeners not cleaned).
- Layout shift (no dimensions) or mobile layout-viewport horizontal expansion under `110%`–`125%` OS system font scaling pushing `position: fixed` right-anchored pills off-screen.
- Over-fetching (no pagination).

## Checklist

- [ ] Loading/error/empty/offline/permission-denied states
- [ ] a11y audit + `125%` root font-scale mobile reflow (`360px`–`384px`)
- [ ] Bundle size budget (`0 B` initial growth for deferred widgets)
- [ ] Offline/degraded behavior defined
