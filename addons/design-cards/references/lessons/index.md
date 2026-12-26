# Lesson cards (talk video, captions, release, hosted CMS)

Field lessons from talk Shorts, visual/media pipeline retros, and hosted-CMS embeds. These are rules
with checks, not taste. Load the matching D-card or craft card first, then
one lesson card.

| Card | Use when |
| --- | --- |
| [L01 hook speech match](#hook-speech-match) | a hook card or title card sits over speech |
| [L02 mixed-script captions](#mixed-script-captions) | captions or labels mix RTL (Arabic) and Latin |
| [L03 talk edit and layers](#talk-edit-and-layers) | tightening a talking-head edit, crossfading overlays |
| [L04 signed-output release](#signed-output-release) | a pipeline change could alter already approved renders |
| [L05 cross-surface takeaways](#cross-surface-takeaways) | one technique must carry across Shorts, long video, decks and web |
| [L06 caption and video QC](#caption-video-qc) | splice joins, frame sampling, fade tails, ASR hallucinations |
| [L07 Arabic text and mirroring](#arabic-rtl-type-mirroring) | Arabic text on any surface; mirroring layout, icons and arrows for RTL |
| [L08 visual-first approach](#visual-first-approach) | choosing or iterating a visual/media approach before multi-pass; visual gate before metrics |
| [L09 privacy names gate](#privacy-names-gate) | captions/ASR personal names + vocatives; mute notes alone never PASS |
| [L10 end-card band concat](#endcard-band-concat) | burn overlay bands on content only; gate live end card vs clean plate |
| [L11 title punct by script](#title-punct-by-script) | metadata title/desc question marks: Latin `?` vs Arabic `؟` |
| [L12 question-mark baseline](#qmark-baseline) | mixed-font trailing `?`/`؟` shares body baseline (`anchor=ls`) |
| [L13 perceptual acceptance](#perceptual-acceptance) | accepting a visual/media package; metric floors; reviewer must view output vs real reference |
| [L14 band coverage gate](#band-coverage-gate) | burned band must cover source on-screen text every content frame |
| [L15 mute span gate](#mute-span-gate) | hard mute ≤2s/span and ≤10% content; cue >2s → contiguous cut; else recut |
| [L16 end-card filter_complex](#endcard-filter-complex) | concat via filter_complex; seek by video-stream duration; pix_fmt |
| [L17 caption micro-gap snap](#caption-micro-gap-snap) | snap sub-~80ms cue gaps after cuts |
| [L18 ASR names in run_gates](#asr-names-run-gates) | wire privacy/ASR scan into run_gates; fail-closed if words missing |
| [L19 hard-cut coherence](#hard-cut-coherence) | each join one thought; prefer contiguous alternate over bad cut |
| [L20 avatar voice first](#avatar-voice-first) | voice is first dealbreaker; I2V still ≠ voice-matched avatar |
| [L21 viral pacing FLAG](#viral-pacing-flag) | late punchline on viral → FLAG (advisory), never FAIL |
| [L22 ear-lock type templates](#earlock-type-templates) | ear-lock title; viral vs qa G16 line-1 prefixes |
| [L23 hosted-CMS no-dup chrome](#hosted-cms-no-dup-chrome) | embed under site chrome; sticky header offset on first section |
| [L24 hosted-CMS assets](#hosted-cms-assets) | relative assets → https or data after CSP probe |
| [L25 CMS owns meta](#hosted-cms-owns-meta) | no og/twitter/html lang in Code-block paste |
| [L26 hostile CMS resets](#hostile-cms-resets) | hostile CSS + heading luminance + squircle tile |
| [L27 full-width embed](#full-width-embed) | Span content grid + phone gutter parity |
| [L28 live-verify CMS embed](#live-verify-cms-embed) | headless public URL matrix @360/390/430/1440 |
| [L29 plan-first multi-axis](#plan-first-multi-axis) | plan+accept before multi-axis visual build |
| [L30 explainer embed length](#explainer-embed-length) | sibling Watch explainers ~60–100 s parity |
| [L31 paste then re-verify](#paste-then-reverify) | artifact paste + immediate livecms |
| [L32 Arabic tech code-switch](#arabic-tech-codeswitch) | EN tech terms in Arabic UI; no و next to bdi Latin in headings |
| [L33 LESS Custom CSS grid/calc](#less-css-grid-calc) | longhand grid + escaped calc under LESS 1.3.3 |
| [L34 Paste robots noindex](#paste-robots-noindex) | no robots noindex/nofollow or X-Robots-Tag in Code-block paste |
| [L35 Video caption handoff](#video-caption-handoff) | human captions, script filter, speech cue gap, TP/fps/VFX/onset |
| [L36 CMS paste fragment only](#cms-paste-fragment-only) | Code-block paste = fragment; dir/lang + CSS on wrapper; header Δ≤1px vs `/` |
| [L37 CMS paste no HTML comments](#cms-paste-no-html-comments) | no `<!--` in paste; ops notes leak live |
| [L38 Caption phonetic + mute gate](#caption-phonetic-mute-gate) | Arabic phonetic tech dumps + Egyptian allowlist; mute must be silent; no burned [muted] |
| [L39 Video sign-off viewer frames](#video-signoff-viewer-frames) | full-frame SIGN; bidisolate/captionlayers/asscapfit/nonviewertext |
| [L44 Caption min-cue + independent sync](#caption-min-cue-independent-sync) | cue <0.8s fail unless merged; capsync vs independent ASR/FA onsets |
| [L45 Delete-check refusal final](#delete-check-refusal-final) | delete-check refusal is final; no raw-rm bypass; session-manifest self-delete |

| [L65 motion-graphics gate](#motion-graphics-gate) | kinetic MG; ASR path provenance; sequential match |
| [L66 web UI gate](#web-ui-gate) | live web publish bidi/WCAG/390+1440 |
| [L70 orchestrator pre-publish](#orchestrator-pre-publish) | Orchestrator PASS before live publish |
| [L71 avatar likeness ref](#avatar-likeness-ref-conditioned) | reference-conditioned; glasses+age |
| [L72 design fix-loop](#design-fix-loop-localized) | after cap-2 localize, no full regen |
| [L74 gate proven red](#gate-proven-red) | FAIL known-bad fixture first |
| [L75 no probe live](#no-probe-live) | write probes on scratch only |
| [L76 preview real width](#preview-at-real-width) | Orchestrator PASS at real container width |
| [L78 review-scratch cleanup](#review-scratch-cleanup) | reviewer scratch via archive/detached pushed sha |
| [L79 CMS block identity](#cms-block-identity) | CMS block readback before paste/save |
| [L81 no self-clock](#no-self-clock) | no self-clock caption onset; audio-only |
| [L82 memory dump own shard](#memory-dump-own-shard) | count_ok vs own shard; transcript required; CLI |
| [L83 install download retry](#install-download-retry) | SSL EOF / GnuTLS retry + local-clone fallback |

External resources and verdicts: [design resources](../../../design-qc/references/research/design-resources-2026-10.md).
Avatar QC not listed above (frozen-tail, wardrobe, likeness): [lesson index extension](#index-extension). Load one row.

# Lesson card text

One file. Each card keeps its rules. Anchors match the old filenames.

<a id="arabic-rtl-type-mirroring"></a>

# L07 Arabic text and mirroring

## Use when

Arabic text is set on a page, slide, still or video, or a layout is
mirrored for RTL. Extends [L02](#mixed-script-captions) and
[W06](../web-craft/web-tokens-type-a11y.md#w06-measured-web-type).

## Rules

1. **Letter-spacing stays normal on Arabic:** tracking breaks the letter
   joins. No uppercase-style tracking, no negative tracking on headings.
2. **Size** one step above the Latin text beside it.
3. **Mirror the visual result, not the code:** use logical properties
   (`margin-inline`, `inset-inline`) so the layout follows `dir`.
4. **Directional icons follow reading direction:** back and next arrows,
   progress chevrons and sliders flip; logos, media play icons and
   clocks do not.
5. **No italic on Arabic;** load an explicit Arabic font stack with the
   weights used (400 and 700 at least).
6. **No article on a Latin word (web and UI copy):** never put الـ, بالـ
   or للـ straight before a Latin word; rephrase. Burned captions keep
   the [L02](#mixed-script-captions) form «الـ X» (tatweel, then a space, then the isolated Latin
   run); only an article glued to the Latin letters fails there. A floating ? or ، means a Latin token
   straddles the line: isolate it (captions and HTML, [L02](#mixed-script-captions)).
7. **Line-height:** display 1.3 or more, body 1.5-1.7; on 1080 px social
   stills body 36-40 px or more, display weight 600-800.
8. **No `direction: ltr` ancestor** leaking into an Arabic block.
9. **Microcopy:** errors say what happened and how to fix it; one numeral
   and time format throughout (ص/م).
10. **Sentinel first:** before fixing rows, set one full-width Arabic
   sentence and confirm it reads right to left end to end.

## Verify

- [ ] `design_qc.py arabiccss <path>` (italic, line-height, ltr blocks)
      and `design_qc.py alprefix <copy>` pass.
- [ ] `design_qc.py artrack <path>` passes (no letter-spacing on Arabic
      selectors, inline styles or text specs).
- [ ] The sentinel line renders right to left; arrows point the reading way.
- [ ] Rendered frames show joined letters, no tofu.

<a id="arabic-tech-codeswitch"></a>

# L32 Arabic tech copy: code-switch, not Fusha

## Use when

Arabic UI, landing or product copy for a developer audience mixes English
tech terms. Extends [L02](#mixed-script-captions) (isolates) and
[L07](#arabic-rtl-type-mirroring) (Arabic type) for **headings and card
titles**, not only burned captions.

## Rules

1. **Prefer the English tech phrase the audience already says** in card
   titles and section heads (`Fluent API`, `Evidence first`, `Quick start`).
   Pure formal Fusha for those labels reads stiff; Arabic only when no
   common English label exists.
2. **Bodies stay spoken Arabic** (short, dialect-friendly). Keep every
   Latin tech token inside `<bdi lang="en">…</bdi>` (or LRI…PDI in
   captions).
3. **No bare Arabic `و` next to a `<bdi>` Latin island in headings or card
   titles.** Use Arabic comma `،` between Latin items, or one island that
   already contains `and` (`Selenium and Appium`). Bare `و` between two
   Latin `<bdi>` runs flips under RTL.
4. **Hero Latin titles stay Latin** when the product already ships that
   line in English.

## Verify

- [ ] Card titles use the English tech phrase where the audience says it;
      bodies keep Latin terms in `<bdi>`.
- [ ] `design_qc.py bidiwao <path>` passes on headings and card titles
      (fails on `و` adjacent to `<bdi>` Latin; `،` or one island passes).
- [ ] A bad `<h3>…و <bdi>…` fixture fails; the same pattern only in a body
      `<p>` does not fail the default heading scope.

## Why

Developer readers already code-switch. Translating every label into formal
Fusha hides the terms they search and say. Separately, `و` between Latin
`<bdi>` islands in a heading reorders under `dir=rtl` and looks like a
glyph bug; `،` (or one island) keeps the list readable.

<a id="asr-names-run-gates"></a>

# L18 ASR names in run_gates

## Use when

A per-unit `run_gates` (or equivalent suite) finishes a talk Short and
must not skip privacy/amount scans. Extends
[L09](#privacy-names-gate).

## Rules

1. **Wire the scan into the suite.** `privacynames` / ASR words scan is a
   required gate in `run_gates`, not an optional follow-up. Write
   `gate-asr-names-*.json` (or CE report) every run.
2. **Fail closed when words are missing.** If the suite expects ASR
   words and `words.json` is absent or empty, status is **fail**, not
   skip/pass. Missing input ≠ clean.
3. **Mute notes never replace the scan.** Even when mutes are listed,
   residual caption/ASR tokens still fail ([L09](#privacy-names-gate)).
4. **Project denylist stays out of CE.** Pass `--name` / amount patterns
   from the project; CE ships the scanner only.

## Verify

- [ ] `design_qc.py privacynames --words w.json --name فلان --require-words`
      fails when `w.json` is missing; fails on residual vocative hits;
      passes after redaction.
- [ ] Unit `run_gates` receipt lists `asr-names` / `privacynames` with
      status pass|fail (never absent on a Ready unit).

## Why

An optional privacy gate is skipped under time pressure. Fail-closed
wiring makes a missing words file a red suite, not a silent ship.

<a id="avatar-frozen-tail"></a>

# L47 Avatar frozen-tail frame-diff

## Use when

Signing off avatar / talking-head renders where the face can freeze after
speech. Extends [L06](#caption-video-qc) and [L20](#avatar-voice-first).

## Rules

1. **Last 2 s must move.** Frame-diff the final 2 seconds; a static stretch
   longer than the gate max fails.
2. **After speech must move or be trimmed.** Any span after speech ends is
   checked the same way. Remediation: trim to speech end plus a short natural
   tail — do not leave a frozen hold.
3. Gate: `frozentail` (`--tail 2`, optional `--speech-end`; default speech end
   from audio RMS).

## Verify

- [ ] A clip whose last 2 s are a still frame fails `frozentail`.
- [ ] A clip with motion through the tail and no post-speech hold passes.
- [ ] Post-speech frozen hold fails even when the pre-speech body moves.

## Why

Frozen avatar tails read as a render glitch. Hash-only or loudness-only SIGN
misses them; frame-diff on the tail and post-speech window catches them.

<a id="avatar-likeness-ref-conditioned"></a>

# L71 AVATAR-LIKENESS

See the ChaosEngine core reference for this lesson id. Design reviewers must list
the gate on briefs when the surface applies.

<a id="avatar-likeness-voice-gate"></a>

# L56 Digital-human likeness + voice acceptance

## Use when

A digital-human, avatar, or talking-head render claims to match a real
**subject / presenter** (face and voice). Extends [L13](#perceptual-acceptance),
[L20](#avatar-voice-first), [L39](#video-signoff-viewer-frames), and
[L48](#avatar-wardrobe-gate).

## Rules

1. **Fresh independent reviewer.** The builder (or anyone who generated or
   tuned the shot) cannot own the acceptance. A new reviewer who has not
   worked the render loop runs the check.
2. **Blind likeness side-by-side.** Before reading metrics or prior notes, the
   reviewer compares the render to **real reference photos and/or video** of
   the subject in a blind side-by-side. Identity drift, wrong face, or "not
   the subject" is a hard FAIL.
3. **Blind voice vs real reference audio.** Separately, compare the render
   audio to **real reference audio** of the subject (same script window when
   available). Wrong timbre, identity, or language rhythm is a hard FAIL —
   voice stays the first dealbreaker ([L20](#avatar-voice-first)).
4. **Real-source provenance (L60).** Every likeness and voice ref is an object with `kind` in `{real_photo, yt_frame, real_audio}`, `sha256`, and `source_url` or `source_path`. `kind` in `{ai_still, ai_speech, prior_generation}` is a hard FAIL. String-only refs (no provenance) FAIL. AI→AI oracles are banned.
5. **Any doubt = FAIL.** Hesitation, "close enough", or unresolved disagreement
   fails. Only an unambiguous pass on **both** axes may proceed.
6. **No sign-off without both.** A SIGN that skips likeness, skips voice, or
   records only one axis is void. Gate: `design_qc.py likenessvoice` with a
   required observations JSON (independent + blind + likeness + voice).
7. **Personal names stay out of repo text.** Cards, gates, and receipts say
   "the subject" / "the presenter", never a personal name.

## Verify

- [ ] `design_qc.py likenessvoice out.mp4` without `--observations` fails
      (`missing-observations`).
- [ ] Observations missing `independent_reviewer: true`, `blind: true`,
      likeness refs, or voice refs → FAIL.
- [ ] `verdict` of `doubt` or `fail` on either axis → FAIL; both `pass` with
      side-by-side refs → PASS.
- [ ] AI-kind or string-only refs → FAIL (`*-banned-kind` / `*-missing-provenance`).
- [ ] Real provenance (`kind` + `sha256` + source) required for PASS.
- [ ] L39 done-checklist includes the likeness + voice block; a SIGN without
      both receipts is void.

## Why

A orchestrator-style sign-off that skipped blind likeness and voice accepted a shot
that was not the subject's face and not the subject's voice. Metric-green and
wardrobe-green packages still fail identity. Blind dual-axis acceptance by a
fresh reviewer is the only ship bit.

<a id="avatar-voice-first"></a>

# L20 Avatar voice first

## Use when

Picking or reviewing a digital presenter / avatar path, especially
image-to-video (I2V) from a still, vs a voice-matched talking avatar.

## Rules

1. **Voice is the first dealbreaker.** If the voice is wrong (wrong
   identity, wrong timbre, wrong language rhythm), the package fails
   before lip-sync or face metrics are debated.
2. **I2V from a still lacks voice identity.** Animating a still
   (image-to-video) moves the face; it does **not** supply a
   voice-matched identity. Do not treat I2V motion as a replacement for
   a voice-matched avatar or real presenter audio.
3. **Match voice, then motion.** Lock voice (real take, approved TTS
   clone with licence, or recorded VO) and only then judge mouth/face
   motion against that audio.
4. **Perceptual glance still wins.** Voice-first does not waive
   [L13](#perceptual-acceptance): human A/B vs real reference remains
   required; metrics stay floors.

## Verify

- [ ] Approach note states the voice source and identity check before
      I2V or lip-sync tooling is chosen.
- [ ] A package with green face/motion metrics and mismatched voice is
      recorded as FAIL on voice, not "residual notes."
- [ ] I2V-only pitches are rejected when the brief requires a
      voice-matched presenter.

## Why

Viewers forgive mild lip error on a familiar voice; they reject a
correct-looking face with the wrong voice immediately. I2V solves motion,
not identity-in-audio.

<a id="avatar-wardrobe-gate"></a>

# L48 Avatar wardrobe gate

## Use when

An avatar / I2V / talking-head render claims a locked wardrobe (garment, sleeve,
buttons, colour). Extends [L20](#avatar-voice-first).

## Rules

1. **Check the REF IMAGE first.** Veo and similar copy the reference; if the
   ref is wrong, every frame is wrong. Gate fails closed when the ref is
   missing or disagrees with the signed wardrobe spec.
2. **Crop the collar / placket** for inspection; a wide face crop alone is not
   enough.
3. **Per-button check (digital-human / avatar).** Spec `buttons` is an ordered list
   of `{id, closed}` (or equivalent). Each sample must record the same list; a
   single aggregate `buttons_closed` count alone is not enough when `buttons` is
   present. Locked presenter wardrobe = navy half-sleeve polo, each button properly
   closed, friendly presenter — unless the signed script says otherwise.
4. **Sample every 0.5 s** across the speech window (and any held tail). A single
   hero frame is not enough. **0 observations = FAIL** (never pass without
   collar/button samples).
5. Gate: `design_qc.py wardrobe` with `--ref`, `--spec`, `--observations`, and the
   render. `--observations` is required.

## Verify

- [ ] `design_qc.py wardrobe out.mp4 --ref ref.png --spec wardrobe.json` without
      `--observations` fails (`missing-observations` / argparse required).
- [ ] With `--observations`, fails when ref is missing, aggregate button count
      drifts, **any per-button row disagrees**, sample interval >0.5 s, or the
      observations list is empty.
- [ ] Pass attaches collar crops at 0.5 s steps.

## Why

Wardrobe defects (open buttons, wrong sleeve, colour drift) are viewer-eye
blockers that metric-only QC misses. The reference image is the source of truth.
Passing without collar/button samples green-washes the gate.

<a id="band-coverage-gate"></a>

# L14 Band coverage gate

## Use when

A talk Short burns a navy (or brand) band over source burned-in text, and
any leftover source glyph outside the band would publish. Extends
[L10](#endcard-band-concat) (bands on content only) and
[C08](../craft/graphical-overlays.md).

## Rules

1. **Cover every content-segment frame.** Size the band from measured
   source-text bounds (multi-timestamp sample across the keep window).
   The plate must cover text top-to-bottom with margin; extend to the
   frame floor when text reaches the shelf.
2. **Gate leaks, not intent.** After render, sample several timestamps
   inside the content span (not the end card). Text-like ink / OCR
   outside the band row fails. One leaking frame fails the unit.
3. **Content end is not format duration.** Stop sampling before the
   end-card hold so a clean plate cannot mask a content leak.
4. **No personal denylist in CE.** Leak detection is geometric/ink (and
   optional project OCR). Keep person-name denylists in the project
   gate, not in ChaosEngine source.

## Verify

- [ ] `design_qc.py bandcoverage --frame leak.png --band-y Y --band-h H`
      fails when bright text-like ink sits below the band; a fully covered
      frame passes.
- [ ] Multi-frame / `--mp4` sampling reports `status=fail` if any sample
      leaks; `frames_checked` ≥ configured `n`.
- [ ] Contact sheet of content midpoints shows no source caption under
      the plate.

## Why

A default fixed plate (for example y=500 h=175) looks fine on one frame
and leaks on another when source text sits lower or wraps. Multi-sample
leak ink is the only check that matches what viewers see.

<a id="caption-micro-gap-snap"></a>

# L17 Caption micro-gap snap

## Use when

Remapping SRT/cues onto a cut timeline, or after hard cuts leave tiny
gaps between adjacent cues. Extends [L06](#caption-video-qc) rule 3
(`cuegaps` at splices).

## Rules

1. **Snap gaps under ~80 ms.** At 25 fps, two frames ≈ 80 ms. If
   `next.start − prev.end` is in `(0, ~0.080)` s, set `next.start =
   prev.end` so no frame is captionless.
2. **Close micro-overlaps at the midpoint.** If cues overlap by a tiny
   amount, split at the midpoint rather than leaving a double-burn.
3. **Re-run caption QC after every cue edit.** Micro-snap can change
   line wraps; run `cuegaps` / `boundprefix` again.
4. **Do not snap real pauses.** Gaps ≥ ~80 ms are editorial silence —
   keep them and gate with silence/deadair rules separately.

## Verify

- [ ] `design_qc.py cuegapsnap cues.srt` joins a 0.05 s gap; leaves a
      0.20 s gap untouched; `--check` fails while a micro-gap remains.
- [ ] After snap, `design_qc.py cuegaps cues.srt --join T` passes at each
      splice join.

## Why

Sub-frame gaps fail caption QC and flash empty frames at cuts. Snapping
them is cheaper than re-timing the whole track by hand.

<a id="caption-min-cue-independent-sync"></a>

# L44 Caption min-cue + independent sync

## Use when

Remapping, snapping, or signing off captions on a rendered talk / podcast /
Short. Extends [L17](#caption-micro-gap-snap) and [L35](#video-caption-handoff).

## Rules

1. **Min cue duration 0.8 s.** A cue shorter than 0.8 s fails. Merge it into a
   neighbouring cue (absorb text; keep the neighbour's start) so the short
   block is gone — do not leave a sub-min cue with a merge note.
   Gate: `mincuedur`.
2. **Sync uses independent onsets.** Measure cue starts against word onsets
   from ASR or forced alignment run on the **rendered** audio. Never reuse the
   snapper's own onset logic or clone cue starts into an onsets file — that is
   a tautology and always reports ~0 ms drift. Gate: `capsync` with
   `--onsets`. Echo detection fails closed (`onsets-echo-cue-starts`).
   Pass `--snapper-words` when a snapper word-source file exists: the gate
   fails if `--onsets` resolves to the same path (`onsets-share-snapper-words`).
3. **Code-switch tolerance.** Latin / English tokens inside a mixed-script
   line may use a wider drift budget (`--codeswitch-tol`, default 0.30 s);
   default cue drift stays 0.15 s.
4. **Token-overlap still applies on `--single-model`.** Even on the L44
   single-ASR path, cue text must cover onset words in the cue window
   (default `--min-overlap` 0.5). L49 adds consensus + RMS on top; L44
   does not skip overlap.

## Verify

- [ ] `design_qc.py mincuedur cues.srt` fails a 0.4 s cue; passes after merge
      into a ≥0.8 s neighbour.
- [ ] `design_qc.py capsync --single-model cues.srt --onsets asr.json` fails when onsets equal
      cue starts exactly; passes with independent ASR/FA within tol.
- [ ] `capsync … --onsets a.json --snapper-words a.json` fails
      `onsets-share-snapper-words`.
- [ ] A code-switched English token at 250 ms drift passes under default
      `--codeswitch-tol`.
- [ ] `--single-model` with a multi-word cue and only the first onset token
      fails `token-overlap` (same bar as L49 rule 5).

## Why

Sub-0.8 s flashes are unreadable. Sync that reuses the snapper's timing
cannot catch a mistimed burn — batch receipts that always show 0.0 ms drift
are that tautology. Independent ASR/FA on the rendered file is the only honest check.

<a id="caption-phonetic-mute-gate"></a>

# L38 Caption phonetic + mute gate

## Use when

Arabic talk captions or Shorts SRT are about to ship and must not keep
ASR phonetic dumps of English tech terms, leave mute windows audible, or
burn a literal `[muted]` placeholder. Extends [L02](#mixed-script-captions)
(termlexicon), [L09](#privacy-names-gate), and [L15](#mute-span-gate).

## Rules

0. Seed list includes Arabic-script loan dumps for common tech words (including بايبلاين→pipeline and سكريبت→script) via `PHONETIC_SEEDS` / `TERM_WORDS` (code seed PR after the sibling video sign-off lesson PR merges); extend with `--seed` / `--term` meanwhile.

1. **Known Arabic-script tech/loan transliterations fail** until restored
   to Latin (`design_qc.py termlexicon`). Extend with `--term AR=LATIN`.
2. **Egyptian loanword allowlist.** Dialect loanwords that stay Arabic
   (shipped defaults + `--allow AR`) must **not** fail termlexicon or
   listen-verify. Prefer Latin only for tech terms the audience already
   reads in Latin.
3. **Unknown phonetic dumps → listen-verify.** `listenverify` fails a
   token that (a) matches the shipped phonetic seed list or `--seed`,
   including as a substring of the raw token, or (b) matches a
   conservative English-loan shape heuristic (e.g. كوبيلوت). Lexicon
   hits, `--allow`, and common Arabic function words are skipped. A
   human ear-pass restores Latin or allowlists the token. FN seeds:
   `سيكتت ايس بانك`, `كوبيلوت`.
4. **Mute ranges must be silent.** Declared mute windows on the mix must
   measure as silence (`mutesilent` RMS). A mute note with residual
   speech fails.
5. **No `[muted]` in cue text.** Mute only the audio (and redact
   amounts/names in text). A cue containing `[muted]` (case- and
   whitespace-insensitive) fails `mutedburn`. Cue-text / SRT-VTT only —
   no OCR of burned-in frames. Mute does not replace text gates
   ([L09](#privacy-names-gate)).

## Verify

- [ ] `design_qc.py termlexicon cues.srt` fails leftover tech phonetics;
      `--allow موبايل` keeps an Egyptian loanword.
- [ ] `design_qc.py listenverify cues.srt` fails `سيكتت ايس بانك` and
      `كوبيلوت` (FN); fails seed-substring `بانكانا`; passes clean Arabic
      speech and `البنك`; `--allow` / common function words do not
      false-positive (FP).
- [ ] `design_qc.py mutesilent media.wav --mute 1.0,2.0` fails when the
      range still has speech; passes when that range is silent.
- [ ] `design_qc.py mutedburn cues.srt` fails `[muted]` / `[MuTeD]` /
      `[ muted ]` in cue text; passes redacted amount text without the
      placeholder.

## Why

ASR often paints English tech as Arabic letters; an allowlist keeps
spoken Egyptian loanwords. Mute windows that still carry speech (or a
visible `[muted]` burn) leak what the cut was meant to hide.

## Related (phase-1 memory abstraction; see also `index-extension.md`)

- [YouTube upload language order](#youtube-upload-language-order)
- [Spoken-lock scope words](#spoken-lock-scope-words) → [`title_scope_gate.py`](../../../design-qc/scripts/title_scope_gate.py)
- [Chrome follows title](#chrome-follows-title)
- [LQ vs short dup](#lq-vs-short-dup)

<a id="caption-sync-multimodel-consensus"></a>

# L49 Caption sync multi-model consensus

## Use when

Timing or signing off burned/soft captions. Extends [L44](#caption-min-cue-independent-sync).
L44 remains the **single-model** path (`capsync --single-model`); L49 is the default
sign-off bar.

## Rules

1. **Independent ASR only.** Onsets come from ASR / forced alignment on the
   rendered audio. Never the builder's `words.json`, never snapper-injected
   anchor rows, never cue starts cloned into an onsets file.
2. **Multi-model consensus (required).** Pass `--onsets` and `--onsets-b` from
   ≥2 independent ASR (or ASR+FA) runs. Consensus is on by default; omit only
   via `--single-model` (L44). A single builder-planted row is rejected
   (`builder-injected-onset`).
3. **Drift >150 ms = FAIL** on ordinary cues (L44 code-switch tolerance may
   widen Latin tokens only).
4. **0 measured cues = FAIL**, never report drift 0.0 as success.
5. **Cue text must match** the spoken words in its window (token-overlap ≥0.5)
   and the cue window must overlap RMS speech (`--media` or `--rms-spans`).
   Gate: `design_qc.py capsync` with `--onsets`, `--onsets-b`, and
   `--media`/`--rms-spans`.

## Verify

- [ ] `capsync` without `--onsets-b` (and without `--single-model`) fails
      `missing-onsets-b`.
- [ ] `capsync` with empty onsets or zero matched cues fails `zero-measured-cues`
      / `empty-onsets`.
- [ ] Builder-tagged onset rows fail `builder-injected-onset`.
- [ ] Drift 151 ms fails; 149 ms passes at default tol 0.15 s.
- [ ] Multi-word cue with missing onset tokens fails `token-overlap`.
- [ ] L49 without `--media`/`--rms-spans` fails `missing-rms-media`.
- [ ] Onsets sharing the snapper words file still fail (L44).

## Why

Circular sync (builder onsets) and single-source ASR both green-washed real
mistimes. Consensus plus fail-closed empty measurement, token-overlap, and RMS
speech is the honest bar.

<a id="caption-video-qc"></a>

# L06 Caption and video QC

## Use when

A captioned talk clip is cut, reframed and reviewed. It extends
[D18 captions](../captions-subtitles.md), [L02](#mixed-script-captions)
and [L03](#talk-edit-and-layers).

## Rules

1. Contact sheets sample cue midpoints: full-opacity mid-cue frames, never
   crossfade windows. Extra probe times snap into a cue, at least 0.25 s
   from its edges.
2. Self-review grabs a frame at every cue midpoint plus the hook, and
   reads the bidi order on each frame.
3. Splice joins have no caption gap: the previous cue extends to the join,
   so no frame at a cut is captionless.
4. Cutaway-in-crop: scan the span for the source's own scene cuts and flag
   any B-roll or graphic half-cropped by the face crop.
5. Text or graphic B-roll is reframed to fit, on frame-exact boundaries.
   Verify with frame-number tiles (`select=between(n,a,b)`); seek grabs
   are imprecise.
6. Sentence-boundary end + short audio fade: end the last cue on a
   finished clause from ear-checked word timestamps (last word `e`), not
   a fragment mid-token. Start `--fade_out` only after that `e`
   (150–250 ms, default 200 ms) so the last word is not dimmed and the
   sample does not click into the end card. Pad end-card silence
   **after** loudnorm so span LUFS stay on target. Check every fade
   frame.
7. ASR hallucinates on pauses and noise (outro phrases such as
   «شكرا للمشاهدة» or "thanks for watching"). Drop them from the words
   file, log them in the notes, and cross-check with 2 or more models plus
   a targeted probe of that span.
8. Hook = spoken words: hook text matches the speech under it, and the
   hook card ends when that speech ends.
9. Rendered-mix transcript diffs are noisy over music and end cards. Gate
   on cross-source agreement plus tagged misses; keep the rendered diff as
   evidence and waive only with a recorded reason. For SRT↔`words.json`,
   always report **exact-raw** and fuzzy (`design_qc.py txdiff`): exact-raw
   = Latin `.lower()` only, no alias. **G20:** always report
   `diff_exact_raw_normalized` and `diff_exact_raw_asr` (`--words-raw`);
   gate both ≤ max. Never label fuzzy “raw”.
10. A span starts on a shot cut and a clean sentence onset, never
    mid-phrase or on a cutaway.
11. Every cue edit re-runs the caption checks: removing a word can
    re-wrap a line and strand a bound prefix at its end. Split the cue on
    word timestamps instead.
12. Run heavy ASR models one at a time, detached. Parallel large models
    can be killed for memory without an error.
13. Silence-gap on the **final** render (post-denoise/loudnorm): measure
    RMS dBFS with a short hop (≤10 ms). Do not trust `silencedetect`
    alone for mid-answer dead air. Hard gate: FAIL if any mid-answer gap
    (after `hook_end`, before end-card) **>0.6 s**. Soft target: aim
    mid-answer gaps **≤0.45 s** (`--target 0.45` warns above it without
    failing); when splicing prefer a **≤0.40 s** margin under that soft
    target. Always pass `--content-end` (last word / last cue, not
    end-card); default `duration−0.3` is **not** safe for long end pads.
14. Antecedent check on every splice: pronouns and epithets in the kept
    span need their referent noun/setup still present (or rewrite the
    card/caption so the referent is self-contained). Gate with
    `design_qc.py antecedent` (`--epithet` / `--noun`).
15. **G19 ASR orthography:** before handoff, audit title + short/footer +
    hook + every caption for ASR ه-for-ة (`وضعيه`→`وضعية`). Gate with
    `design_qc.py orthography`. Keep colloquial form; fix listed nouns
    only. Re-render when on-screen cue text changes.

## Verify

- [ ] `design_qc.py cuemids cues.srt --probe <t>` lists the frames grabbed.
- [ ] `design_qc.py cuegaps cues.srt --join <t>` passes for every splice.
- [ ] `design_qc.py asrhall words.json` passes, or each hit is logged and
      dropped.
      Words files use `word|w`, `start|s`, `end|e`; phrases match across
      consecutive words.
- [ ] `design_qc.py boundprefix cues.srt` passes after every cue edit.
- [ ] `design_qc.py fadetail --words words.json --end <s> --fade <s>`
      passes.
- [ ] `design_qc.py bidi` passes on the captions and the hook/label text.
- [ ] `design_qc.py silencegap final.mp4 --hook-end <s> --content-end <s>`
      passes hard (>0.6 s FAIL); `--target 0.45` has no soft warnings for
      handoff; `--content-end` = last speech, not end-card.
- [ ] `design_qc.py txdiff cues.srt words.json --words-raw words_raw.json`
      reports `diff_exact_raw_normalized` + `diff_exact_raw_asr` + fuzzy;
      gate both exact-raw ≤ max.
- [ ] `design_qc.py antecedent kept.txt --epithet <e> --noun <n>` passes
      after every splice.
- [ ] `design_qc.py orthography --srt cues.srt --title T --short S --hook H`
      passes (G19).
- [ ] Notes record the scene-cut scan, the reframe tile check and the
      shot-cut onset.
- [ ] Soft silence handoff: no `--target 0.45` warnings; prefer ≤0.40 mid-gap.

<a id="checkpoint-generated-assets"></a>

# L54 Checkpoint generated assets

## Use when

A pipeline just wrote an mp4, wav, contact sheet, ASS/SRT burn, or other
generated artifact under a volatile path. Extends
[checkpoint-resume](../../../../harness/references/execution-workflows.md#checkpoint-and-resume-after-interruption) and
[L46](#render-freshness-sha256).

## Rules

1. **Checkpoint or commit immediately.** As soon as a generated asset lands,
   run `tool.py checkpoint` naming the asset path **or** stage only those explicit named paths and commit (never `git add -A` / `commit -a`). Do not wait for the full
   QC pass if a box restart would drop the file.
2. **Keep finals under `/workspace`.** Scratch outside `/workspace` is lost on
   Update Bot / recover.
3. **Name the next step.** The checkpoint `Resume at:` line must say whether
   the next action is QC, upload, or re-render.

## Verify

- [ ] After a render step, checkpoint JSON or commit lists the new asset path.
- [ ] Adversarial: kill the session before QC → replacement worker finds the
      asset from the checkpoint, not from chat.

## Why

Box restarts wiped uncommitted renders and forced full re-encodes. Durable
paths plus an immediate checkpoint close that hole.

<a id="chrome-follows-title"></a>

# L42 Chrome follows title locks

## Use when

A title changes (retitle / lock / dup fix) on a pack that burns chrome, topic pills, or title plates into the video.

## Rules

1. Re-render **every burned-in surface** that echoes the hook — not metadata alone (thumb / desc / schedule title are insufficient).
2. Scope overlays to the **body only**; check the endcard is clean.
3. Prefer frame-index enables (`lt(n,<first_endcard_frame>)`) over float time when PTS sits under a rounded body end.
4. After render: last body frame shows the pill; first endcard + mid + last frames are clean (pixel MAD ≈ codec noise vs prior clean endcard).
5. Do not re-overlay a full karaoke caption band onto a final that already has ASS burned in.

## Verify

- [ ] Pack sha256 / duration refreshed after chrome re-render.
- [ ] Endcard frames clean vs prior clean plate.
- [ ] Audio stream unchanged when only chrome was retitled.

<a id="cms-block-identity"></a>

Multi-block CMS: read back current block == expected pre-text before paste/save.

<a id="cms-paste-fragment-only"></a>

# L36 CMS paste: fragment only (no document shell)

## Use when

Authoring paste HTML/CSS for a hosted builder Code block under existing site
chrome. Extends [L23](#hosted-cms-no-dup-chrome), [L25](#hosted-cms-owns-meta),
and [hosted-cms-embed](../site-builders/index.md#hosted-cms-embed-playbook).

## Rules

1. **Fragment only.** Paste must not contain `<!doctype`, `<html`, `<head`, or
   `<body` (any case). A full document's `<html dir=…>` can be adopted onto
   `documentElement` and flip the host sticky header.
2. **dir/lang on the wrapper.** Put `dir` and `lang` on the embed root (for
   example `<div class="*-embed" dir="rtl" lang="ar">`), never on `html`.
3. **CSS scoped to the wrapper.** Selectors target the embed class (or its
   descendants). Do not style bare `html`, `body`, or `:root` from paste.
4. **Live header parity.** After publish, measure the paste URL vs homepage
   `/` at **360/390/430/1440**. Logo/nav must stay within **≤1px** after
   scrollbar-gutter normalization (`design_qc.py livecms <url>` or a receipt
   with `header_measure` raw boxes — boolean `header_*_delta_ok_*` alone is
   rejected).

## Verify

- [ ] `design_qc.py cmsmeta <paste.html>` fails on document-shell tags or
      global `html`/`body`/`:root` CSS; passes on a wrapper fragment with
      `dir`/`lang` on the embed root.
- [ ] `design_qc.py livecms https://…/paste` (or `cmsheader` on a
      `header_measure` / viewports receipt with `*_content_width`) fails when
      logo or nav delta vs `/` exceeds 1px at any of 360/390/430/1440.

## Why

A pasted full document carried `<html dir="rtl">`. The host adopted it onto
`documentElement`, which mirrored the Squarespace sticky header. Fragments
with direction on their own wrapper leave host chrome alone.

<a id="cms-paste-no-html-comments"></a>

# L37 CMS paste: no HTML comments

## Use when

Authoring paste HTML for a hosted builder Code block that publishes to a
public URL. Pairs with [L36](#cms-paste-fragment-only) and
[L31](#paste-then-reverify).

## Rules

1. **No `<!--` in paste.** Zero HTML comments in the Code-block artifact.
2. **Ops notes stay out of paste.** Build notes, TODOs, and reviewer asides
   belong in the PR or ticket — not in the published fragment.
3. **Escaped teaching text is fine.** `&lt;!--` in visible copy is not a
   comment opener; real `<!--` always fails the gate.

## Verify

- [ ] `design_qc.py cmsmeta <paste.html>` fails when any `<!--` remains;
      passes on a comment-free fragment (including `&lt;!--` in body text).

## Why

HTML comments in a Code-block paste shipped to the live page. Operators'
notes leaked publicly and read as hidden AI/assistant text in view-source
and some crawlers.

<a id="cross-surface-takeaways"></a>

# L05 Cross-surface takeaways

## Use when

A technique from short-form video should carry to other surfaces. Use it
with [C11 social video](../craft/social-video.md),
[C12 training decks](../craft/training-decks.md) and
[C01 web](../craft/web-design.md).

## Rules

| Technique | Shorts | Long video | Decks and web |
| --- | --- | --- | --- |
| Selective keyword colour: at most 1 brand-colour key word per line or cue | caption key word | lower thirds, callouts | one accent word per title |
| Pause tightening, no mid-sentence jump cuts ([L03](#talk-edit-and-layers)) | splices at pauses | the cut list intersected with sentence ends | n/a |
| Slow push-in on static talk: 1.00 to at most 1.05, linear, face centred | static spans | any static talking head over 5 s | Ken Burns on hero images only |
| Explicit CTA end card: say the action in words, plus one button | end card | end screen | closing slide or section with 1 CTA |
| Screenshot plus a big cursor instead of a messy screen recording | n/a | a clean screenshot with an oversized cursor or a zoom to the click | screenshot with a cursor callout |
| Masked speaker over the screen (cut-out or circle PiP) | n/a | long tutorials | n/a |
| Pattern interrupt at each section change | n/a | chapter card or whoosh | full-bleed section divider |
| Button-style CTA: pill, high contrast, verb first | end card | end screen, overlay | CTA slide, primary button |

Respect reduced motion on the web: there, a push-in or interrupt becomes
a static change.

## Verify

- [ ] No line or cue has more than 1 coloured key word.
- [ ] The push-in scale stays at or under 1.05, and the face stays inside
      the centre third.
- [ ] Each surface ends with exactly 1 CTA that names a verb.

<a id="delete-check-refusal-final"></a>

# L45 — Delete-check refusal is final

## Rule

1. A `tool.py delete-check` (or PreToolUse `block_reason`) refusal is **final**.
   Do not bypass it with raw `rm`, `unlink`, `pathlib` deletes, encoded argv,
   wrappers, or a second shell. Re-route: commit/push, back up, add an
   allow-list scratch pattern, or request an owner code for the **same** paths.
2. Self-created paths recorded in the HMAC-bound per-session created-paths manifest
   (`CHAOS_SESSION_CREATED_MANIFEST`, scoped temp) may be deleted without a
   code. CE-managed doctor/repair dirt may be reverted to the primary SHA
   without a code. **Never-touch** paths stay locked even with a code.
3. Rematerialize / `worktree_overlay materialize` must clean its own stale
   leftovers (manifest-recorded overlay files the primary no longer has).

## Why

Bypassing the guard deletes the only copy of unpushed work. Sharing the
refusal with a raw `rm` is how session logs and CE repair dirt used to stick
around — or worse, wipe protected trees. Manifest-scoped self-delete restores
cleanup-at-close without weakening the guard for anything else.

## Check

Unit: `tests/scripts/test_chaos_engine_delete_guard_7251.py` (refusal final /
no raw-rm bypass) and session-manifest allow tests. Process: cleanup-at-close
close gate requires accounted created files.

<a id="design-fix-loop-localized"></a>

# L72 design fix-loop

See the ChaosEngine core reference for this lesson id. Design reviewers must list
the gate on briefs when the surface applies.

<a id="earlock-type-templates"></a>

# L22 Ear-lock and type templates

## Use when

Writing METADATA for a Short, choosing `type=viral` vs `type=qa`, or
checking that the description line-1 prefix matches the type. Extends
[L04](#signed-output-release) G16 and [title polarity](#signed-output-release)
G21/G22.

## Rules

1. **Ear-lock the title.** Title words must be spoken inside the kept
   window. Gate with `design_qc.py titlepolarity` (G22 with `--words` +
   `--splice` when cuts exist).
2. **Type drives the G16 line-1 prefix.**
   - `type=viral` → `مقطع: ` + Title; hashtag line includes `#viral`.
   - `type=qa` → `مقطع من الـ Q&A: ` + Title; hashtag line includes `#QA`.
3. **Choose type from the title shape.** Statement titles → viral;
   question titles (Arabic `؟`) → qa. Document `## Type` in METADATA.
4. **Desc line 1 carries the same Title string.** Mismatch fails G16.
5. **Project fill-ins stay on flags.** Site URL and full hashtag string
   are `--site` / `--tags`; never hard-coded in the gate.

## Verify

- [ ] `design_qc.py metadatadesc METADATA.md --type qa --site … --tags …`
      passes the qa prefix; `--type viral` requires `مقطع: ` + Title.
- [ ] `design_qc.py titlepolarity --title … --srt … [--words … --splice …]`
      passes on the kept window.
- [ ] METADATA `## Type` matches the prefix used.

## Why

One qa-only prefix rejected clean viral Shorts. Type-aware templates keep
ear-locked titles and let G16 pass both shapes without a waiver.

<a id="endcard-band-concat"></a>

# L10 End-card band concat

## Use when

A talk Short burns an overlay band (question, title) on the content span
and appends a branded end card. Extends [L03](#talk-edit-and-layers)
rule 8 and [C08](../craft/graphical-overlays.md).

## Rules

1. **Burn bands on the content segment only.** Never bake the Q-band /
   title band into the end-card clip. Render content-with-band, then
   concat a **clean** end-card asset.
2. **Gate live end-card frames against the clean plate.** Grab a frame
   from the final mp4 near the end of the end-card hold (for example
   `duration − 1.5 s`) and compare band-row ink to `endcard.png`. Any
   leftover band text ink fails.
3. **Plate geometry still holds:** end-card top-left stays brand ground
   (not a white slab); the wordmark plate stays opaque white. Reuse the
   project's plate box; CE's gate takes `--band-y` / `--band-h` and
   optional `--plate` coords.
4. **Why not a whole-frame SSIM?** A band is a thin bright strip; global
   SSIM can hide it. Measure ink fraction in the known band row.

## Verify

- [ ] `design_qc.py endcardlive final.mp4 --clean endcard.png` passes
      when the live frame's band-row ink matches the clean plate
      (`ink_delta` and `live_ink` under thresholds).
- [ ] A synthetic live frame with bright text in the band row fails
      against a clean navy plate.
- [ ] Contact sheet of live end-card frames shows no question/title band.

## Why

Burning the band for the whole timeline is the easy ffmpeg path and
leaves readable question text on the end card. Concat after a clean
plate keeps the brand frame; the live-frame ink gate catches the
regression before publish.

<a id="endcard-filter-complex"></a>

# L16 End-card filter_complex concat

## Use when

Appending a clean branded end card after a content segment with burned
bands. Extends [L10](#endcard-band-concat) with the ffmpeg join and
seek rules that keep video and audio aligned.

## Rules

1. **Join with `filter_complex` concat, not the concat demuxer.** Demuxer
   concat has dropped end-card *video* while keeping end-card audio when
   the content file carries a non-zero video `start_time`. Use
   `[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]`.
2. **Seek live end-card frames by video-stream duration.** Prefer
   `ffprobe -select_streams v:0 -show_entries stream=duration`. Format
   duration can outrun video when demuxer concat left audio-only tail —
   seeking there yields empty frames and a false clean gate.
3. **Force matching `pix_fmt` on still grabs.** When writing JPEG stills
   from the live mp4, pass `-update 1` and `-pix_fmt yuvj420p` (or the
   project target) so modern ffmpeg does not reject full-range MJPEG and
   the gate frame is non-empty.
4. **Fail closed on short video (project-side).** After concat, if format
   duration − video-stream duration > ~0.35 s, treat the end card as lost
   and rebuild. The 0.35 s rule lives in the project render helper — CE
   ships seek + pix_fmt on `endcardlive`, not a duration-skew helper.

## Verify

- [ ] `design_qc.py endcardlive final.mp4 --clean endcard.png` seeks with
      video-stream duration when present and writes a non-empty live frame.
- [ ] Pipeline docs / render script use `filter_complex` concat for
      content+endcard; concat demuxer is not the join path.
- [ ] Live end-card contact sheet shows brand plate, not black/empty.

## Why

A green loudness/captions suite still ships a black end card when video
was dropped at join or the gate seek landed past the last video packet.

<a id="explainer-embed-length"></a>

# L30 Shared Watch-slot length parity

## Use when

Two or more sibling product embeds share one Watch layout. Extends
[D21 explainer arc](../explainer-arc.md) and
[D20 delivery QC](../delivery-qc.md) web embed.

## Rules

1. **Short explainer band.** Prefer ~**60–100 s**; hard cap ~**120 s**
   unless the plan states another band. Reject multi-minute masters for
   the shared slot.
2. **Sibling parity.** Durations within **30 s** of each other; same
   aspect (16:9).
3. **Probe public duration.** Gate `loadedmetadata.duration` (or ffprobe)
   from the public URL before SIGN.

## Verify

- [ ] `design_qc.py cmsduration --dur D --min 60 --max 120` fails outside
      the band; passes inside.
- [ ] `design_qc.py cmsduration --dur A --peer B --peer-tol 30` fails when
      |A−B| > 30 s.

## Why

A multi-minute master next to a short explainer breaks the shared Watch
slot and hurts completion.

<a id="extend-feasibility-before-slot"></a>

# L51 Extend feasibility before slot

## Use when

Scheduling an extend, LQ, or recut that shares source with Shorts / Q clips.
Extends [L43](#lq-vs-short-dup).

## Rules

1. **Feasibility before slotting.** Run the extend-feasibility check before
   assigning a calendar/unit slot.
2. **Dup multiple ≥3×** when the long cut overlaps a Short window (L43
   superset rule). Below 3× → do not schedule.
3. **G6 block column** (or the current sheet's block column) must be clear; a
   blocked unit fails closed.
4. Gate: `design_qc.py extendfeas` with the inventory sheet / JSON.

## Verify

- [ ] `extendfeas` fails when dup multiple <3 or G6 blocked.
- [ ] Pass prints the compared titles, span math, and G6 state.

## Why

Slots assigned before feasibility burned render time on units that L43 would
have rejected.

<a id="freeze-method-before-review"></a>

# L53 Freeze METHOD before review loop

## Use when

Starting an independent review / fix loop on a video, avatar, or captioned
render. Pairs with [design-loop](../../../../harness/references/design-loop.md) and
[L39](#video-signoff-viewer-frames).

## Rules

1. **Freeze first.** Commit `METHOD.md` (acceptance standard) and the
   measurement script **before** the first review round. Reviewer and builder
   share that set; findings fail only against the stated standard.
2. **Same method every round.** Do not change thresholds, crops, or ASR
   commands mid-loop without a new METHOD commit and a restart of the round
   count. The METHOD names a **fixed sample set** (cue indices / timestamps /
   frames) reused every round — no cherry-picking new samples after a FAIL.
3. **Independent sync anchors.** Caption/timing reviews use independent ASR/FA
   onsets ([L49](#caption-sync-multimodel-consensus) / L44 `--single-model`),
   never builder-planted rows. METHOD must name the onset commands.
4. **AMBIG.** A finding is AMBIG only when the cue sits inside the speech
   bracket, on the right plate, **and** the review attaches rationale and a
   clip/frame. Otherwise it is FAIL or NIT.
5. **Cap 2 fix rounds.** After two failed fix rounds, stop the writer/reviewer
   ping-pong: the orchestrator adjudicates (accept AMBIG, re-spec METHOD, or
   escalate). Do not open a third silent fix round.

## Verify

- [ ] Review brief cites a committed METHOD.md path + script SHA/path.
- [ ] METHOD lists the fixed sample set and independent onset commands.
- [ ] Round ledger shows at most 2 fix rounds before orchestrator note.
- [ ] AMBIG rows include speech-bracket + plate + rationale/clip.

## Why

Moving the goalposts mid-loop burns tokens and ships green-washed timing.
A frozen method makes FAIL/AMBIG comparable across rounds.

<a id="full-width-embed"></a>

# L27 Full-width embed section

## Use when

Fluid Engine / builder sections wrap a product Code block. Sticky header
offset for the first section is owned by [L23](#hosted-cms-no-dup-chrome);
this card covers width and phone gutter parity.

## Rules

1. **Span the content grid.** The code-container content box must be full
   width of the page content column (minus gutter).
2. **Ratio gate.** Fail when `code_width / column_width < 0.92`
   (configurable) at **1440** and **390**.
3. **No nested squeeze.** Half-width or nested columns that squeeze code
   or video are a FAIL.
4. **Gutter parity (phone).** Embed content inset must sit within **±4px**
   of the hero container inset at **390** (and other phone widths). Fluid
   Engine grid inset plus nested `padding-inline` must not stack into the
   ~72–80px double-pad band; keep one phone gutter (~16–20px). Nested
   wrap+section both padding is a FAIL (`no-double-pad`).

## Verify

- [ ] `design_qc.py cmswidth --code W --column C` fails when W/C < 0.92;
      passes at or above.
- [ ] `cmswidth --hero-gutter H --embed-gutter E` fails when |E−H| > 4.
- [ ] `cmswidth --outer-pad A --inner-pad B` fails when both A>0 and B>0;
      `--content-inset` near 72–80 at viewport 390 fails as double-pad.
- [ ] Live measure at 1440 and 390 recorded in the livecms receipt ([L28](#live-verify-cms-embed)).

## Why

A narrow Code-block column makes product embeds look broken. Stacked FE
inset + nested padding pushes phone content far past the hero gutter.

<a id="gate-proven-red"></a>

# L74 GATE-PROVEN-RED

See the ChaosEngine core reference for this lesson id. Design reviewers must list
the gate on briefs when the surface applies.

<a id="hard-cut-coherence"></a>

# L19 Hard-cut coherence

## Use when

Hard-cutting privacy or hard-amount spans, shortening a Q&A answer, or choosing
between mute, cut, and a shorter contiguous window.

## Rules

1. **Each join is one thought.** The clause before the cut and the clause
   after must form a coherent sentence the ear accepts. Mid-thought and
   dangling connectors fail.
2. **ASR across the join, eye-checked.** Read word timestamps across the
   cut; confirm the kept opener still has its setup noun/claim. Gate
   helpers (`antecedent`, title polarity) support — they do not replace
   the ear/eye check.
3. **Prefer contiguous alternate over a cut that drops setup.** If
   removing a muted middle also removes the premise the closer needs,
   publish a shorter contiguous window instead of a join that skips
   setup (example pattern: keep the claim-only beat; HOLD the trailing
   detail that needs the dropped setup).
4. **Sentence boundaries from word timestamps.** Land `start`/`end` on
   proven word ends, not exclusive ends of multi-thought ASR events.

## Verify

- [ ] PLAN/BRIEF notes the contiguous alternate when a mute/cut was
      rejected for incoherence; word-ts proof attached for contested cuts.
- [ ] Reviewer ear-check across each hard join; antecedent / polarity
      gates green on the kept window.

## Why

A surgically muted middle can leave a closer that assumes a setup the
viewer never heard. Contiguous shorter windows beat clever joins.

<a id="hook-speech-match"></a>

# L01 Hook speech match

## Use when

A card in the opening seconds shows words while someone is talking. It
extends [C10 hooks](../craft/hooks.md) and [D13 cutting](../cutting-pacing.md).

## Rules

1. The card shows the words actually spoken in its window, verbatim.
   Paraphrase only after a spoken-match check of at least 60%.
2. The card ends when the spoken hook ends, using a per-item end time, not
   a fixed duration. Anything spoken under the card that is not on the
   card is a defect.
3. Matching is script-aware (Latin speech against a Latin card, native
   script against a transliteration, both ways) and monotonic (in order,
   each card word used once). It also fails when speech under the card
   matches no card word at all.
4. A gate that cannot see a script never fires. Ship every gate with the
   repro that must fail.
5. Never open on meta ("this got the most upvotes"). Meta lasts 1.5 s or
   less and comes after the question.
6. Take the hook start from word timestamps, never from coarse transcript
   line times.
7. Muted test: with sound off, frame 1 must stop a scroll (the card plus a
   moving face).
8. Q&A labels: the label prefix ("Question" / "Speaker") is visible from
   0 s, and the card holds the spoken question verbatim.
9. Hooks-first planning: scan sources for hooks before picking clips.
10. Hook → caption transition: a hard cut from the hook card to a
    different caption chrome reads as a jump. Keep a shared lower-third
    family under the hook; lengthen the hook crossfade (~0.55 s); land
    captions in the same stroke/scrim system. Prove with frames at
    ~0.8 / 1.5 / 1.7 s, not only hookcheck scores.
11. Hook preserves modality: a spoken **question** stays a question on
    the card (end with `؟` / `?`; keep the interrogative). A spoken
    **claim** stays a claim. Modality match is never N/A — including
    viral hooks. Gate: `design_qc.py hookmodality --hook --spoken`.
12. Q&A / disagreement Shorts must include the **answer beat** (or
    reasoning payoff), not only the setup. Extending past a neat
    mid-thought end is required when the answer lands later.
13. OUT SRT hook-bleed: under-hook speech lives in cues that end ≤
    `hook_end+0.3` (dropped from burn); the first surviving cue starts
    at/after `hook_end` with post-hook text only. Gate:
    `design_qc.py hookbleed cues.srt --hook-end <s>`.
14. **G14 pre-render:** for `type=qa`, skim the transcript **after** the
    question **before** render. Confirm a real answer beat — not a dodge
    («مش عارف» / I don't know) plus topic or next-question pivot
    (gov/OpenAI aside, «السؤال اللي بعديه», let's move on). If none →
    **drop/skip** the row; do not render. Gate: `design_qc.py qaanswer
    --after post.txt` / `hookmodality --type qa --after`; note
    `answer_beat` in BRIEF/span.json (`qaanswer --span`).
15. **G18 overlay verbatim:** every on-screen string (hook parts, short /
    footer / label, every SRT cue) must be spoken — exact or fuzzy ≥0.72
    against `words.json`. Invented tokens fail. Gate:
    `design_qc.py overlayverbatim words.json --srt cues.srt --hook "…"
    --short "…"`.

## Verify

- [ ] The under-card gate reports 0 unmatched spoken words, and its repro
      fails as expected.
- [ ] The card's end time is within one frame of the end of the last
      hook word.
- [ ] On Q&A clips the label prefix is visible at 0 s.
- [ ] Frame 1 is read muted: the card is legible and a face is visible.
- [ ] Frames at ~0.8 / 1.5 / 1.7 s show shared lower-third chrome across
      the hook→caption crossfade (no chrome jump).
- [ ] `design_qc.py hookmodality --hook hook.txt --spoken spoken.txt`
      passes (question↔؟ / claim↔claim).
- [ ] Q&A / viral disagreement clips carry the answer beat or payoff.
- [ ] `design_qc.py hookbleed cues.srt --hook-end <s>` passes.
- [ ] `design_qc.py qaanswer --after` (or `hookmodality --type qa --after`)
      passes before render; dropped rows are not rendered.
- [ ] `design_qc.py overlayverbatim words.json --srt … --hook … --short …`
      passes (G18; no invented overlay tokens).

<a id="hosted-cms-assets"></a>

# L24 Hosted-CMS assets: resolve or inline

## Use when

A Code-block paste references images, posters, or logos. Extends
[hosted-cms-embed](../site-builders/index.md#hosted-cms-embed-playbook) and
[Squarespace 7.1](../site-builders/index.md#squarespace-71-without-javascript) Media.

## Rules

1. **No relative local assets.** `../assets/…` (and other designer-relative
   paths) resolve against the site origin → 404 → blank marks. Fail the
   build if any remain in the paste.
2. **Probe CSP first.** Read live `Content-Security-Policy` `img-src` before
   choosing `data:` inlines. Do not assume `data:` is blocked or allowed.
3. **https or data.** Prefer absolute `https://` URLs that return 200; inline
   small brand marks as `data:` only when the probe allows it.
4. **Natural size gate.** Every identity-tile `img` must have
   `naturalWidth > 0` at 390 and 1440 after paste.

## Verify

- [ ] `design_qc.py cmsassets <paste.html>` fails on relative local `src`.
- [ ] Build rewriter leaves zero relative asset paths in paste output.
- [ ] Live marks load (`complete && naturalWidth > 0`) at 390/1440.

## Why

Relative paths look fine in local preview and go blank on the public origin.
A CSP guess without a probe either blocks inlines or ships fragile URLs.

<a id="hosted-cms-no-dup-chrome"></a>

# L23 Hosted-CMS embed: no duplicate chrome

## Use when

Pasting a self-contained product or landing snippet into a hosted builder
Code block (or equivalent) that already has site chrome. Playbook:
[hosted-cms-embed](../site-builders/index.md#hosted-cms-embed-playbook).

## Rules

1. **Body only.** Paste product body (hero → product footer). Drop in-page
   topbar/nav and any *duplicate* skip chrome the host already owns
   (keep a focusable paste skip per Rule 4 when the host has none).
2. **Preview vs paste.** Keep a separate preview document with full chrome;
   the paste kit strips chrome and uses an embed class.
3. **Sticky site header offset.** First section of the pasted/embedded
   block must clear the host sticky header. Set `--header-height` (or the
   host equivalent) on the embed root; apply `scroll-margin-top` and
   first-section padding from that variable. Hard-coded pads that ignore
   live sticky height are a FAIL.
4. **Skip until focus.** Skip links are visually hidden until `:focus`;
   unfocused computed height ≤ 1 px (or equivalent clip).

## Verify

- [ ] Live/paste DOM: zero in-page topbar/nav under the code container.
- [ ] `design_qc.py cmssticky` passes when `--header-height` and
      `scroll-margin-top` appear on the embed root; fails when absent.
      Optional `--header-px` / `--scroll-margin-px` fail when margin < height.
- [ ] First content clears the sticky header after paste.
- [ ] Unfocused skip does not consume layout.

## Why

A second topbar under the host header is the most common post-paste defect.
Sticky overlap hides the first heading; only a variable tied to the host
sticky height stays correct across themes.

<a id="hosted-cms-owns-meta"></a>

# L25 Hosted-CMS head: CMS owns meta

## Use when

Authoring paste HTML for a hosted builder that already manages SEO and
social tags. Extends [hosted-cms-embed](../site-builders/index.md#hosted-cms-embed-playbook)
and [Squarespace 7.1](../site-builders/index.md#squarespace-71-without-javascript) Source vs rendered.

## Rules

1. **No paste social meta.** Zero `<meta property="og:*">` / `twitter:*` in
   the paste file.
2. **No document lang in paste.** Do not emit `<html lang>`; set language
   per block when needed.
3. **CMS SEO panel owns title.** Use the builder title pattern (for example
   `%p | %s`) so the page name appears once.
4. **UNFIXABLE http social images.** If the plan cannot override http
   `og:image` / `twitter:image`, record UNFIXABLE and stop — do not fight
   it from paste.

## Verify

- [ ] `design_qc.py cmsmeta <paste.html>` fails when any og/twitter meta
      or `<html lang>` remains; passes on a clean paste.
- [ ] Robots noindex/nofollow in paste: see [L34](#paste-robots-noindex).
- [ ] Live page shows a single CMS `og:title` matching the SEO title.

## Why

Paste meta duplicates the CMS tags: double titles and fighting cards.
Personal / no-injection plans cannot fix http social images from a Code
block.

<a id="hostile-cms-resets"></a>

# L26 Hostile CMS resets and identity tile

## Use when

A product embed must survive hosted-builder global type/colour and
`img{width:100%}` overrides. Playbook:
[hosted-cms-embed](../site-builders/index.md#hosted-cms-embed-playbook).

## Rules

1. **Hostile injection before SIGN.** Inject global heading colour/font
   hijack, visible skip spoiler, and `img{width:100%}` (see
   [`hostile_cms_css.py`](../../../design-qc/scripts/hostile_cms_css.py)).
2. **Near-white headings on dark.** `h1–h3` on dark surfaces compute
   relative luminance ≥ **0.85** (or RGB ≥ 230 each) under hostile CSS.
3. **Identity squircle.** Light tile (near-white background) holds a dark
   mark inset; tile aspect ≈ 1 ± tolerance; mark bbox fully inside tile
   under hostile sizing. Lock tile/img with `!important`.
4. **Accent only on chrome.** Product accent on pill/CTA only — never on
   dark-surface headings or body text.

## Verify

- [ ] `design_qc.py hostilecms --heading-color …` fails a blue/dark heading
      and passes near-white.
- [ ] `design_qc.py hostilecms --tile-w … --tile-h … --img-…` fails a
      non-square or overflowing mark.
- [ ] Gates PASS at 390 / 768 / 1440 both normal and hostile.

## Why

Hosted builders inject global type and stretch images. Without a reset
root and hostile rehearsal, blue slab headings and invisible dark-on-navy
marks ship.

<a id="index-extension"></a>

# Lesson index extension (L40–L65)

Rows for Phase 1 memory-abstraction lessons plus 2026-10-31 retro cards. Kept separate from
`index.md` so a sibling video sign-off lesson PR can own L39 + the
primary index tip without a merge clash. The design-skills completeness
test reads this file together with `index.md`.

| Card | Use when |
| --- | --- |
| [L40 YouTube upload language order](#youtube-upload-language-order) | Studio upload: video language → schedule → title/desc language → captions |
| [L41 Spoken-lock scope words](#spoken-lock-scope-words) | ear-locked title must keep scope nouns; `title_scope_gate` |
| [L42 Chrome follows title](#chrome-follows-title) | retitle → re-render burned-in chrome; body-only overlays; clean endcard |
| [L43 Long vs Short dedupe](#lq-vs-short-dup) | long shares source with Shorts: titles differ; overlap only if ≥3× superset |
| [L44 Caption min-cue + independent sync](#caption-min-cue-independent-sync) | cue <0.8s fail unless merged; capsync vs independent ASR/FA |
| [L45 Delete-check refusal final](#delete-check-refusal-final) | delete-check refusal is final; no raw-rm bypass; session-manifest self-delete |
| [L46 Render freshness sha256](#render-freshness-sha256) | fix-round mp4 sha256 ≠ prior; REUSE_MP4 fails |
| [L47 Avatar frozen-tail](#avatar-frozen-tail) | frame-diff last 2s + after speech; static fails |
| [L48 Avatar wardrobe gate](#avatar-wardrobe-gate) | avatar/I2V wardrobe vs ref; collar crop; buttons; 0.5 s samples |
| [L49 Caption sync multi-model consensus](#caption-sync-multimodel-consensus) | ≥2 ASR/FA + RMS; no builder rows; 0 measured or >150 ms = FAIL |
| [L50 Render meta rev/sha](#render-meta-rev-sha) | meta.render_rev/sha must match current render |
| [L51 Extend feasibility before slot](#extend-feasibility-before-slot) | dup ≥3× + G6 clear before scheduling |
| [L52 Per-cue sync adjudication](#per-cue-sync-adjudication) | disputed cues: discard snap FA; false-lead; silence bridge; adjudic.json SoT |
| [L53 Freeze METHOD before review](#freeze-method-before-review) | METHOD.md+script before review; AMBIG rules; cap 2 fix rounds |
| [L54 Checkpoint generated assets](#checkpoint-generated-assets) | checkpoint/commit renders immediately; explicit paths |
| [L55 Signed script header](#signed-script-header) | mark script header signed on design sign-off |
| [L56 Digital-human likeness + voice](#avatar-likeness-voice-gate) | blind likeness+voice vs real refs; fresh independent reviewer; doubt=FAIL |
| [L57 YouTube Studio pre-upload check](#youtube-studio-preupload-check) | content-library receipt before upload; dup Shorts fail closed |
| [L58 Inventory yt_id backfill](#inventory-yt-id-backfill) | after schedule/upload backfill yt_id; no stale nulls |
| [L59 Retain mp4 until public URL](#retain-mp4-until-public-url) | keep final mp4 until public watch URL proof |
| [L60 Likeness real-ref provenance](#avatar-likeness-voice-gate) | harden L56: real_* kind + sha256 + source; ban AI oracle |
| [L61 Schedule dup before rebuild](#schedule-dup-before-rebuild) | title+window vs live inventory before rebuild/schedule |
| [L62 Signed-renders store](#signed-renders-store) | copy-on-SIGN; signed-renders never-touch |
| [L63 Karaoke human frag](#karaoke-human-frag) | no <0.8s karaoke fragments inside human cues |
| [L64 Uncaptioned speech](#uncaptioned-speech) | ASR speech ≥300ms needs ≥50% human-cue cover |
| [L65 Motion-graphics gate](#motion-graphics-gate) | kinetic/MG: OCR/bidi, static ≤3s/≤6 words, onset ≤150ms, ≤32chars/1–2 phrase lines, draw-on, approved-share-only |

<a id="install-download-retry"></a>

# Install download retry + local clone

Per-file raw downloads: exponential backoff on SSL UNEXPECTED_EOF / GnuTLS.
Fall back to `CHAOS_ENGINE_LOCAL_CLONE` when retries exhaust. Maintain fetch
retries the same markers. See CE 2026.10.31.8 INST card.

<a id="inventory-yt-id-backfill"></a>

# L58 Inventory yt_id backfill

## Use when

A unit is scheduled or uploaded in YouTube Studio, or inventory is about to be
committed after a schedule batch.

## Rules

1. **Backfill immediately.** After every schedule/upload, write the Studio
   `yt_id` (video id) onto the inventory row in the same session.
2. **No stale nulls.** Any row with status `scheduled`, `uploaded`, or
   `public` and a null/empty `yt_id` fails the gate.
3. Gate: `design_qc.py ytidbackfill` on the inventory JSON.

## Verify

- [ ] `ytidbackfill` fails when a scheduled row has `yt_id: null`.
- [ ] Pass when every scheduled/uploaded/public row has a non-empty yt_id.

## Why

Null yt_ids after schedule blocked dedupe, Studio pre-checks, and later
extends — inventory lied about what was already live.

<a id="karaoke-human-frag"></a>

# L63 No karaoke fragments in human cues

## Use when

ASS / cue QC after human caption correction, before SIGN. Extends L35
`askaraoke` and [L44](#caption-min-cue-independent-sync) min duration.

## Rules

1. **Human cues stay phrase plates.** A cue marked human (Style/Name containing
   `human`, or JSON `human: true`) must not contain a karaoke `\k` / `\K` /
   `\kf` fragment shorter than **0.8 s**.
2. **Gate:** `craft_qc.py karaokehumanfrag <file.ass> [--min 0.8]`.
3. **Missing file** → FAIL (`missing-input`).
4. Raw ASR karaoke without human attestation remains an `askaraoke` FAIL.

## Human predicate (vs L64)

L63 uses ASS Style/Name containing `Human` or inline `human=true` via
`human_cue.is_human_ass_dialogue`. L64 coverage requires JSON
`human: true` only (`human_cue.is_human_json_cue`) — see
[uncaptioned-speech](#uncaptioned-speech).

## Verify

- [ ] Human Dialogue line with `\k40` (0.40 s) → FAIL.
- [ ] Human phrase cue without karaoke tags → PASS.
- [ ] Missing ASS path → FAIL.

## Why

A continuous karaoke fragment inside a human cue (dur &lt; 0.8 s) shipped past
SIGN; template fix followed. Gate makes the miss fail closed.

Shared helper: [`human_cue.py`](../../../design-qc/scripts/human_cue.py).

<a id="less-css-grid-calc"></a>

# L33 LESS Custom CSS: longhand grid, escaped calc

## Use when

Custom CSS for a hosted site builder is compiled by **LESS 1.3.3** (Squarespace
Custom CSS and similar). Companion detail lives in
[squarespace-7-1](../site-builders/index.md#squarespace-71-without-javascript). Phone gutter parity
after a CSS paste is [L27](#full-width-embed); re-verify live is
[L31](#paste-then-reverify).

## Rules

1. **No slash grid shorthand.** Write `grid-column-start` / `grid-column-end`
   (and the row equivalents). LESS mangles `grid-column: 1 / -1` down to
   `-1`, so the item never spans.
2. **Escape `calc()` for LESS.** Prefer `~"calc(...)"` (or split the sum
   across two properties / elements). Bare `calc(a + b)` arithmetic is
   mangled by the same compiler.
3. **After every Custom CSS paste,** grep the **live** served CSS for slash
   grid shorthand, then re-check phone gutters live (`cmswidth` / L27) on
   the public URL — editor preview is untrusted.

## Verify

- [ ] `design_qc.py lessgrid <css>` fails on `grid-column: 1 / -1` and bare
      `calc(1px + 2px)`; passes longhand start/end and `~"calc(...)"`.
- [ ] Live CSS after paste has no slash grid shorthand.
- [ ] Phone gutter receipt re-run after the CSS change (L27 / L31).

## Why

LESS 1.3.3 treats `/` inside property values as division. The span you wrote
quietly becomes a single track end, and calc math collapses. Longhand and
escaped calc survive the minify; live CSS + gutter re-check catch drift the
editor hides.

<a id="live-verify-cms-embed"></a>

# L28 Headless live-verify after paste

## Use when

A Code-block paste was saved in a hosted builder. Extends core
[ui-delivery](../../../../harness/references/ui-delivery.md) and
[D04 web interface audit](../web-interface-audit.md). Playbook:
[hosted-cms-embed](../site-builders/index.md#hosted-cms-embed-playbook).

## Rules

1. **Public URL, not editor.** computerUse / editor paste is not Done.
2. **Matrix at 360, 390, 430, and 1440.** Headless pass required:
   HTTP 200, required media playable with expected duration ±tol, identity
   tile + heading colour ([L26](#hostile-cms-resets)), no duplicate chrome
   ([L23](#hosted-cms-no-dup-chrome)), assets loaded ([L24](#hosted-cms-assets)),
   single CMS `og:title` ([L25](#hosted-cms-owns-meta)).
3. **Fail closed.** Partial “200 OK” reports without this matrix are
   forbidden. Every acceptance row must be checked.
4. **Record video durations** from `loadedmetadata` for every `<video>`.

## Verify

- [ ] Live measure (URL or `header_measure` boxes + content widths) yields per-viewport header Δ≤1px vs `/` at 360/390/430/1440 (L36); forged `header_*_delta_ok_*` bools alone fail.
- [ ] `design_qc.py livecms report.json` fails when any required row is
      missing or not pass; passes on a complete green matrix.
- [ ] Receipt includes viewport_360/390/430/1440 plus `media_ok`/`duration_ok`
      (`n/a` if no video) and `nested_containers_0`.

## Why

Desktop eye and editor toasts miss duplicate nav and blank logos. The
headless matrix on the public URL catches them before SIGN.

<a id="lq-vs-short-dup"></a>

# L43 Long vs Short dedupe

## Use when

SIGN / schedule of any long chapter or LQ that shares a source with Shorts or Q items.

## Rules

1. **Title must differ** from every scheduled Short (normalized).
2. Same-source span overlap is allowed **only** when the long cut is a **proper superset** of the Short window **and** long duration ≥ **3×** Short duration.
3. Any other overlap → **fail closed**.
4. When a sheet still carries a full window as "Q", set dedupe start/end to the **hook** window used for long-form dedupe.

## Verify

- [ ] Dup gate inventory lists compared titles (normalized) and span math.
- [ ] Superset + ≥3× proof attached, or FAIL recorded.

<a id="memory-dump-own-shard"></a>

# Memory dump = own shard only

Field (post-.7): Designer 82/209, Coordinator 123/126, Writer 66−1, Bot-D 110/219 — own-shard expected.

Expected total is this bot's shard, not the shared/other-bot pool. Truncated
host text → required ReadTranscript fallback; receipt lists uncaptured ids.
CLI: `memory_full_dump.py --batches --expected --out --receipt`.
See CE 2026.10.31.8 DUMP card.

<a id="mixed-script-captions"></a>

# L02 Mixed-script captions

## Use when

Burned-in captions, hook lines or labels mix RTL and Latin. It extends
[D18 captions](../captions-subtitles.md) and the RTL rules in
[D23](../social-post-visuals.md).

## Rules

1. Isolate every Latin run (LRI ... PDI, or `<bdi>` in HTML). Keep Latin
   trailing `.` `!` `?` **inside** the isolate (outside paints as a leading
   `.` under `dir=rtl`, e.g. `.AI`). Arabic `، ؟` stay outside. Other Latin
   punctuation next to Arabic outside an isolate is a fail. Match question
   marks to the script: Latin `?`, Arabic `؟`.
2. Apply no-break glue (article plus word, Latin runs of 36 characters or
   fewer) before any wrapping markup such as highlight spans. If the markup
   goes in first, it silently breaks the glue and strands the article at
   the end of a line. Bind a bound article plus its following Latin into
   one RTL isolate so the article paints at the **right** of its noun.
3. Hook lines are layout units: one line each, `nowrap`, shrink-to-fit,
   2 lines at most. Refuse a third.
4. Test invisible characters by rendering them, never by reading the spec.
   A hair space (U+200A) can render at 0 px in headless Chrome. For a
   visible gap after a glued prefix, use WJ + thin space + WJ.
5. Check glyph confusables at the smallest size used (labels), not at
   caption size. A bare capital I makes «AI» read as «A|». Use a face with
   distinct I, l and 1 for small Latin text, for example
   Atkinson Hyperlegible (distinct I/l/1) for small Latin text.
6. A Latin phrase split by an RTL prefix renders scrambled. Keep it as one
   Latin run with the prefix outside it, and never leave a Latin function
   word dangling before RTL text.
7. Fix the source text (SRT or VTT), not only the render, and assert on the
   file that ships. If speech includes a bound article (`الـ` / `و`+…),
   the SRT must carry it; a missing article fails meaning even when the
   Latin noun is present.
8. Caption lint: put an Arabic comma «،», not a bare «و», between two
   Latin terms, especially in bold headings. Don't end a cue on a
   trailing filler word. Don't end a line on a bound prefix
   (و/ب/ل/ك/ف/الـ), not just a stranded article. Keep a narrow
   placeholder whitelist (فلان/كذا) so the lint does not flag them.
9. Neutral characters break isolates: ’ ‘ " - -- : touching a Latin run
   in an RTL line reorder it («It’s» shows as «s'It», «--help» as
   «help--»). Use ASCII ' inside a word, or wrap the whole run, neutrals
   included, in LRI U+2066 ... PDI U+2069. The rule covers hook and
   label text, not only SRT. Scope: isolates are for burned captions and
   HTML only, never PPTX; decks use native `rtl="1"` ([S03](../slides/slides-bidi-and-pptxgenjs.md#s03-pptx-native-rtl)).
10. «70%» showing as «%70» in an Arabic line is normal RTL order: warn,
    never fail.
11. Render CSS: `unicode-bidi: plaintext` **ignores** `dir=rtl` and takes
    base direction from the first strong character (Latin-leading lines
    go LTR). Use `unicode-bidi: isolate` + explicit `direction: rtl` + a
    leading RLM on every caption line. Line-breakers must honor author
    hard newlines; rejoining with `' '.join(t.split())` undoes wraps and
    can put verb+article+noun on one line (visual middle-article).
12. Gate bidi on cropped rendered frames at cue midpoints, never from the
    SRT string alone. False positive: reading LTR visual order of a
    correct RTL paint as “wrong.” Article **right** of Latin = correct
    RTL (read the article first).
13. Tech/loan lexicon (ASR Arabic-script misspellings): Whisper often
    paints English tech **and common loanwords** as Arabic-script
    (`فري`→`free`, `سولو`→`solo`; generic placeholders only — never brand
    names). Prefer Latin with the bound article outside the isolate
    (rule 2 / 11). Gate with `design_qc.py termlexicon` on the shipped
    SRT; extend with `--term AR=LATIN` when a new miss appears — do not
    waive by tagging alone.

14. Trailing Latin sentence punct (`.!?`) belongs inside the LTR isolate
    with the Latin run. Gate: `design_qc.py bidi` flags
    `trailing-latin-punct-outside-isolate` (PDI then `.!?`, or Latin+`.!?`
    with no isolate). Prove on hook crops: period after the last Latin
    glyph, never a leading `.AI`.

## Verify

- [ ] Script check: every Latin run is isolated; Latin trailing `.!?` sits
      inside the isolate; Arabic `، ؟` stay outside; question marks match
      their script.
- [ ] Zoom-crop each mixed line from rendered frames (not the HTML): no
      stranded article, no 0 px gap, no scrambled run; article right of
      its Latin noun when RTL.
- [ ] No hook has more than 2 lines; the smallest label passes the I/l/1
      check.
- [ ] Lint passes: «،» between Latin terms, no cue ending on a filler,
      no line ending on a bound prefix, only whitelisted placeholders.
- [ ] The shipped SRT, not only the render, carries the fixes (including
      spoken bound articles).
- [ ] Caption CSS is `isolate` + `direction: rtl` + leading RLM; no
      `plaintext`; author newlines preserved.
- [ ] `design_qc.py bidi <captions|hooks.json|labels>` passes (percent
      warnings allowed); rendered frames show no tofu.
- [ ] `design_qc.py termlexicon cues.srt` passes (no leftover Arabic-script
      tech/loan transliterations; `--term` for project extensions).

<a id="motion-graphics-gate"></a>

# L65 Motion-graphics gate

## Rule

1. **OCR vs transcript:** every rendered-frame OCR row must match the verbatim
   transcript span. Mixed AR/EN: isolate Latin runs with **U+2066…U+2069**
   (FIRST-STRONG ISOLATE / PDI). Unisolated Latin inside RTL → FAIL.
2. **Kinetic static text:** for `kind=kinetic` deliverables, FAIL any static text
   block on screen **> 3 s** or **> 6 words**.
3. **Caption onset (word-level audio):** measure each cue `start` against
   **word-level ASR / force-aligner** timings in observations (`asr_words` /
   `aligner_words` / `asr` / `asr_path`). Compute
   `|cue_start − matched_word_start|`; FAIL when **> 150 ms**. Builder-supplied
   `onset_ms_vs_speech` / `onset_ms` alone are **insufficient** and never pass
   the gate. Missing/empty ASR → FAIL (fail-closed). Same evidence class as
   L64 `--asr` / `capsync --onsets`.
4. **Transcript verified:** `transcript_manually_verified: true` required
   (checked against audio by hand).
5. **Diagrams draw-on:** diagram animation must be `draw-on` (not pop/fade).
6. **Caption lines:** each line ≤ **32 chars**; **1–2 lines** only; two-line cues
   must split at phrase boundaries (`phrase_split: true`).
7. **Share only approved deliverables:** share with the owner only after
   independent review **and** owner approval (named acceptance gate when
   applicable). Never share WIP samples. Minimal reporting = results, decisions,
   blockers — no progress chatter. Observations: `shared_with_owner` /
   `deliverable_shared` requires `reviewed` + `owner_approved` (+
   `orchestrator_accepted` when `orchestrator_acceptance_applicable`); `wip_sample_shared:
   true` → FAIL.
8. **Reviewer briefs** must list these MG checks explicitly
   (`reviewer_brief_lists_mg_checks: true`).
9. Gate: `craft_qc.py mggate <observations.json>` ([helper](../../../design-qc/scripts/motion_graphics_gate.py)).
10. Missing observations / required keys / ASR → **FAIL** (fail-closed).

## L65 follow-ups + L73 (CE 2026.10.31.7)

1. Require `asr_path` + `asr_sha256` + `asr_tool` in the gate report; reject inline
   builder `asr_words` without a path; reject `asr_source` in
   `{cue-aligned, cue_aligned, from-cues, builder}`.
2. Unmatched cue text → FAIL (no nearest-start fallback).
3. Duplicate tokens match sequentially (consume ASR hits in order).
4. Perfect 0 ms max across cues without `asr_independent_proof: true` → FAIL.

## Verify

- [ ] OCR frame text ≠ transcript → FAIL; unisolated Latin in RTL OCR → FAIL.
- [ ] Kinetic static block 4 s or 7 words → FAIL.
- [ ] Obs claims `onset_ms_vs_speech: 50` while ASR `|cue_start−word_start| > 150ms` → FAIL.
- [ ] Missing `asr_path` / `asr_sha256` / `asr_tool` → FAIL.
- [ ] Inline `asr_words` without path → FAIL.
- [ ] `asr_source=cue-aligned` → FAIL.
- [ ] Unmatched cue text (no nearest fallback) → FAIL.
- [ ] Duplicate token first-hit false-FAIL avoided via sequential consume.
- [ ] All-zero measured onset without `asr_independent_proof` → FAIL.
- [ ] Missing/empty ASR words from path → FAIL (`missing-asr-words` / `empty-asr-words`).
- [ ] Cue start aligned to ASR word within 150 ms → PASS path (builder onset field ignored).
- [ ] Caption line 33 chars → FAIL; 2 lines with `phrase_split: false` → FAIL.
- [ ] `transcript_manually_verified` absent/false → FAIL.
- [ ] Diagram `animation=pop` → FAIL; `draw-on` → PASS path.
- [ ] `wip_sample_shared: true` → FAIL.
- [ ] `shared_with_owner: true` without `reviewed` + `owner_approved` → FAIL.
- [ ] Acceptance-applicable share without `orchestrator_accepted` → FAIL.
- [ ] Missing observations file → FAIL (`missing-input`).

## Why

An MG sample passed independent review while field review found five misses
(bidi garble, static kinetic text, late captions, unverified transcript, pop-in
diagrams). Enforced observations + reviewer-brief checklist close that gap.
Caption ≤32 / 1–2 phrase lines keep kinetic type readable. Sharing only
reviewed, owner-approved deliverables — with minimal result/decision/blocker
reporting — stops WIP noise and premature acceptance. Builder-attested onset
fields false-pass the same way cue-file onset gates did (MG r2); measuring
against independent word-level ASR closes that class.

## Source

Designer field retro 2026-10-31 (MG r1 + r2 onset). Companions: L02, L39, L41, L49, L64.

## L81 NO-SELF-CLOCK (CE 2026.10.31.8)

- Onsets from audio-only ASR (`asr_path`) committed before comparison.
- `onset_method=mid_speech_voiced` (or kin) with `phrase_onset == cue_start` → FAIL.
- No measurable onset → FAIL (never 0 from a missing clock).
- Mutant: one mid-speech cue shifted +500 ms vs fixed ASR → FAIL.

<a id="mute-span-gate"></a>

# L15 Mute span gate

## Use when

A publish window uses hard mute (volume zero) for privacy, hard-amount,
or filler, and reviewers must not ship long dead air. Extends
[L06](#caption-video-qc) silence-gap rules and
[L09](#privacy-names-gate).

## Rules

1. **Per-span cap.** Each mute interval ≤ **2.0 s**. Longer → recut
   (hard-trim / contiguous alternate) or HOLD; do not mute through a
   whole clause.
2. **Cue longer than 2 s → cut, do not mute the whole cue.** If the
   privacy or hard-amount cue itself is >2 s, contiguous-cut past it
   (or a word-timestamp tight mute of the token only, still ≤2 s) plus
   SRT redact. Full-cue mute of a 3–6 s span is illegal under this gate.
3. **Total mute fraction.** Sum of mute durations ≤ **10%** of content
   duration (excluding end card). Over → recut.
4. **Mute is not a pass for text gates.** Caption/ASR name scans still
   run ([L09](#privacy-names-gate)); mute notes alone never PASS.
5. **Prefer cut or contiguous alternate** when mute would break
   coherence ([L19](#hard-cut-coherence)).

## Verify

- [ ] `design_qc.py mutespan --mutes mutes.json --content-dur D` fails a
      single span >2 s and fails when total mute / D > 0.10.
- [ ] A unit with one 1.5 s mute on a 70 s content window passes.
- [ ] BRIEF lists contiguous-cut (not full-cue mute) when the cue itself
      was >2 s.
- [ ] BRIEF / gate JSON lists mute intervals with proof timestamps.

## Why

Long mutes feel like a broken cut. Short surgical mutes hide a word;
multi-second blackouts mean the edit should have dropped the beat.

<a id="no-probe-live"></a>

# L75 NO-PROBE-LIVE

See the ChaosEngine core reference for this lesson id. Design reviewers must list
the gate on briefs when the surface applies.

<a id="no-self-clock"></a>

Never take caption onset from the cue under test; audio-only onsets committed
before comparison; mid_speech_voiced self-clock (onset=cue_start) = FAIL.

<a id="orchestrator-pre-publish"></a>

# L70 ORCHESTRATOR-PRE-PUBLISH

See the ChaosEngine core reference for this lesson id. Design reviewers must list
the gate on briefs when the surface applies.

<a id="paste-robots-noindex"></a>

# L34 Paste robots: never noindex in Code blocks

## Use when

Authoring paste HTML/CSS for a hosted builder whose Code block lands on a
public product or landing URL. Extends [L25](#hosted-cms-owns-meta) and
pairs with live crawl checks in [W16](../web-craft/seo-basics.md).

## Rules

1. **No paste robots block.** Zero `<meta name="robots" …>` (or googlebot /
   bingbot) whose content includes `noindex`, `nofollow`, or `none`.
2. **No X-Robots-Tag in paste.** Do not emit `<meta http-equiv="X-Robots-Tag">`
   or header-style `X-Robots-Tag: …` text inside the paste file or nested
   code blocks.
3. **CMS SEO owns crawl.** Indexing and follow live in the builder SEO panel
   / response headers — never in the Code-block body.
4. **Re-verify live after publish.** Public product/landing URLs must not
   carry noindex (`design_qc.py liveseo`); editor preview is untrusted.

## Verify

- [ ] `design_qc.py cmsmeta <paste.html>` fails when any robots noindex /
      nofollow or X-Robots-Tag-style directive remains; passes on a clean paste.
- [ ] `design_qc.py liveseo <https-url>` (or `--fixture`) fails when the
      published page still has noindex meta or `X-Robots-Tag`.

## Why

A pasted code block that carried noindex hid product pages from search.
Paste robots directives publish with the page; the CMS SEO panel and live
headers are the only safe place to set crawl policy.

<a id="paste-then-reverify"></a>

# L31 Paste from artifact, then re-verify

## Use when

Automating or hand-pasting into a hosted builder Code block. Reinforces
[Squarespace 7.1](../site-builders/index.md#squarespace-71-without-javascript) paste-source rule
and [L28](#live-verify-cms-embed).

## Rules

1. **Build artifact only.** Paste the full build-output file (select all /
   paste). Never paste from rendered DOM.
2. **Re-verify immediately.** After Save, run [L28](#live-verify-cms-embed)
   livecms on the public URL.
3. **No nested containers.** Nested `.sqs-code-container` (or builder
   equivalent) count must stay **0**.
4. **Toast is untrusted.** Editor success toasts are not evidence of Done.

## Verify

- [ ] Post-paste `design_qc.py livecms` green.
- [ ] Nested code-container count is 0 on the public page/source check.

## Why

GUI paste slips (partial replace, nested wrappers, wrong block) are
common. Only artifact paste plus livecms catches them.

<a id="per-cue-sync-adjudication"></a>

# L52 Per-cue sync adjudication (L39c)

## Use when

Caption sync review finds disputed cues (FA vs ASR disagree, false lead, or
silence-bridge timing). Extends [L39](#video-signoff-viewer-frames),
[L44](#caption-min-cue-independent-sync), and
[L49](#caption-sync-multimodel-consensus).

## Rules

1. **Local MMS_FA window.** Re-run forced alignment on a ±1.5 s clip around the
   cue. If the local onset snaps near `clip_start` and `|local - clip_center| > 1.0 s`,
   **discard** that hit (`discard: true`). Do not keep a snap-to-clip-start false
   positive.
2. **Reject false leads.** A hit that is the previous plate / filler (`wa`,
   prior cue's last word) is a false lead: set `false_lead: true` and
   `rejected: true` (or `discard: true`).
3. **Bridge after silence.** Timing that resumes after a mute gap must use
   **post-silence RMS rise**, never early ASR sitting in the gap. Record
   `bridge_after_silence: { "used": true, "method": "post_silence_rms_rise" }`.
4. **`adjudication.json` is SoT.** Every disputed cue needs a non-empty
   `rationale`. Gate: `design_qc.py adjudic adjudication.json`.

## Verify

- [ ] Snap-to-clip-start with `|local-center| > 1s` and no discard fails
      `snap-to-clip-start`.
- [ ] Same row with `discard: true` passes that rule.
- [ ] `false_lead: true` without reject/discard fails `false-lead-not-rejected`.
- [ ] Bridge with `method: "early_asr_in_gap"` fails `bad-silence-bridge`.
- [ ] Disputed cue without `rationale` fails `missing-rationale`.

## Why

Local FA on a short clip often locks to the clip edge. Keeping those hits
green-washes real mistimes. Explicit discard + rationale makes the dispute
auditable.

<a id="perceptual-acceptance"></a>

# L13 Perceptual acceptance

## Use when

A visual or media package is about to ship or be accepted, numeric gates
report pass (`gates_all_pass` or equivalent), metric floors are chosen or
tuned, or a reviewer would otherwise sign off from JSON alone.

## Rules

1. **Proxies ≠ perceived realism.** Embedding similarity, edge scores,
   Laplacian / MAR / MAD / EAR heuristics, and aperture↔RMS lag are
   **proxies**. They can be green on a still or clip a human rejects in
   one second. Never equate a green proxy with "looks real."
2. **Blind A/B vs real footage first.** Before reading any JSON, run a
   human blind side-by-side: generated clip vs real reference footage
   (same script window when available). Pass/fail that glance first.
3. **Perceptual fail overrides JSON.** Hard visual fails (uncanny mouth,
   warped glasses or props, identity drift, stiff/dead eyes, or any
   owner/reviewer "looks wrong") fail the package even when every metric
   is green. Residual prose in a self-review does not replace a hard fail.
4. **Metrics are floors only.** Numeric gates are minimums that catch
   crashes and vacuous runs. They never flip the ship bit. Acceptance
   still requires the human perceptual gate.
5. **NaN / missing fail closed.** Missing, `None`, or NaN gate inputs are
   **FAIL**, never a vacuous pass (for example empty mean coerced to
   `0.0` and compared to a floor). Unit-test None/NaN/missing paths.
6. **Never tune floors to pass.** Do not lower a floor so a weak package
   goes green. Raise a floor only with an identity/quality RCA and keep
   the old failing case as a regression. Tuning floors to clear a
   packaging date is forbidden.
7. **Reviewer must view output vs real reference.** Accepting
   `gates_all_pass` (or any all-green metric receipt) without a human-eye
   check against real reference footage is an invalid acceptance. The
   sign-off names that the reviewer watched the output beside a real
   reference (or recorded why no reference exists and who owned the
   perceptual call).

## Verify

- Handoff / acceptance note records blind A/B (or equivalent perceptual
  glance) **before** metric tables; metric-only ready claims fail review.
- At least one hard visual fail criterion is listed; a green JSON with a
  named visual defect is treated as FAIL in the review receipt.
- Gate code and tests show None/NaN/missing → FAIL; live receipts expose
  null counts or explicit null handling.
- Floor changes cite RCA + a kept failing fixture; no "lowered to pass
  this package" notes.
- Reviewer sign-off cites viewed output vs real reference (or the
  documented no-reference perceptual owner), not `gates_all_pass` alone.

<a id="plan-first-multi-axis"></a>

# L29 Plan-first for multi-axis visual change

## Use when

Feedback touches two or more of: colour system, identity treatment, layout
consistency, new media embeds. Extends
[design-brief-storyboard](../design-brief-storyboard.md) and core
[design-loop](../../../../harness/references/design-loop.md).

## Rules

1. **Plan before build.** Write a signed plan: goals, non-goals, shared
   page system, token table, gate list, risks, definition of done.
2. **Acceptance first.** Design acceptance (👍 or SIGN on the plan) before
   building vN. Do not patch live across axes.
3. **Cite the plan.** Build PR/branch cites the plan path/SHA.

## Verify

- [ ] Plan artifact exists and is cited in the build PR body.
- [ ] Inventory / craft index still needles `plan-first` / `V2-PLAN`-style
      path language for redesign PRs (doc harness, not a hard CI block).

## Why

Multi-axis live patches thrash. A short shared system plan unblocks a
clean SIGN.

<a id="preview-at-real-width"></a>

# L76 PREVIEW-AT-REAL-WIDTH

See the ChaosEngine core reference for this lesson id. Design reviewers must list
the gate on briefs when the surface applies.

<a id="privacy-names-gate"></a>

# L09 Privacy names gate

## Use when

A captioned talk clip, Short, or metadata pack is about to ship and must
not leak personal names or hard currency amounts. Extends
[L06](#caption-video-qc) (ASR QC) and the content-scan preflight.

## Rules

1. **Scan caption text and ASR tokens**, not mute windows alone. A gate
   that only checks that a span was muted can PASS while the SRT or
   `words.json` still carries the name. Fail closed on any residual hit.
2. **Vocatives count.** Arabic `يا` / `ياا` plus a denylisted name is a
   privacy hit even when the bare name is allowed in other contexts.
   Example (synthetic): `يا فلان` → redact to `يا [اسم]`.
3. **Denylist is project-supplied.** Pass names with `--name` (and
   optional `--vocative-only` for tokens that only count after a
   vocative). Keep real trainee / client / owner names out of ChaosEngine
   source; use placeholders like `فلان` / `Alice` in tests and docs.
4. **Mute notes never PASS alone.** A review note that says "muted 12.0–
   14.0" without a text-scan receipt is a fail. The gate must record that
   caption and ASR were scanned.
5. **Hard currency amounts** fail the same gate when present in caption
   or ASR text. Project amount patterns stay in the gate's amount-regex
   flag or in project scripts; CE ships a small currency-agnostic default.

## Verify

- [ ] `design_qc.py privacynames --srt cues.srt --name فلان` fails on
      residual `يا فلان` and passes after redaction to `يا [اسم]`.
- [ ] `design_qc.py privacynames --words words.json --name فلان` fails
      on the vocative bigram `يا` + `فلان`.
- [ ] A notes file that only lists mute windows (no `text-scan`) fails
      even when the SRT is clean: mute alone ≠ PASS.
- [ ] Lookalikes that embed a name stem inside another word do not trip
      whole-token matching. Synthetic negatives: `احسن` / `يحسنوا` must
      not match denylist `حسن`. Vocative-only positive: `يا حسن` with
      `--vocative-only حسن` fails; bare `حسن` alone does not.

## Why

Mute windows hide audio; captions and ASR still publish the name. A
vocative makes a common word into a person. Fail-closed text scan is the
only check that matches what viewers read and what search indexes.

<a id="qmark-baseline"></a>

# L12 Question-mark baseline

## Use when

A burned band or title line mixes typefaces (for example Arabic body +
Latin `?` fallback) and the trailing mark must sit on the same baseline
as the body. Extends [L02](#mixed-script-captions) and
[L07](#arabic-rtl-type-mirroring).

## Rules

1. **One typographic baseline for the whole line.** Draw body and
   trailing `?` / `؟` with the same baseline anchor (Pillow / skia
   `anchor=ls`, or equivalent "left/baseline" alignment). Never place the
   mark with a top or mid anchor that floats it as a superscript.
2. **Gate the rendered PNG**, not the draw call. Measure ink: body
   baseline ≈ median of per-glyph ink bottoms (drop deepest ~25% for
   descenders). Fail when
   `|qmark_ink_bottom − body_baseline| / line_h > 0.06`.
3. **Side follows script.** LTR → rightmost narrow glyph is the mark;
   RTL → leftmost. Pass `--direction` or a prepared sidecar when the
   frame is ambiguous.
4. **Why 6%?** Inter / Cairo ascent mismatch routinely lifts ASCII `?`
   by more than a descender; 6% of line height catches that lift without
   failing normal optical rounding.

## Verify

- [ ] `design_qc.py qmarkbaseline band.png --direction ltr` fails on a
      synthetic frame where the trailing `?` sits high, and passes when
      body and mark share `anchor=ls`.
- [ ] Same for RTL with trailing `؟` on the left.
- [ ] Contact sheet: mark bottoms align with the body baseline across
      Latin-only and Arabic bands.

## Why

Fallback fonts for ASCII `?` often have a different ascent than the
Arabic body face. Drawing both on `ls` (baseline) keeps the mark from
reading as a raised footnote; the ink gate makes the bug visible in CI.

<a id="render-freshness-sha256"></a>

# L46 Render freshness (mp4 sha256)

## Use when

A fix round after a video review FAIL claims a re-render. Extends [L04](#signed-output-release)
and [L13](#perceptual-acceptance).

## Rules

1. **New sha256 required.** The fix-round output mp4 sha256 must differ from the
   prior round's. Gate: `renderfresh` with `--prior-sha256` or `--prior`.
2. **REUSE_MP4 fails.** An env `REUSE_MP4` truthy value or `--reuse-mp4` fails
   the gate even when hashes would otherwise differ — reuse is not a re-render.

## Verify

- [ ] `design_qc.py renderfresh out.mp4 --prior-sha256 <same>` fails
      `mp4-sha256-unchanged`.
- [ ] `REUSE_MP4=1 design_qc.py renderfresh out.mp4 --prior other.mp4` fails
      `REUSE_MP4`.
- [ ] Distinct prior vs current hashes pass.

## Why

A review round that "re-renders" but ships the previous bytes cannot fix
timing, freeze, or caption defects. Hash equality (or an explicit reuse flag)
is the honest proof that no new render happened.

<a id="render-meta-rev-sha"></a>

# L50 Render meta rev/sha

## Use when

A rerender updates upload metadata or a render receipt beside the mp4.
Extends [L46](#render-freshness-sha256).

## Rules

1. **Regenerate meta on every render.** Stale meta from a prior round fails.
2. **`meta.render_rev` and `meta.sha` (or sha256) must match** the current
   output bytes / revision. Gate: `design_qc.py rendermeta`.
3. L46 still applies: mp4 sha256 must differ from the prior round; `REUSE_MP4`
   fails.

## Verify

- [ ] `design_qc.py rendermeta out.mp4 --meta meta.json` fails on sha mismatch
      or missing rev.
- [ ] Matching rev+sha passes; then `renderfresh` still required vs prior round.

## Why

Gates that trust meta without binding it to the file under review accept
renames and copy-forwards.

<a id="retain-mp4-until-public-url"></a>

# L59 Retain final mp4 until public URL proof

## Use when

Cleaning renders, closing a worktree, or deleting media after upload/schedule.

## Rules

1. **Keep the final mp4** (and its upload.meta) until a **public URL proof**
   exists (watch URL or Studio public link recorded in inventory / receipt).
2. **Deleting or losing the mp4 before proof = FAIL.** Scheduled-only without
   a public URL still requires the file retained.
3. Gate: `design_qc.py retainmp4` with observations naming `final_mp4`,
   `mp4_present`, and optional `public_url`.

## Verify

- [ ] `retainmp4` fails when `public_url` is empty and `mp4_present` is false
      or the path is missing.
- [ ] Pass when `public_url` is set, or when mp4 is still present awaiting proof.

## Why

Early cleanup after schedule left no bytes to re-upload when Studio failed or
the wrong cut went public.

<a id="review-scratch-cleanup"></a>

Reviewer copies via `git archive` to `/tmp` or detached at a pushed sha so the
delete guard allows removal without an owner code.

<a id="schedule-dup-before-rebuild"></a>

# L61 Schedule dup before rebuild/schedule

## Use when

Before assigning a rebuild, re-encode, or schedule ask for a unit that may
already exist in the live inventory / Studio library. Complements
[L57](#youtube-studio-preupload-check) (Studio receipt) and
[L43](#lq-vs-short-dup) (long vs Short).

## Rules

1. **Inventory first.** Run `design_qc.py scheduledup --inventory <live.json>
   --title TITLE [--start START --end END]` before render or schedule.
2. **Title + window.** Normalized title match with the same source window (or
   missing window on the candidate) is a dup.
3. **Fail closed.** Matches without `--allow-replace` (+ `--yt-id`) → FAIL.
4. **Missing inventory / title** → FAIL (`missing-inventory` / `missing-title`).

## Verify

- [ ] Missing `--inventory` or file → FAIL.
- [ ] Dup title+window → FAIL; clean inventory → PASS.
- [ ] `--allow-replace` without `--yt-id` → FAIL.

## Why

QA sheet "NOT scheduled" rows triggered rebuilds for units already live under
other ids. Inventory dup must run before rebuild/schedule, not only at upload.

<a id="signed-output-release"></a>

# L04 Signed-output release

## Use when

A pipeline already has approved (signed) or scheduled outputs and a
visual or gate change is coming. It pairs with
[D20 delivery QC](../delivery-qc.md) and the
[runbook](../pipelines/runbook.md).

## Rules

1. Visual changes ship behind one opt-in flag, and the batch driver sets
   that flag by default for new items. With flags off the output stays
   byte-identical: file md5, audio md5 and `framemd5` match a signed
   output.
2. Gates (checks, not pixels) may tighten globally. Re-run them on every
   signed item as an audit, and never re-render a signed or scheduled item.
3. Every fix needs a repro test that failed before the fix, a throwaway
   proof render (with a temp name), and a before/after crop.
4. Self-review before asking for sign-off: frames from 0-4 s at 10 fps, a
   contact sheet, and the hook-end, video-end and first-cue-after-card
   frames. Mid-answer silence must meet the **≤0.45 s soft target**
   (`silencegap --target 0.45` with no soft warnings; prefer **≤0.40 s**
   mid-gap when splicing) before handoff —
   do not send a near-limit 0.57–0.60 s gap for review. Any **self-flagged
   doubt** (script form vs Latin, lexicon gap, modality risk) must be
   **fixed before handoff** — do not ask the reviewer to decide. Gate:
   `design_qc.py opendoubt SELF-REVIEW.md`.
5. Read pinned inputs with `git show <sha>:<path>`. Scripts are
   all-or-nothing, and rewrites preserve file conventions (for example
   CRLF).
6. On an audio-only relock, re-gate only the cues that changed. A
   transcript-diff waiver needs 0 SRT errors.
7. Never run headless-Chrome renders in parallel on one shared profile.
   One Short active at a time: build → self-review → accept → native
   schedule before starting the next clip. Parallel renders on a shared
   Chrome profile lose hand-fixed SRTs.
8. **G16 Shorts description:** METADATA `## Description` is exactly four
   lines — no freeform paraphrase, no invented spliced-out speech:
   (1) `مقطع من الـ Q&A: ` + **same** Title string (≤70);
   (2) `الإجابة كاملة: ` + canonical
   `https://www.youtube.com/watch?v=<VIDEO_ID>&t=<START_SECS>s`;
   (3) project site URL; (4) project hashtag line. Gate before handoff:
   `design_qc.py metadatadesc METADATA.md --site <url> --tags "<tags>"`
   (write `qc/<rev>/metadata_desc_gate.json`).
9. **G21/G22 title polarity + kept binding:** token presence ≠ meaning.
   Per title segment (split on —), source-cue negation lemmas stay in
   that segment. G22: ordered content-token match ⊆ kept spans
   (complement of `--splice`); claim must not live only in a cut.
   Gate: `design_qc.py titlepolarity --title T --srt cues.srt`
   `[--words W --splice a-b]` (or `--metadata`).

## Verify

- [ ] With flags off, the three md5 checks match a signed output.
- [ ] Every signed item was audited with the new gates, and none was
      re-rendered.
- [ ] A relock re-gated the changed cues; any waiver shows 0 SRT errors.
- [ ] Each fix links its red repro, its proof render and its before/after
      crop.
- [ ] Only one Short is in flight through schedule; no parallel Chrome
      profile renders.
- [ ] `silencegap --target 0.45` shows no soft warnings before handoff (prefer ≤0.40)
- [ ] `txdiff … --words-raw` reports normalized + ASR exact-raw (G20)
- [ ] `orthography` passes on title/short/hook/SRT (G19)
      (hard >0.6 s already FAIL).
- [ ] `design_qc.py opendoubt SELF-REVIEW.md` passes (no open self-flagged
      doubts).
- [ ] `design_qc.py metadatadesc METADATA.md --site … --tags …` passes
      (exact 4-line desc; site/tags are project fill-ins).
- [ ] `design_qc.py titlepolarity --title … --srt … [--words … --splice …]`
      passes (G21 polarity; G22 claim ⊆ kept when words given).

<a id="signed-renders-store"></a>

# L62 Protected signed-renders store

## Use when

Orchestrator SIGN of a media unit that has a final mp4 (and companions).
Extends [L54](#checkpoint-generated-assets) and
[L59](#retain-mp4-until-public-url).

## Rules

1. **Copy on SIGN.** `cp -a` mp4 (+ srt/thumb/meta) →
   `signed-renders/<UNIT>/` under the workspace root and write `SIGNED.json` with unit,
   sha256s, sign commit, render_rev, signed_at (owner TZ label).
2. **Never-touch.** Path segment `signed-renders` is delete-guard never-touch
   (no owner code unlock for deletes inside it).
3. **Bit-exact reuse.** Rebuild asks that match a signed sha need no re-review.
4. **Personal names out of repo text.** Unit ids only in receipts.

## Verify

- [ ] `delete_guard.never_touch(.../signed-renders/...)` returns never-touch.
- [ ] L39 / cleanup-at-close checklist names the store.
- [ ] Missing signed copy before schedule when policy requires it → FAIL note.

## Why

Signed finals lived only under gitignored `renders/` and were deleted in
cleanup, forcing bit-exact rebuilds.

<a id="signed-script-header"></a>

# L55 Signed script header

## Use when

A script receives design sign-off before shot generation.

## Rules

1. On sign-off, set the script header to **signed** (status field or
   `<!-- signed: <role> <ISO-date> -->` near the top). Do not leave an
   unsigned header after the sign-off message.
2. Wardrobe / shot generation gates that require a signed script fail when the
   header is still unsigned.

## Verify

- [ ] After a sign-off edit, the script file contains an explicit signed marker.
- [ ] A render brief that cites an unsigned script is rejected.

<a id="spoken-lock-scope-words"></a>

# L41 Spoken-lock titles keep scope words

## Use when

Titling a cut that is ear-locked to a spoken answer frame (Q&A, long-form chapter).

## Rules

1. Keep the **scope noun phrase** the speaker used (or clearly meant). Do not collapse to a shorter hypernym.
2. Examples of keep → do-not-collapse: penetration testing → testing; test design → testing; agentic testing → testing; software engineering → engineering.
3. Near-title similarity gates are **not** enough; scope is a separate check.
4. Gate: [`title_scope_gate.py`](../../../design-qc/scripts/title_scope_gate.py) `check --title T --srt answer.srt` — every scope noun from the title must appear in the answer SRT topic text.

## Verify

- [ ] Title quotes the scope phrase next to the transcript/ASR proof (or ear-lock note).
- [ ] `title_scope_gate` PASS on final title + answer SRT.
- [ ] Indep review re-checks scope, not only similarity.

<a id="talk-edit-and-layers"></a>

# L03 Talk edit and layers

## Use when

A talk or Q&A clip is being tightened, or overlays change over footage.
It extends [D13 cutting](../cutting-pacing.md) and
[C08 overlays](../craft/graphical-overlays.md).

## Rules

1. Pause tightening for talk: cut dead air longer than 0.8 s, with max 2 cuts, at pauses, never mid-word, 30 ms crossfade
   (an audio crossfade at each splice). Keep 0.2 s margins and start the card on a whole
   frame. Keep the 200-300 ms rule for fast edits only.
2. No mid-sentence jump cuts: cut only at pauses between thoughts.
3. Captions and word timestamps stay in pre-cut time and the renderer
   retimes them. Checks that measure a span need the pre-cut length.
4. End on a complete thought, with the cut on an RMS dip after the last
   word. Confirm it by listening to a short snippet.
5. ASR on code-switched audio: use 2 or more models plus the source text as
   evidence. A word that overlaps a cut takes its end time from RMS. ASR
   diffs are review evidence; waivers are human decisions recorded in the
   review file.
6. Crossfades between two overlays show what is under them at mid-fade.
   Make the persistent element (panel plus label) an opaque base and fade
   only what changes.
7. Burned-in source banners: mask (blur) the rows rather than re-cropping
   the frame.
8. End card: append it after the content span; it never overlaps speech.
   Fade the span audio out over 0.3 s and hold the panel through the fade.
9. Big content jumps (a splice that removes a long bridge, ≫ a pause)
   need a **soft transition**: keep the 30 ms audio crossfade and add a
   short zoom punch-in (~0.4–0.8 s after land) or another soft mask so
   the cut does not read as a glitch. Prefer keeping 1–2 bridge sentences
   when length allows. Gate: `design_qc.py softjump plan.json`.
10. Antecedent check before splice lock: scan the kept span for pronouns
    and epithets; ensure the referent noun/setup remains (or rewrite so
    the referent is self-contained). See also [L06](#caption-video-qc).
11. **G17 per-splice land:** for each cut `a-b`, the first cue at/after `b`
    must not open on a dangling binder pronoun (`هو`/`هي`/`ده`/`دي`/…). A
    binder noun must sit in **kept-prior** speech (cues ending ≤ `a`).
    Same-cue Latin after `هو` does not bind. Prefer extending the cut or
    landing on a self-contained opener. Gate:
    `design_qc.py antecedent pre.srt --splice a-b,c-d --noun <she> --noun-ho <he>`
    (`--noun` = هي/دي/ده class; `--noun-ho` = هو/هم class; project lists stay out of CE).

## Verify

- [ ] Every splice falls on a pause of more than 0.8 s, between sentences;
      there are no more than 2 per Short, none mid-word,
      each with a 30 ms audio crossfade.
- [ ] The last frame plays after the last word, on an RMS dip; checked by
      ear.
- [ ] A frame at the midpoint of each overlay crossfade shows no
      see-through panel.
- [ ] Per-frame fade check: the end card starts after the last word, the
      audio fades over 0.3 s, and the panel is held on every fade frame.
- [ ] `design_qc.py softjump plan.json` passes for every big jump (soft /
      punch-in / crossfade flagged when `removed_s` is large).
- [ ] Antecedent check passes on the kept span after every splice.
- [ ] `design_qc.py antecedent pre.srt --splice … --noun … --noun-ho …`
      passes (G17; class-matched binders; no dangling land opener).

<a id="title-punct-by-script"></a>

# L11 Title punct by script

## Use when

Metadata title or description (or a burned title band) asks a question and
mixes Latin and Arabic scripts. Extends [L02](#mixed-script-captions)
rule 1 ("match question marks to the script") for **metadata**, not only
burned captions.

## Rules

1. **Latin-script string → ASCII `?` (U+003F).** An Arabic `؟` on an
   all-Latin title fails (example: `How to test this؟` → use `?`).
2. **Any Arabic letter → Arabic `؟` (U+061F).** An ASCII `?` on an Arabic
   or RTL title fails and also reorders under `dir=rtl`.
3. **Strip URLs before judging.** `watch?v=` must not trip the Latin `?`
   rule. Gate on title/desc body after URL removal.
4. **Description lines that embed the title** must carry the **title's**
   expected mark on that substring, even when the line starts with an
   Arabic prefix (G16-style templates).
5. **Bands already follow** [L02](#mixed-script-captions) /
   script-aware prepare; this gate covers METADATA title + description.

## Verify

- [ ] `design_qc.py titlepunct --title 'How to test this؟'` fails; the
      same with ASCII `?` passes.
- [ ] `design_qc.py titlepunct --title 'ازاي نختبر ده?'` fails; with `؟`
      passes.
- [ ] `design_qc.py titlepunct --metadata METADATA.md` passes when title
      and embedded title-in-desc share the script-correct mark; URLs with
      `?` do not fail.

## Why

Viewers and platforms show the metadata string, not the band PNG. A Latin
title with `؟` looks like a font bug; an Arabic title with `?` jumps to
the wrong side under RTL. Matching the mark to the script keeps title,
band and description consistent.

<a id="uncaptioned-speech"></a>

# L64 Uncaptioned speech coverage

## Rule

1. Every ASR speech span with duration **≥ 300 ms** must be covered **≥ 50%**
   by human cues that set JSON **`human: true`**. Non-hall text **without** the
   flag does **not** count as coverage.
2. Gate: `craft_qc.py uncaptionedspeech --cues cues.json --asr asr.json` ([helper](../../../design-qc/scripts/uncaptioned_speech.py)).
3. Missing cues or ASR input → **FAIL** (fail-closed).
4. Hall / non-speech cue text (`[music]`, applause, filler) does not count as coverage.
5. **Human predicate (vs L63):** L64 coverage uses JSON `human: true` only
   (`human_cue.is_human_json_cue`). ASS Style/Name `Human` is **L63-only** and
   does not satisfy L64 — see [karaoke-human-frag](#karaoke-human-frag) and
   `human_cue.human_predicate_note()`.

## Verify

- [ ] Speech span 500 ms with no overlapping human cue → FAIL.
- [ ] Speech span 500 ms with ≥50% overlap by cue with **`human: true`** → PASS.
- [ ] Non-hall cue **without** `human: true` overlapping the span → FAIL (does not cover).
- [ ] Missing `--cues` / `--asr` file → FAIL (`missing-input`).
- [ ] Hall-only cues do not cover speech spans.

## Why

Uncaptioned speech shipped past phrase-only karaoke checks when ASR heard
talking but human cues left a hole. Coverage against ASR is the gate. Doc must
name the `human: true` JSON flag so H-DOC-CLAIM holds.

Shared helper: [`human_cue.py`](../../../design-qc/scripts/human_cue.py).

## Source

Designer field retro 2026-10-31 (designer-workspace coverage helper, ported
project-neutral). Companions: L35, L44, L63, L39.

<a id="video-caption-handoff"></a>

# L35 Video caption handoff QC

## Use when

A talk, long-form chapter, or captioned short is ready to sign. Extends
[L06](#caption-video-qc), [L15](#mute-span-gate),
[L17](#caption-micro-gap-snap) and [D15](../audio-mix-loudness.md) /
[D20](../delivery-qc.md).

## Rules

1. **Human-corrected captions, not raw ASR karaoke.** Burn-in must come
   from an ear-checked transcript. Pass `--attestation` affirming
   `human-corrected`. Word-level karaoke (mostly one- or two-token cues
   under ~0.45 s) fails `askaraoke` even with attestation; unattested
   phrase dumps also fail.
2. **Script filter.** Expected scripts only (default Arabic + Latin).
   Fail unexpected-script garbage (CJK, Cyrillic, Thai, Devanagari,
   emoji/symbol-only plates) and filler loops (same token ×3+). Gate:
   `scriptfilter`.
3. **No caption hole over speech.** While speech is present (including
   bursty talk), a caption gap longer than **3.0 s** fails. Measure
   speech with RMS union overlap, not cue math alone. Gate:
   `speechcuegap`.
4. **True peak ≤ −1 dBTP.** Measured `ebur128` true peak must be ≤
   **−1.0 dBTP** on the final mix (`loudness --max-peak -1`). A render
   receipt claiming loudnorm is not enough.
5. **Output fps equals source fps.** Keep source rate (59.94 stays
   59.94; do not silently drop to 30 or 60). Gate: `fpsmatch`.
6. **Spell-check on-screen VFX text.** Motion-graphic labels and
   overlays are lexicon-checked; near-miss typos (≤2 edits) and
   unknown/Arabic tokens fail by default. Gate: `vfxspell`.
7. **First spoken word not clipped.** Audio onset versus the first
   caption must not open on a truncated fragment inside a 0.15 s early
   window. Gate: `onsetclip`.

## Verify

- [ ] `design_qc.py askaraoke cues.srt --attestation note.txt` fails
      karaoke and unattested phrases; passes attested phrase cues.
- [ ] `design_qc.py scriptfilter cues.srt` fails CJK / emoji / 3× filler;
      passes clean Arabic/English.
- [ ] `design_qc.py speechcuegap media.mp4 --cues cues.srt` fails a >3 s
      hole over bursty speech; passes when the hole is silence or covered.
- [ ] `design_qc.py loudness final.mp4 --max-peak -1` passes (true peak
      ≤ −1 dBTP).
- [ ] `design_qc.py fpsmatch out.mp4 --source src.mp4` passes when rates
      match within 0.01.
- [ ] `design_qc.py vfxspell labels.txt --lexicon lex.txt` fails a
      two-edit typo / unknown; passes spelled labels.
- [ ] `design_qc.py onsetclip media.mp4 --cues cues.srt` fails a clipped
      open (incl. ~0.06 s); passes a padded full first phrase.

## Why

Raw ASR karaoke, foreign-script garbage, and caption blackouts over
speech make a chapter unreadable. Measured true peak, matched fps,
spelled VFX, and a clean open are the handoff bar—not self-reported
render flags.

<a id="video-signoff-viewer-frames"></a>

# L39 Video sign-off: viewer frames + regression gates

## Use when

A talk chapter, Short, podcast clip or other captioned video is about to be
**SIGN**ed, scheduled or uploaded. Extends [L02](#mixed-script-captions),
[L06](#caption-video-qc), [L13](#perceptual-acceptance),
[L14](#band-coverage-gate), [L35](#video-caption-handoff) and
[V07](../video-craft/video-craft-cards.md#v07-shorts-safe-area-and-caption-groups).

## Rules

1. **Viewer frames beat hashes.** Signing from sha256 / ffprobe / MAD /
   chrome-title-match / gates.json alone is invalid. The reviewer must open
   a contact sheet of **≥1 full-resolution frame per 5 s** of content (plus
   first 3 s and last 3 s before end-card) and reject anything a phone-sized
   viewer cannot read.
2. **No non-viewer on-screen text.** Reject production meta, debug, prompts,
   placeholders and editor notes (examples: `HEAVY VFX`, `TODO`,
   `PLACEHOLDER`, `lorem`, `DEBUG`, raw brief lines). Gate: `nonviewertext`
   scans text/ASS/SRT/JSON/HTML exports only (**no OCR**). An empty or
   image-only directory fails closed (`no-text-inputs`) — export chrome or
   ASS text first. Brand wordmark and the locked ear-lock title may stay;
   genre/meta chrome that reads as instructions fails unless explicitly
   allow-listed with `design-qc: allow` on that line.
3. **No stacked timed captions.** Gate `captionlayers` fails overlapping ASS
   Dialogue times, more than one muxed subtitle stream, or burn-in plus soft/
   sidecar captions both enabled in a manifest. It does **not** read the ASS
   `Layer` column or detect two time-disjoint burned systems — catch those
   with the contact-sheet eye check (rule 1). YouTube auto-captions/dub on
   the watch page are a **post-upload** check: open the watch page with
   captions off and confirm no second readable layer.
4. **Mixed-script isolates must survive to the burn format.** Every Latin run
   inside an RTL caption/hook/label line needs LRI…PDI (or HTML `<bdi>`).
   Gate: `bidisolate` (and existing `bidi` for neutrals). **Do not strip
   isolates** in the renderer "because ASS is weak" without a proven
   substitute that still passes `bidisolate` on the **shipped** caption
   file and a cropped-frame check (L02 rule 12).
5. **Caption alignment fits the band.** Two-line cues must fit the karaoke
   / lower-third band (fontsize × lines × leading ≤ band height − pad).
   Gate: `asscapfit` resolves **each Dialogue's Style** Fontsize (multi-style
   karaoke included) + `\\N` count vs `--band-h`.
6. **Safe area + phone legibility.** Text inside platform safe zones; caption
   ink readable when the frame is scaled to ~390 CSS px wide.
7. **Standard review brief (mandatory).** Every video sign-off / independent
   adversarial review brief **must** include the block below and attach the
   gate JSON receipts. A SIGN without those receipts is void.

### Review-brief block (copy into every video SIGN brief)

```text
## L39 viewer acceptance (mandatory)
- [ ] Contact sheet: ≥1 full-res frame / 5s + first 3s + last 3s (content)
- [ ] design_qc.py bidisolate <cues|ass|srt|hooks>
- [ ] design_qc.py bidi <cues|ass|srt|hooks>   # neutrals / trailing punct
- [ ] design_qc.py captionlayers <ass|mp4|manifest.json>
- [ ] design_qc.py asscapfit <file.ass> --band-h <px>
- [ ] design_qc.py nonviewertext <chrome.txt|ass|srt|dir-of-text>  # no OCR; empty/image-only dir or direct PNG fails
- [ ] Reject any on-screen text not intended for viewers
- [ ] No overlapping ASS Dialogue times / burn+soft both on; legible at phone size
- [ ] Safe-area check; after upload: watch page with captions OFF
- [ ] When wardrobe/sync/meta apply: wardrobe / capsync (L49 or L44 --single-model) / rendermeta
- [ ] Disputed sync cues: design_qc.py adjudic adjudication.json (L52)
- [ ] Digital-human / avatar claiming the subject: design_qc.py likenessvoice <mp4> --observations <json> (L56)
- [ ] Likeness: fresh independent reviewer, blind side-by-side vs real photo/video refs; any doubt = FAIL
- [ ] Voice: same reviewer, blind vs real reference audio; any doubt = FAIL; no SIGN without both
- [ ] Rerender: design_qc.py rendermeta <mp4> --meta upload.meta (L50; regen every render)
- [ ] Before slotting extend/LQ: design_qc.py extendfeas <inventory.json> (L51)
- [ ] Sync: independent anchors + frozen METHOD.md fixed sample set (L49/L44 + L53)
- [ ] Wardrobe: per-button samples when spec.buttons present (L48)
- [ ] Before YouTube upload: design_qc.py ytprecheck --observations <json> (L57)
- [ ] After schedule/upload: design_qc.py ytidbackfill <inventory.json> (L58)
- [ ] Retain final mp4 until public URL: design_qc.py retainmp4 --observations <json> (L59)
- [ ] Before rebuild/schedule: design_qc.py scheduledup --inventory <live.json> --title <t> (L61)
- [ ] On SIGN: copy finals to signed-renders/<UNIT>/ under the workspace root (L62 never-touch)
- [ ] Human ASS cues: craft_qc.py karaokehumanfrag <ass> (L63)
- [ ] Uncaptioned speech: craft_qc.py uncaptionedspeech --cues cues.json --asr asr.json (L64)
- [ ] Likeness refs carry real-source provenance (L60); AI kinds FAIL
Receipts: attach the JSON stdout of each design_qc command.
Metric-only / hash-only SIGN is a FAIL even when prior FAIL items closed.
```

## Regression inheritance (why old fixes missed batch1)

| Defect | Where the old fix lived | Why worker/reviewer did not inherit it | Delegation cause? |
| --- | --- | --- | --- |
| Mixed-script bidi (LRI…PDI) | CE L02 + `design_qc.py bidi` (neutrals only); Shorts `shorts-pilot/*/tools/render_r2.py` + `caption_qa.py` keep isolates | Podcast `render_vfx_chapter.py` **strips** LRI/PDI before writing ASS; `bidi` never required isolates and did not scan `.ass` | Yes — builder lane used podcast script defaults; reviewer brief checked chrome title string, not `bidisolate` |
| Caption alignment / stacked lines | V07 / L06 frame midpoints; Shorts caption_qa line rules | No ASS band-fit gate; two-line Fontsize 36 in BAND_H=130 looked "stacked" on phone; contact sheets existed but sign-off Read focused on title pill crops | Yes — reviewer trusted chrome/title region, not full lower-third legibility |
| Stacked caption layers | L03 mask burned banners; V07 pre-placement scan; L14 band coverage | No `captionlayers` gate; YouTube auto-captions/dub after language=Arabic can add a soft layer on the watch page; brief never required post-upload watch-page check | Partially — render miss + upload settings; review of render ≠ review of what YouTube plays |

## Verify

- [ ] `design_qc.py bidisolate cues.srt` fails RTL+Latin without LRI; passes with LRI…PDI; bare digits in RTL pass.
- [ ] `design_qc.py captionlayers clip.ass` fails overlapping Dialogue times; passes clamped cues.
- [ ] `design_qc.py asscapfit clip.ass --band-h 130` fails oversized karaoke Style even when Default is tiny; passes fitting Style.
- [ ] `design_qc.py nonviewertext chrome.txt` fails `HEAVY VFX` / `TODO` / `PLACEHOLDER`; empty/image-only dir **and direct PNG file path** fail closed; brand lines pass.
- [ ] SIGN receipt quotes the review-brief block and attaches gate JSON.

## Why

Batch1 podcast chapters passed independent adversarial SIGN on hashes,
duration, chrome-title-vs-prior-FAIL and upload meta, then the owner rejected
visible nonsense chrome and unreadable stacked captions. Lessons and Shorts
gates already knew the fixes; they were prose or another pipeline's defaults,
not hard fails on the podcast path or in the independent sign-off brief.

<a id="viral-pacing-flag"></a>

# L21 Viral pacing FLAG

## Use when

A `type=viral` Short has a long content window and the ear-locked title
claim (punchline) lands late. Extends [D13](../cutting-pacing.md) and
[L19](#hard-cut-coherence); does not replace privacy or silence gates.

## Rules

1. **Advisory FLAG, not FAIL.** When `punchline_at / content_dur` exceeds
   the threshold (default **0.65**), record a pacing **FLAG**. Do not
   REJECT a privacy-clean viral on pacing alone until a hard gate ships.
2. **Viral only.** `type=qa` / other types PASS this check (N/A).
3. **Punchline = ear-locked title claim.** Use the absolute second where
   the spoken title claim starts; do not confuse sparse mid-SRT with
   silence — cross-check silence / SRT gaps separately.
4. **Schedule may demote.** A FLAG may go last in upload order; optional
   tighter contiguous cut is a later edit, not a SIGN block.

## Verify

- [ ] `design_qc.py viralpacing --content-dur D --punchline-at T --type viral`
      returns `status=flag` (exit 0) when `T/D > 0.65`.
- [ ] Same inputs with `T/D ≤ 0.65` return `status=pass`.
- [ ] `--type qa` returns `status=pass` even when `T/D` is late.
- [ ] Review JSON records `punchline_rel` and `content_dur`.

## Why

A long viral with a late payoff can still be publishable. Blocking on
pacing alone trades a clean privacy cut for a taste call. FLAG keeps the
signal without a hard reject.

<a id="visual-first-approach"></a>

# L08 Visual-first approach

## Use when

A visual or media pipeline is being chosen or iterated (talking avatar,
lip-sync, drive-footage overlay, talk edit, generated stills), or numeric
QC is about to declare a pass ready for owner review.

## Rules

1. **Approach prototype first.** Before multi-pass work, ship one cheap
   visual prototype and get an **owner glance**. Do not lock an approach
   (for example mouth-inpaint on old drive footage) across five numeric
   passes. A dead-end approach fails early on looks, not after metrics.
2. **Visual / human gate first.** Numeric metrics (lip correlation,
   face-embedding similarity, speaker-embedding similarity, motion MAD,
   loudness, length) are **secondary**. They may pass while the picture
   is still a fail (owner ~2–4/10). Never call a render ready for
   handoff on metrics alone; require a human/visual gate with frame
   evidence (contact sheet or timed strips). For acceptance, blind A/B
   vs real reference, floors-only metrics, NaN fail-closed, and reviewer
   eye-check rules, see [L13 perceptual acceptance](#perceptual-acceptance).
3. **AV lag sign by sweep.** Prove lag direction and magnitude with a
   delay sweep (grid of offsets, pick best by both metric and ear/eye).
   Do not guess the sign or a single delay from one trial.
4. **Checkpoint long media jobs.** Keep a durable `PROGRESS.md` (or the
   host checkpoint ledger) with a `Resume at:` line so box reboots do not
   drop job progress. Pair with [bot-entry](../../../../harness/references/bot-entry.md)
   session checkpoints.

## Verify

- A written approach note names the prototype path, the owner glance
  result (pass / fail / change approach), and the date before pass 2+.
- Handoff packages include visual evidence (frames/strips) **and** numeric
  QC; numeric-only ready claims fail review.
- Lag fix notes cite the sweep table (offsets tried, metric + visual pick),
  not a single guessed delay.
- `PROGRESS.md` (or equivalent) updated this session with `Resume at:`.

<a id="web-ui-gate"></a>

# L66 WEB-UI-GATE

See the ChaosEngine core reference for this lesson id. Design reviewers must list
the gate on briefs when the surface applies.

<a id="youtube-studio-preupload-check"></a>

# L57 YouTube Studio pre-upload check

## Use when

About to upload or schedule a Short, LQ, or chapter. Extends
[L40](#youtube-upload-language-order) and [L43](#lq-vs-short-dup).

## Rules

1. **Content-library receipt first.** Before committing a new upload, record a
   content-library receipt that the normalized title (and source / render id
   when known) was checked against already-listed items.
2. **Existing item = FAIL** unless the brief explicitly records
   `allow_replace` with the existing `yt_id` and owner approval. Silent
   re-uploads that create duplicate Shorts are forbidden.
3. Gate: `design_qc.py ytprecheck` with an observations JSON proving the
   check ran (`queried: true`) and listing `matches`.

## Verify

- [ ] `ytprecheck` without observations / without `queried: true` fails.
- [ ] Non-empty `matches` without `allow_replace` + matching `yt_id` fails.
- [ ] Empty matches + queried passes.

## Why

Uploading without a content-library receipt created duplicate Shorts that
inventory and L43 could not see until too late.

<a id="youtube-upload-language-order"></a>

# L40 YouTube upload language order

## Use when

Uploading a talk / podcast / long-form cut in YouTube Studio (native scheduler only).

## Rules

1. Order: **upload** → set **video language** in the YouTube Studio upload form (target locale, not Auto-detect) → **schedule** → Details: set **title/description language** → **save** → **captions**.
2. Setting the video language may auto-add an English dub / auto-dub row — **expected**; leave it.
3. Description line 1 equals the locked title. Audience: not made for kids unless the owner says otherwise.
4. Long-form uses the series playlist — never a Shorts playlist.

## Verify

- [ ] Pack / checklist shows video language + title/description language set explicitly.
- [ ] Auto-dub row present or noted; not deleted as a defect.
- [ ] Desc L1 == title; schedule slot in the agreed timezone.

