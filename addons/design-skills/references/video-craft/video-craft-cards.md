# Video-craft cards V07–V10 (Shorts, Review, Grade & Captions)

Consolidated video-craft cards. Load the matching D-card or craft card ([C11 social video](../craft/social-video.md), [D18 captions](../captions-subtitles.md)) first.

## V07 Shorts safe area and caption groups

### Use when
A vertical Short (1080x1920) gets text, captions or cards. Extends [C11 social video](../craft/social-video.md), [D18 captions](../captions-subtitles.md) and [L06](../lessons/index.md#caption-video-qc).

### Rules
1. **UI map in px:** nothing in the top 168 px; every word inside y 168-1330; below 1330 px decoration only; no text under the right action rail (its width depends on the platform: measure it). This px map is the sole 9:16 title-safe gate. D08's percentage table is for planning and other aspects only — never run a second conflicting 9:16 margin.
2. **Frame 0 is the thumbnail and the hook:** a face, the result or one bold line on screen; never black, never a logo. Captions start 0.1-0.3 s in; a cue at exactly 0 s looks pre-existing.
3. **Portrait type** is larger than landscape (titles about x1.35); nothing meant to be read under 28 px; a claim line holds about 5 English words: cut words, never shrink.
4. **Caption group size by energy:** 2-3 words high energy, 3-5 conversational, 4-6 calm. Break at a sentence end, a pause of 150 ms or more, or the word limit. One group visible at a time.
5. **Hard kill per group:** fade 0.12 s, then hide it at its end, so no stale group stays on screen.
6. **Fade the group or its words, never both:** the opacities multiply and read as a pop.
7. **Blend by brightness behind the text (0-255):** under 60 `screen`, 60-180 `overlay`, over 180 `normal` with opaque colour. Plain subtitles over 60 get a text-sized 30-40% scrim, never a full-width bar.
8. **ASR guards:** drop words that start inside a final silence (`silencedetect=noise=-35dB:d=0.6`); more than 20% `♪` or `` tokens means the transcript failed: rerun a larger model. Match transcript words to caption words by position, not text. English-only models translate other languages: for Arabic pass a multilingual model and the language.
9. **Pre-placement scan:** a 1 fps contact sheet finds source footage that already carries burned-in subtitles.
10. **Text behind the speaker** reads best 30-55% covered; re-lay out when a content word is 80% covered or two adjacent words 50% each. Measure per cue window: heads move.
11. **Cards over a talking head:** in about 0.4 s ease-out, out about 0.35 s ease-in; a static card dies after about 8 s, past 15 s it needs a staged reveal; about one card per 6-8 s under a minute. Reframe only in the gaps between cards.
12. **Clamp** the last cue and card end to the ffprobe media length, or the render ends in black.
13. **Sparse keyframes** (over 1 s apart) freeze on seek: re-encode with `-g <fps>` before editing.
14. **Frame-measured contrast gate:** CSS stroke intent ≠ WCAG on light wardrobe/walls. Measure white-on-(pill∘local-bg) per cue (mid + ~150 ms after in). Floor ≥ **4.5** WCAG; Shorts burned-caption target ≥ **7** (pilot-raised after navy pill + stroke cleared easily; stroke alone is not enough on collars). Persist `contrast_gate.json`. Scrim/box moves the ratio.
15. **Hook→caption chrome family:** keep the same lower-third stroke/scrim under the hook card and post-hook captions; prove the handoff with frames at ~0.8 / 1.5 / 1.7 s (see [L01](../lessons/index.md#hook-speech-match)).

### Verify
- [ ] `design_qc.py safezones boxes.json --px-map 9x16 [--rail <px>]`
- [ ] `design_qc.py textfloor boxes.json` (2.6% of the short side, 28 px on portrait)
- [ ] `design_qc.py firstframe short.mp4 --cues cues.srt`
- [ ] `design_qc.py capluma short.mp4 --cues cues.srt --box x,y,w,h [--plain]`
- [ ] `design_qc.py mediaclamp cues.srt short.mp4`
- [ ] Notes record the subtitle scan, the occlusion check and the group sizes.
- [ ] `contrast_gate.json` exists; every post-hook cue ≥ 4.5 (Shorts target ≥ 7).
- [ ] Hook→caption frames at ~0.8 / 1.5 / 1.7 s share chrome family.

### Sources
- [heygen-com/hyperframes](https://github.com/heygen-com/hyperframes/tree/164d6c7a36eba26e9126b364beab98437e2eeec7/skills/hyperframes/references) @ `164d6c7a36eba26e9126b364beab98437e2eeec7` (Apache-2.0, adapted): `types/vertical.md`, `captions.md`, `overlays.md`.

---

## V08 Film review and sound

### Use when
Any film (Short, explainer, long video) is reviewed before delivery. Extends [D20 delivery QC](../delivery-qc.md) and [D15 mix and loudness](../audio-mix-loudness.md).

### Rules
1. **Review notes are one line each:** `t=4.2s · where · problem -> exact change · what stays`, ranked P0/P1/P2; never a score out of 10. Fix text first, then timing, then detail; re-check only what changed.
2. **Measured flags** (a flag is a question: fix it, or keep it on purpose and say why): a line on screen shorter than its read time; more than 3 s with nothing changing; text under 2.6% of the frame's short side; an empty first frame; a film over 15 s with no sound.
3. **Review sheets:** each scene's start and middle, a strip across every cut (-0.2 s / +0.2 s), and beat frames at 360 px phone width.
4. **Words-covered test:** the beat frames alone still tell the story.
5. **SFX:** every effect has a cause on screen; its peak lands one frame after the picture; hits sit 3-6 dB over the bed; rotate 2-3 takes of a repeated sound; one riser into an impact per film. Music under voice at about 0.14 gain; a bed whose energy sits mostly under 150 Hz vanishes on phones.
6. **Delivery note** says what was measured and what was only looked at ("sound measured, not heard").

### Verify
- [ ] `design_qc.py deadair film.mp4` (static picture with silent audio over 3 s; a film over 15 s with no audio stream)
- [ ] `design_qc.py firstframe film.mp4` and `design_qc.py textfloor boxes.json`
- [ ] Review notes use the one-line format with P0/P1/P2 ranks.
- [ ] The delivery note lists measured vs looked-at checks.

### Sources
- [heygen-com/hyperframes](https://github.com/heygen-com/hyperframes/tree/164d6c7a36eba26e9126b364beab98437e2eeec7/skills/hyperframes/references) @ `164d6c7a36eba26e9126b364beab98437e2eeec7` (Apache-2.0, adapted): `review.md`, `sound.md`.

---

## V09 Grade order and loudness map

### Use when
A film is graded or mixed for delivery. Extends [D14 colour grading](../color-grading.md) and [D15 mix and loudness](../audio-mix-loudness.md).

### Rules
1. **Grade order:** conform and tag → normalise → primary balance → shot match (luma and contrast before hue) → look → artifact pass → delivery QC.
2. **AI-generated MP4 is display-referred:** never apply a log-to-709 LUT.
3. **Grade notes in timecode form:** `00:12-00:17 what · change · protect`.
4. **Speech over a bed:** aim for 20 dB separation for instructional VO (WCAG 1.4.7 guidance).
5. **True-peak ceiling:** -1 dBTP for web, -2 dBTP before lossy or aggressive encoding.
6. **Loudness map** (upstream verified 2026-07-10; re-check before a broadcast or platform delivery):

| Profile | Integrated | True peak |
| --- | --- | --- |
| EBU R128 (`r128`) | -23 LUFS ±1 | -1 dBTP |
| ATSC A/85 (`atsc`) | -24 LKFS ±2 | -2 dBTP |
| Netflix | -27 LKFS dialogue-gated | -2 dBTP |
| Apple Podcasts (`podcast`) | -16 LUFS ±1 | -1 dBTP |
| Spotify (`spotify`) | -14 LUFS | -1 dBTP |

### Verify
- [ ] `design_qc.py loudness mix.wav --profile r128` (or the delivery profile)
- [ ] Netflix: dialogue-gated measurement needs a dialogue meter; ebur128 integrated is not a substitute.
- [ ] `design_qc.py colortags` and `design_qc.py levels` on the export.

### Sources
- [calesthio/generative-media-skills](https://github.com/calesthio/generative-media-skills/tree/8c85352d5d75d4dcbe58480bd138e37b9742bab1) @ `8c85352d5d75d4dcbe58480bd138e37b9742bab1` (MIT, adapted; its Python validators were read, not run).

---

## V10 Caption files and titles

### Use when
Captions ship as a file, or titles and kinetic type are reviewed. Burned caption style lives in [D18](../captions-subtitles.md) and [V07](#v07-shorts-safe-area-and-caption-groups).

### Rules
1. **Prefer a sidecar file;** burn in only when the platform needs it.
2. **Sidecar QC:** UTF-8, at most 2 lines, at most 42 characters a line, warn above 20 characters a second. WebVTT starts with `WEBVTT`, cue starts are ordered, every end is after its start.
3. **Flashes:** no more than 3 a second in any text or motion (WCAG 2.3.1).
4. **Title QC order:** accuracy → readability on the device → hierarchy → timing → motion meaning → safe areas → brand → accessibility → craft.
5. **Hero text is never auto-wrapped;** break lines by hand and review at 100% on a phone.

### Verify
- [ ] `design_qc.py sidecar captions.vtt` (warnings for CPS)
- [ ] `design_qc.py flash film.mp4`
- [ ] Titles reviewed on a phone at 100%.

### Sources
- [calesthio/generative-media-skills](https://github.com/calesthio/generative-media-skills/tree/8c85352d5d75d4dcbe58480bd138e37b9742bab1) @ `8c85352d5d75d4dcbe58480bd138e37b9742bab1` (MIT, adapted; its Python validators were read, not run).
