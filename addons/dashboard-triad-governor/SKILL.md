---
name: dashboard-triad-governor
description: Use when governing 3D globe dashboards, DTCG/OKLCH brand parity, watermark/SPDX firewalls, or 4-gate pre-live deploy checks (+0 B L1).
license: MIT
---

# Dashboard Triad Governor (UDB-CE-E1)

Opt-in pure Python stdlib governance addon (`+0 B` always-loaded L1 growth).

- [spatial-3d-dashboard-library](skills/spatial-3d-dashboard-library/SKILL.md): Spherical bar projection, WebGL context-restore, zero-CLS glass, and WCAG fallback.
- [cross-surface-brand-parity](skills/cross-surface-brand-parity/SKILL.md): DTCG `$value` alias cycle detection and OKLCH `delta_e_ok <= 0.02` parity auditing.
- [prelive-deploy-and-source-gate](skills/prelive-deploy-and-source-gate/SKILL.md): Steganographic watermark/SPDX firewall and 4-gate pre-live deploy auditor.
- Script: `scripts/dashboard_triad_governor.py` (#1600).
- CLI: `python3 addons/dashboard-triad-governor/scripts/dashboard_triad_governor.py --check <firewall|globe|parity|deploy> <json>`
