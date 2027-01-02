---
name: cross-surface-brand-parity
description: Use when auditing DTCG alias cycles and OKLCH delta_e_ok (max 0.02) brand parity across website and dashboard surfaces.
license: MIT
---

# Cross-Surface Brand Parity

Module: `../../scripts/dashboard_triad_governor.py`.

- `audit_cross_surface_brand_parity(website_tokens, dashboard_tokens, surface_family)`: flags circular `{alias}` references, OKLCH `delta_e_ok > 0.02`, legacy Sapphire on `chaos` surfaces, and enforces `#FFFFFF` wordmark plate height `>= 1.0h` on `automatest`.
