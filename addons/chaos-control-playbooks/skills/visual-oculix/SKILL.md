---
name: visual-oculix
description: Use when grounding UI targets visually with OculiX 4.0, OCR, or HiDPI-aware template matching.
license: MIT
---

# Visual Grounding (OculiX 4.0)

Parent router: [chaos-control-playbooks](../../SKILL.md).

## Workflow

1. Follow the 3-tier grounding cascade: semantic accessibility tree first (`ui.tree` / `browser.dom`), OCR/text second, OculiX visual template matching third.
2. Normalize coordinates across HiDPI/display scale factors before sending pointer events (`ui.tap`, `ui.drag`).
3. Use `guide.annotate` / `guide.clear` only when visual diagnostics are requested, and clean overlays afterward.
4. Treat repeated grounding misses as drift findings (`unexpected_findings[]`) rather than blind coordinate retries.
