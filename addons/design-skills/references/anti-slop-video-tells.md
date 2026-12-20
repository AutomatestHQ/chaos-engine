# Anti-Slop Video & UI Tells

Machine-checkable rubric for Judge 2/3 blind comparisons ([D20](delivery-qc.md), [D22](launch-video.md)). Zero source lines copied from external references.

| Tell ID | Pattern | Gate / Fix |
| --- | --- | --- |
| `SLOP-01` | Partial-glyph wordmark reveal spelling unintended substrings | Reveal whole wordmark/words or clip-mask symmetrically; never reveal letter-by-letter across Arabic RTL (`bidiRuns` firewall). |
| `SLOP-02` | Loud SFX transient landing on dead-still frame | Align SFX peak to motion onset/cut within 2 frames; no hits on static holds. |
| `SLOP-03` | End card missing product identity / SHA-verified logo | Require official logo from `brand/MANIFEST.json` + product name + URL/CTA. |
| `SLOP-04` | Stock blue/purple gradient default surface | Use brand tokens in OKLab/OKLCH with `#08090C`–`#141820` shadow floor and `<= 10%` accent coverage. |
| `SLOP-05` | Uppercase monospace eyebrow badges on every slide | Reserve mono for real code/metrics/CLI tokens; drop decorative pill badges. |
| `SLOP-06` | `01 / 02 / 03` decorative section counters | Use numbers only for real ordered steps or chapter indexes cited in narration. |
| `SLOP-07` | Simultaneous un-staggered pop-ins | Stagger related items using power-law offset `i^0.82` (3–6 frames base at 30 fps). |
| `SLOP-08` | Synthetic/stand-in brand logo or `(2,2,1)` unspecified color tags | Non-downgradeable `HB*` hard ban; verify official SHA-256 logo and dual `nclx`/`trace_headers` Rec.709. |
