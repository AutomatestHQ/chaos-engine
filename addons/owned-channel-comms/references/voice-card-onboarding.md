# Empirical Multi-Channel Voice Card Onboarding

Build `user_paths.config_dir() / "voice-cards" / "<name>.json"` and `VOICE-CARD.md` once from 15-30 real owner-authored writing samples across >= 3 channels (`--out` / `--out-root` overrides the output location when needed).

## Onboarding Steps

1. Collect 15-30 writing samples (JSON/JSONL with `channel` + `text`, or a folder tree of channel subdirs).
2. Run:

```bash
python3 addons/owned-channel-comms/scripts/extract_voice_card.py \
  --name default --kind personal \
  --samples-dir <private-samples-dir> \
  --banned-words "synergy,delighted" \
  --signature-phrases "ship the proof" \
  --corrections "Keep paragraphs <= 2 sentences"
```

3. Review the generated `VOICE-CARD.md` and calibrate:
   - `banned_words`: enforced as hard failures by `preflight.py`.
   - `banned_openers`: opening-line phrases blocked by `validate_voice_profile` (`banned-opener`).
   - `allow_bilingual_tech_tokens`: when `true`, allows embedded technical Latin tokens inside Arabic sentences without triggering `rtl-ltr-direction` while still enforcing `detect_bilingual_punctuation_bugs` (`arabic-ascii-question-mark`: Arabic questions must end in `؟`, not ASCII `?`).
   - `signature_phrases`: preferred lexical anchors.
   - `corrections`: editorial rules refined over time.

## Edit-Diff Learning Loop

After editing any draft, feed `(draft, edited)` back to extract lexical/tone deltas and update candidates:

```bash
python3 addons/owned-channel-comms/scripts/extract_voice_card.py \
  --learn-diff draft.md edited.md --profile .chaos-engine-user/voice-profiles/default.json
```
