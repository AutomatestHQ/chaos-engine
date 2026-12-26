---
name: diagram-studio
description: Use when compiling Diagram-IR specs, validating standalone SVG/HTML diagrams across 9 AST geometric gates, round-tripping offline Shift+E .patch.json layout tweaks, or running immutable-baseline architecture drift checks.
license: MIT
---

# Diagram Studio & Immutable Drift Gate (`+0 B` L1)

Opt-in pure-stdlib diagram validation, orthogonal grid routing, bidirectional `.patch.json` compiler, and atomic `<stem>.finalize.json` receipt writer.

## Entrypoints

- Validate standalone HTML/SVG artifact & emit atomic receipt:
  `python3 addons/diagram-studio/scripts/diagram_studio_ctl.py check-html <artifact.html> --profile showcase --finalize-out <stem>.finalize.json`
- Apply offline Direct-Edit `<diagram>.patch.json` delta back into canonical Diagram-IR JSON:
  `python3 addons/diagram-studio/scripts/diagram_studio_ctl.py apply-patch <spec.json> <diagram.patch.json> --out <spec.updated.json>`
- Compare run findings against immutable baseline (`exit 2` on invalid severity enum or new drift):
  `python3 addons/diagram-studio/scripts/diagram_studio_ctl.py check-drift <findings.baseline.json> <findings.run.json> --fail-on high`

## Enforced Clean-Room Firewalls

1. **Zero `CC-BY-NC-SA-4.0` Assets**: Rejects non-commercial brand marks (including the `Vue.js` exception in `simple-icons`) and remote SVG/URL icon fetches.
2. **Zero Outbound Telemetry**: Blocks `archify.si` manifest polling (`delivery-update`) and remote `npx -y skills@latest` prompt installers.
3. **AST-Only SVG Extraction**: Uses `html.parser` + `xml.etree.ElementTree` depth tracking so nested `<svg>` inside `<foreignObject>` and `<svg>` literals inside `<script>`/`<style>` never truncate or spoof root checks.
4. **7 Movable vs. 3 Labels-Only Types**: Locks `dx`/`dy` geometry on `sequence`, `timeline`, and `waterfall` while permitting 8px-snapped `dx`/`dy` deltas on `architecture`, `workflow`, `dataflow`, `lifecycle`, `erd`, `class`, and `tree`.
