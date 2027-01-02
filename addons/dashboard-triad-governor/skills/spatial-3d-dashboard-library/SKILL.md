---
name: spatial-3d-dashboard-library
description: Use when validating 3D globe spherical bar projection, WebGL context-restore, zero-CLS glass, and WCAG fallback specs.
license: MIT
---

# Spatial 3D Dashboard Library

Module: `../../scripts/dashboard_triad_governor.py`.

- `project_spherical_bar(lat, lng, radius, alt=0.0)`: clean-room spherical-to-Cartesian column projection (`phi=(90-lat)*pi/180`, `theta=(90-lng)*pi/180`, `r=R*(1+alt)`).
- `evaluate_3d_globe_and_glass_spec(spec)`: verifies `webgl_context_restore`, `scroll_offset_raycast`, `procedural_land_dots`, `sr_only_table`, `reduced_motion_freeze`, bans `per_frame_head_css`, and enforces `cls == 0.0`.
