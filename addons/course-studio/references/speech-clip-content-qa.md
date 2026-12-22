# Speech-Clip Content QA & Meaning-Preservation Gate

Governs spoken-content integrity and edit semantics for short-form clips cut from recorded speech (lectures, talks, podcasts, demos). Complements frame-level video QA (`addons/design-skills/scripts/uncaptioned_speech.py` and `craft_qc.py uncaptionedspeech`) and provenance checks (`addons/design-skills/scripts/c2pa_provenance.py`).

## Rules

1. **Filter publishable speech before rendering.** Exclude private names, prices, sensitive session data, and harmful comparisons before investing in renders or captions. If the forbidden beat is the core point of the clip, drop the clip instead of forcing a misleading salvage.
2. **Rescan every surviving window after any trim or mute.** Redacting subtitle text does NOT remove spoken private audio. After editing, rescan all kept windows — never only the edited line.
3. **Cut on word timestamps of the kept audio.** Avoid coarse event boundaries that cause clipped syllables, dangling clauses, or orphan pronouns.
4. **Titles must preserve meaning.** Check negation and subject/predicate attachment directly against the kept speech. Token overlap between title and transcript never proves truthfulness after a splice.
5. **Keep RAW and normalized ASR transcripts separate.** Diff-classify discrepancies; never normalize away real ASR errors just to pass a gate. Run one planned full transcription pass, then only justified slices, caching accepted audio and proofs.
6. **Gate metadata independently.** Verify title, description, and source-time linkage in their own gate so metadata-only fixes do not trigger unnecessary video re-renders.
7. **Cap hard-mute spans.** Keep every hard mute `<= 2 s` per span and `<= 10%` of total clip duration. Longer removals require a contiguous cut or recut instead of dead silence.
8. **Use the right loudness meter & verify post-upload captions.** Measure whole-file integrated loudness and true peak (never mistake a windowed peak meter for whole-file compliance). Inspect full caption frames at least every `5 s` plus first/last content edges (single visible caption layer, phone-width legible, no debug labels, bidi-isolated). Post-upload, inspect the live watch page with platform captions **OFF** to catch double caption layers or unwanted auto-dubs.

## Verification Checklist

- [ ] RAW and normalized ASR transcripts both saved and diff-classified.
- [ ] Every hard-mute span `<= 2 s`; total mute time `<= 10%` of clip duration.
- [ ] Title negation and subject/predicate match kept speech verbatim.
- [ ] Whole-file integrated loudness + true peak pass brief targets; post-upload watch page (captions OFF) shows one clean caption layer.
