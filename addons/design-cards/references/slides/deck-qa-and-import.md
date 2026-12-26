---
name: deck-qa-and-import
description: Use when importing deck assets, writing measurable deck QC criteria, or running multi-round deck review/re-upload checks (S02, S05, S06).
---

# Deck assets, measurable QC & round-trip review (S02, S05, S06)

Consolidated slide-deck card. Companion to [C12 training decks](../craft/training-decks.md) and [deck system](deck-system.md).

## S02 Deck assets and import

### Palette from the logo

Token format and contrast checks: [brand system](../brand-system.md).
- Measure logo colours by pixel count or k-means, never by eye; map them to roles: primary, signal/negative, neutral dark, neutral light.
- Add only what roles need: ink text (~#1F2328), muted caption grey (>= 4.5:1 on white), a dark surface (a primary shade) for code and dividers, light tints, a checkpoint accent with a dark-surface variant.
- Compute WCAG contrast for every allowed text/background pair; publish an allowed and a banned list. Dimmed text is never lighter than muted.
- Simulate colour-vision deficiency on chart colours; colour is never the only signal (pair it with a word or icon).
- Map roles to theme slots; if hidden originals depend on old theme fonts, set fonts explicitly on every visible run and QC for legacy font runs.

### Proof mocks & font pairing

- Author title, body, code panel and big stat slides as HTML at the canvas size with the real font files and logo, render headless at device scale 2, and review each at full size and as a contact sheet until all pass a glance test.
- Hosted fonts only (for Google Slides, check Font > More fonts); at most 2 families plus 1 mono.
- Display face echoes the logo's letterform class; text face is a humanist sans that holds at 18-22 pt; mono has a tall x-height and clear 0/O, 1/l.
- Another script gets a companion family and its own paragraph direction. Use only glyphs the fonts cover, verified in the platform's PDF export.

### Icons, images, humour

- One outline icon set (open licence) at one stroke width, one colour. Symbols are icons, not glyphs: check, x and warning marks become icons at cap height, coloured by role, next to their word.
- Arrow glyphs are missing from many hosted fonts: check the cmap (fontTools `getBestCmap()`), set a fallback face for that glyph only, confirm in a real upload; diagrams use native arrow shapes.
- Images only for photos, logos, memes and screenshots, each with alt text.
- Logo walls: uniform grid, one optical height, equal-area sizing (`w = sqrt(A*aspect)`, `h = sqrt(A/aspect)`), padding trimmed.
- Photos on dark slides: a cut-out bleeding off the edge or a full-bleed panel with a gradient melt; never a light rectangle.
- Screenshots show today's tool and carry a version or date caption.
- Legacy decorations stay on kept slides and go on rebuilt ones.
- At most one designed humour aside per slide, never at a learner's expense.

### pptx to Google Slides traps

- Title placeholders import centred unless every placeholder sets `align`.
- `bullet:true` runs leave a default-font bullet glyph: use paragraph spacing or set the bullet font.
- Give each tracker label its own placeholder (spaced labels drift).
- Run the office validator with `--repair` before upload.

---

## S05 Deck QC, measurable

Field rules from a nine-deck polish loop (212 slides, three review rounds).

### Criteria that worked

1. **One standard table, in points, with a tolerance** for grid, margins, claim size and y, note and reference y, footer, wordmark, divider geometry. Every row is an analyzer code or a named manual check; "looks aligned" is never acceptance. Each requirement gets an ID.
2. **Zero rows**: acceptance is zero rows for the listed codes on a fresh export of every deck, plus signed manual checks by the implementer and an independent reviewer. The implementer's own tool output is not evidence.
3. **Measure rendered text, not boxes.** Source geometry (python-pptx) states intent; rendered spans from the PDF (PyMuPDF bbox) are truth for overflow, wraps, padding and gaps. Use both.
4. **Spacing contracts**: padding inside containers on rendered text (example: L/R >= 12, T/B >= 7), content to note/reference gap, text to image gap >= 6, opposite sides within +-2. Chips and pills get their own smaller numbers; say so in the table. State the trio as rows: gap >= 6, padding >= 12, and the note and reference clearances.
5. **Cross-deck sameness**: the same component renders the same pixels in every deck. Diff a reference crop of one deck against every instance (art region diff = 0.00 %). Divider art is one shared slide-level construction, not layout-driven art that drifts across decks.
6. **Type floors**: minimum sizes, at most N sizes per slide, no mid-word breaks, no orphan word, code lines never soft-wrap (rendered line count equals paragraph count). Soft-wrap fixes use an explicit newline plus hanging indent; mid-token breaks: widen or regrid before rewording (teaching meaning unchanged). If it does not fit, restructure; never shrink below the floor.
7. **Connectors**: glued at both ends, one width, colour and head, no tiny final leg, no diagonals unless they are glued straight spokes. If an elbow cannot be made clean and the steps are already ordered, remove the arrow.
8. **Waivers** are written per slide in the brief and in the review file, so they are not rediscovered every round. Never invent a closer CTA, claim or line absent from the approved base just to clear a detector; leave the waiver written.

### Pixel-only bugs

- **Ghost layout art**: a leftover panel or second copy of an image absent from the slide's shape tree. Test a band that must be blank and diff the art region against a reference. Quiz and cream-header slides use a single-panel content layout; a multi-panel leftover leaves a ghost band visible only as pixels.
- **Text touching a picture**: descenders a point or two from a screenshot is not a text-in-container fault, so the padding check is silent. Gate the text-box bottom to picture top gap (>= 6 pt) and zoom every picture card at 200-300 dpi.
- **Layout switches and re-imports** can change other things. Pixel-diff against the previous round to prove only the intended slides moved.
- **Emoji and mixed-script runs, rotated text, RTL**: analyzers over-report (orphan titles, "overflowing" rotated labels, Arabic overlaps). Check each finding against geometry before calling it real; record each filter.
- **Hanging indents and manual breaks** survive a round-trip only when explicit; compare text frames, not only pixels.

### Padding regressions & tool gaps

- Change one gap, then recompute every gap in the chain in one table (title, description, image, caption, pill, card edge, note, reference).
- Container height is the sum of padding, element heights and gaps. If it does not sum, change the container, not one element.
- Keep image aspect (display versus source, crops included). When space is short, shrink the image or caption before the type or the padding. Verify on rendered ink, descenders included, not font-box bottoms.
- Detectors that read layout names miss slides on a blank layout; identify components by shape signature or pixels. Swap width and height for 90/270 degrees before judging legs. "Unglued" must read connection attributes, not geometry; a false positive is a tool bug: fix it, rerun everything, note it. Every manual find becomes a detector or a backlog item.

### Checks

- `design_qc.py cxnglue deck.pptx [--min-leg 10] [--min-length PT] [--min-straight PT]`: glued at both ends; every elbow leg (from ext and adj*, rot/flips ignored) >= 10 pt; `--min-length` (e.g. 36) is an opt-in floor on the elbow final leg, straights opt-in. Waiver: accepted short finals and 23-34 pt straight spokes pass the defaults.
- Arrow colour, width and head are a whitelist of spec tokens (example: one neutral grey token); any other value fails.
- `design_qc.py deckgap measured.json [--pad l,r,t,b] [--sym PT]`: padding, gaps and gap chains over measured boxes; prints the whole gap table.
- `design_qc.py slidediff round1/ round2/ [--expect s12 ...]`: per-slide PNG diff (summed RGB > 30 on > 0.02 % of pixels); an unexpected change or an expected one that did not land fails.

---

## S06 Deck round-trip and review

Multi-agent loop and sign-off rules live in harness reference `multi-agent-pdca.md`.

### Re-upload and export risks

- A re-upload can change deck IDs, which breaks every link and id file. Keep an ids file with one entry per round (`replaced_<round>`) and confirm the folder lists exactly the expected files.
- After every re-upload check: native slide type, slide count, speaker notes (text diff per slide against the previous export), hyperlinks (count and target per slide), fonts (PDF embedded fonts and pptx typefaces; on a polish, every visible run carries explicit typeface, size and colour copied from the base render), text frames, folder contents, "Next:" and breadcrumb strings. `design_qc.py pptxparity new.pptx --before old.pptx` covers notes, body text, links, typefaces, slide count and the size cap.
- **Export size cap**: the tool's pptx export has a cap (10 MB). Track size per round, keep headroom (default 5 %), compress before adding images.
- **Race with the implementer**: compare the file's modified time with your export time and re-list before signing; if newer, re-export from the cloud copy, never from a cached file.
- Upload with an explicit target mimeType (`application/vnd.google-apps.presentation`) or the file stays a pptx.
- **API edit traps**: moving a line by API detaches or diagonalises the connector; delete and redraw it glued. Images cannot be resized by API; re-insert at size. A slide re-import gives new slide and object IDs: re-resolve every ID, re-check notes and links on that slide.
- **Renumbering** (quiz 17 -> 18) touches footers and numbers only, never body text; `pptxparity` diffs body text (footer and slide-number fields ignored) and matches slides by content when counts differ.
- Prefer editing in place (same ID, partial slide re-import) over a full re-upload; the changelog names exactly which slides changed. When the API can move but not resize, import fixed slides into the same deck ID from a named helper, delete old pages, re-check notes and links on the new object IDs, then trash the helper.

### Review process, long reviews & resume

- Keep roles separate; the reviewer is read-only on the shared folder. A reject is deck, slide, issue (measured), expected (measured).
- Review the delta each round (`design_qc.py slidediff` against previous round) and read changed slides at full size. Round N+1 patches the exact round-N final build. Verify the implementer's changelog with data ([S05](#s05-deck-qc-measurable)).
- Review artefacts carry no client names, learner records or prices. Commit explicit paths only (no `git add -A`, no caches).
- Persist long reviews as files (ids file, changelog, progress file, per-round folders, committed analyzer scripts). Number each step in a README and make it idempotent; on resume re-check modified times, folder listing, branch, and HEAD.
- Decode large tool results through a script saved to disk; copy each PNG to a unique per-pass path before judging (avoiding absolute-path viewer caches); tag intermediate helpers with a work/round tag and trash after finalize.
