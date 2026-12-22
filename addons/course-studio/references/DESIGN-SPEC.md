# Course Studio `1920x1080` Slide-Deck DESIGN-SPEC

Every course chapter deck compiles at `1920x1080` with shared typography, OKLCH palette, and verified WCAG contrast across all chapters.

## Coherence & Accessibility Invariants

- Canvas: fixed `1920x1080` (`16:9`), outer margin `>= 64 px`.
- Typography: consistent heading/body/code font stack and minimum body size `>= 24 px`.
- Contrast: all foreground/background pairs meet `>= 4.5:1` (`>= 7.0:1` for captions/overlays).
- AI Disclosure & Commercial Window: landing metadata discloses AI-assisted generation accurately and verifies pricing/coupon expiry dates before publishing.

## Pure-OOXML EMU Slide Overlap, Motion Budget & Commercial SPDX Gates

- **Foreground Bounding-Box Safe Margin & Collision (`gate_overlap`):** Every non-full-bleed foreground shape stays inside the `>= 64 px` outer margin on the normalized `1920x1080` (`18,288,000 x 10,287,000` EMU) canvas with `<= 2.0%` pairwise AABB intersection ratio (`0` AGPL `pymupdf` or `LibreOffice` runtime dependency).
- **Animation & Swept Motion-Path Budget (`gate_motion_budget`, `gate_motion_overlap`):** Slides cap OOXML animations (`animEffect`, `animRot`, `animMotion`, `animScale`) at `<= 6` per slide (`<= 2` motion paths) and verify swept motion bounding boxes never collide with stationary callouts.
- **Commercial SPDX & Batch Distillation Cap (`distill_budget`):** All source resources must carry explicit permissive SPDX identifiers (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `CC-BY-4.0`, `CC0-1.0`); `AGPL`, `GPL`, `SSPL`, `ELv2`, `CC-BY-NC`, and `unknown` licenses fail preflight closed.
