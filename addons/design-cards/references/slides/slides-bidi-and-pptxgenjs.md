# Slides: Native RTL & pptxgenjs Rules (S03–S04)

Consolidated reference for editable Arabic/bilingual PPTX (`S03`) and code-generated decks (`S04`). Companion to [deck system](deck-system.md) and [C12 training decks](../craft/training-decks.md).

## S03 PPTX native RTL

### Use when
An Arabic or bilingual deck is built or repaired as editable PPTX. Companion to [C12 training decks](../craft/training-decks.md) and [deck system](deck-system.md). Scope note: [L02](../lessons/index.md#mixed-script-captions) LRI/PDI isolates are for burned captions and HTML only, never PPTX.

### Rules
1. **No Unicode bidi controls in PPTX text** (LRI/PDI, RLI, LRE/RLE/PDF, LRM, RLM, ALM). Use native direction instead: `<a:pPr rtl="1">` on every Arabic paragraph, `<a:bodyPr rtlCol="1">` on its text body, explicit right alignment, run language `ar-SA`, and the complex-script font slot (`<a:cs>`) when a typeface is set.
2. **One base direction per paragraph.** URLs, code, long English and citations go in separate LTR text boxes.
3. **Native bullets only:** no typed `•` at a paragraph start. Tables: RTL cell paragraphs; mirror column order only when the semantic reading order is Arabic.
4. **Renderer authority:** LibreOffice and preview renderers are not the authority for Arabic order. Report Structural, Layout, PowerPoint visual, Google Slides compatibility and Font portability as separate PASS or NOT RUN lines.

### Verify
- [ ] `design_qc.py pptxbidi deck.pptx` passes (no bidi controls, every Arabic paragraph `rtl="1"`, no typed bullets; missing `lang="ar-*"` warns).
- [ ] The five report lines are present, each PASS or NOT RUN.

### Sources
- Rules only, re-expressed; its repair script is never fetched or run: [sultanalsafran/agent-skills arabic-presentations](https://github.com/sultanalsafran/agent-skills/tree/fc05be36316e5e5ea2ee0b5ec51519b411d54665/arabic-presentations) @ `fc05be36316e5e5ea2ee0b5ec51519b411d54665` (MIT).

---

## S04 pptxgenjs gotchas and notes

### Use when
A deck is generated in code or a template is filled. Companion to [deck system](deck-system.md) and [S03 native RTL](#s03-pptx-native-rtl).

### Rules
1. **Set the layout first** (16:9 = 10 × 5.625 in); coordinates are not clamped, so check every shape is on the canvas.
2. **Hex without `#`, never 8-digit;** never reuse an options object across calls; shadow offset 0 or more.
3. **`bullet: true`,** never a typed `•`; `margin: 0` when aligning text to shapes; notes via `addNotes`, never a text box.
4. **Template slots are not source items:** delete the whole unused group, then check for orphans.
5. **Palette dominance:** 60-70% one colour, 1-2 support colours, 1 accent.
6. **Speaker notes:** 150-300 words a slide, spoken register, bold cue words.

### Verify
- [ ] `design_qc.py pptxlint build.js` and `design_qc.py pptxlint deck.pptx` (hex, bullets, shadow offset, off-canvas shapes)
- [ ] Opened in PowerPoint or Google Slides; no repair prompt.

### Sources
- anthropics/skills pptx @ `dbd4588f9e1033efb41dad4bef2f7947c8993d44`: proprietary terms, so rules are re-stated in our words; no text or code copied.
- [lewislulu/html-ppt-skill](https://github.com/lewislulu/html-ppt-skill/tree/fd1629067909ff55b36b905476de4e5f26062a1f) @ `fd1629067909ff55b36b905476de4e5f26062a1f` (MIT, inspiration; scripts not run).
