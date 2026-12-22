# Design review / video worker checklist

Default checklist every design or video worker (and independent reviewer)
loads. Role-neutral: implementer, reviewer, orchestrator SIGN. Does **not**
re-implement sibling video sign-off gates — call those commands; do not fork them.

Lesson card ids (L02, L38, L40–L43, chrome-follows-title) live under the
design-skills add-on lesson index; load them on demand from that add-on.

## Rule

### Flow
1. **Plan** first (options, riskiest assumption + check). Live/external: think-first.
2. **Do** — one implementer.
3. **Self-check** against the gates below. Stop at most 3 PDCA iterations, then escalate. A complex video or audio edit does not stop after one accepted cycle. It follows [Complex video or audio editing](#complex-video-or-audio-editing).
4. **Independent adversarial review**: Follow the 1-vs-2 review floor in [delivery cycle](delivery-cycle.md) (1 fresh-context adversarial review for ordinary reversible work; 2 sequential independent reviews for public-contract, hard-to-reverse, irreversible, or outbound work — never start both in one step; the author is neither reviewer).
5. **Orchestrator SIGN** after the required adversarial review(s) in [delivery cycle](delivery-cycle.md) pass, plus gate JSON.
6. **Publish / schedule** only after SIGN — upload owners only; design lane never uploads. A complex video or audio edit is not uploaded while a cycle is failed.
7. **Retro** defects → ChaosEngine gate + review-brief block.
8. **Share only approved deliverables** — after the required independent adversarial review(s) + owner approval (named acceptance gate when applicable). A complex video or audio edit is shared only after the standing section is satisfied. Minimal reporting = results, decisions, blockers; no WIP samples or progress chatter (L65).

### Video / caption (build + review + SIGN)
- Ear-lock title to kept speech; spoken-lock keeps **scope words** (design L41);
  run `title_scope_gate` (H-SCOPE / L41 — see [h-scope.md](workflows/10-pr-scope-check-h-pr-scope.md#scope-discipline-h-scope)).
- Title polarity / claim ⊆ kept spans; near-title similarity when titles must differ.
- Long vs Short dedupe (design L43): titles differ; overlap only if long is proper ≥3×
  superset.
- Chrome / title plate = locked title; no production meta (`TODO`, `DEBUG`, brief lines).
- Mixed AR/EN: wrap Latin with **LRI…PDI** (or `<bdi>`); **never strip** isolates in the
  ASS writer (design L02).
- Exactly **one** caption layer; cue gap ≥150 ms; snap to words; fontsize fits band.
- Body-only overlays by **frame index `n`**; endcard clean (design L42 chrome-follows-title).
  Retitle → re-render all burned-in chrome.
- Mute / privacy / phonetic dumps per design L38.
- Loudness ≤ −1 dBTP; no mid-word cuts.

### Automated gates (attach JSON stdout)
Run the target pipeline's mechanical and frame-level QA gate and attach its JSON/stdout.
Sibling video sign-off owns viewer-frame SIGN (contact sheet >=1/5s + first/last 3s; zero non-viewer text). Metric/hash/title-crop-only SIGN = **FAIL**.

#### Optional `design-skills` add-on commands
Use these commands when the optional `design-skills` add-on is loaded; other pipelines substitute their equivalent mechanical/frame QA gates (such as `qa_gate.sh` + contact-sheet checks):
```text
design_qc.py bidisolate <cues|ass|srt|hooks>
design_qc.py bidi <cues|ass|srt|hooks>
design_qc.py captionlayers <ass|mp4|manifest.json>
design_qc.py asscapfit <file.ass> --band-h <px>
design_qc.py nonviewertext <chrome.txt|frames-dir|ass>
design_qc.py renderfresh <out.mp4> --prior-sha256 <prev>   # L46; REUSE_MP4 fails
design_qc.py frozentail <avatar.mp4>                        # L47 last 2s + after speech
design_qc.py capsync <cues.srt> --onsets <asr.json> [--snapper-words <snap.json>]
title_scope_gate.py check --title T --srt answer.srt
```

### Upload language order
Design L40: video language (not Auto) → schedule → title/description language →
captions; auto-dub leave alone; desc L1 = title; series playlist not Shorts.

### Never
- Never strip LRI/PDI after applying.
- Never bake production/debug strings into viewer chrome.
- Never PASS without viewer-frame gate JSON + human look at the contact sheet.
- Never ship metadata-only retitle without chrome re-render.
- Never let overlays bleed onto the endcard.
- Never upload or schedule from the design implementer role.
- Never share WIP samples or progress chatter; share only reviewed + owner-approved deliverables.

## Why

Hash-only or crop-only SIGN shipped stacked captions and non-viewer chrome.
Fragmented briefs omitted mandatory gate commands. One checklist every fresh
worker loads closes that gap without duplicating gate code.

## Check

Indep review brief includes the automated gate block above. Orchestrator SIGN
void without attached JSON + contact-sheet look. `worker_ce_entry.py lint` PASS
on the worker brief (`ce_load: required` + `tool.py entry`).

## Complex video or audio editing

A complex video or audio edit runs at most three PDCA iterations before escalating (per [delivery cycle](delivery-cycle.md): the cap of 3 is a ceiling, not a quota, and counts the class-closing edit). Each cycle starts Adversarial review 1 with the push of the self-accepted head, runs at most two sequential adversarial reviews (never in parallel, and a class-closing edit does not add a third reviewer). Do not start both reviewers in one step.
The author is neither reviewer.
A failed cycle is fixed before a later cycle counts, and the cut is not uploaded while a cycle is failed.
Required checks are green before merge. Review 1 does not wait for them.
A new cut invalidates earlier passes.
When one span of an accepted recording is wrong, keep the correct audio and replace only that span.
An owner recording used as a spoken token is the pronunciation. An automatic transcript spelling does not reject that token.
Do not alter copied samples from an accepted recording to meet a silence floor.
A spoken introduction follows [narration-review.md](design-review-video-checklist.md#narration-review).

Before a spoken introduction is repaired, ask the owner whether to regenerate the whole file or patch the bad spans. The standing preference is to regenerate so the read stays consistent. Independent adversarial reviewer(s) per [delivery cycle](delivery-cycle.md) apply the narration review checklist and this section. They do not pass an item they did not measure. Do not spell a dropped word in another writing system to force the token.

A spoken introduction is one synthesis of the whole script.
Do not splice a louder take into it.
Loudness is one gain for the whole file.
The opening sentence is not louder than the rest.
Short-term speech loudness stays within 3 LU of the integrated loudness.
True peak stays at or below -1 dBTP.
A pause of at least 200 ms is at or below -70 dBFS RMS.
Do not zero a dip shorter than 200 ms.
An automatic transcript catches gibberish, a torn word, and an interrupted word.
A proper noun is judged against the owner's recording, not against transcript spelling.
A breath or a pause sits at a clause boundary.
A filler is not clustered: no two fillers inside eight seconds.
This does not turn the general "at most 3 PDCA" cap into a quota for other work.

## Follow-up

[sequential WIP](workflows/03-delegation-cycle.md#sequential-wip-one-item-at-a-time), [multi-agent PDCA](design-review-video-checklist.md#multi-agent-pdca-loop),
design-skills lesson index (+ index-extension for L40–L43), sibling video sign-off lesson.

### Doc-claim vs code (required on every lesson/gate PR)
- [ ] Each Verify bullet maps to a real command/flag/test in this diff
- [ ] Missing/empty input has a FAIL test (see [gate-fail-closed](design-review-video-checklist.md#gate-fail-closed-template))
- [ ] Defaults match the card (fail-closed, not silent opt-in)
- [ ] See [doc-claim-review](design-review-video-checklist.md#doc-claim-vs-code-review-checklist)

#### Optional `design-skills` add-on checks
- [ ] L64 uncaptionedspeech --cues cues.json --asr asr.json (JSON `human: true`; fail-closed)
- [ ] L65 mggate observations.json (OCR/bidi, static, onset<=150ms, <=32chars/1-2 phrase lines, draw-on, approved-share-only, brief lists checks)

#### Core harness gates
- [ ] H-PR-SCOPE pr_scope_check.py on PR diff vs ## Scope (not H-SCOPE)
- [ ] H-SCOPE: L41 title_scope_gate + sequential-wip + parallel_stream_conflict (see h-scope.md)
- [ ] H-IDENTITY commit_identity --pre-commit

## Multi-agent PDCA loop

Standing owner rule: whenever two or more bots or agents work together and one
holds the orchestrator role, they deliver through this loop. It complements the
single-session phase order in [TDD/PDCA](workflows/11-tdd.md#workflow) and the
[orchestrator follow-through](workflows/03-delegation-cycle.md#orchestrator-follow-through) cadence.
Across items, the [iterative flow](iterative-flow.md) rule applies: WIP 1,
Done = both sign-offs and shipped, lessons become preventive rules.
File-disjoint fan-out follows [parallel streams](parallel-streams.md).
User-requested multi-turn runs follow [X-turn PDCA loop](delivery-cycle.md#x-turn-pdca-loop), while the single-delivery inner loop keeps `Cap: 3`.

### Roles

- **Orchestrator:** Plan and Do, then an adversarial self-Check of its own
  diff or artifact before handing it over. Does **not** implement media
  generation; delegates that to the design-capable implementer (Designer).
- **Reviewer:** a separate agent that Checks the actual diff, rendered output,
  and evidence; never a self-report.

### Loop

1. Plan: spec, acceptance, risks.
2. Do: smallest change that meets the spec.
3. Check: orchestrator self-check, then the reviewer's independent check for
   logical and visual issues.
   Both run the [pre-done self-review](../skills/pre-done-self-review/SKILL.md)
   (`tool.py pre-done <report.md>` exits 0) before any sign-off.
4. Act: fix every finding, then return to Check.

Repeat until neither agent finds a logical or visual issue. Both sign-offs
together count as the user's approval for the in-scope work; the user hears
only the final Done, with evidence.

### Canonical pre-done review report template

Adversarial reviewers and self-check reports pass `tool.py pre-done <report.md>` when they lead with a `Status` (or `Verdict`) table plus a non-empty `## What's missing` section:

```markdown
# Adversarial Review Sign-off

| ID | Status | Evidence |
| --- | --- | --- |
| CHK-01 | Passed | Frame sheet + loudness gate verified on final render |
| CHK-02 | Approved | Caption sync and safe-zone crop verified (`exit 0`) |

## What's missing

Nothing omitted — verified: mechanical gate JSON and full frame contact sheet inspected against head SHA.
```

### Guards

- Sign-offs never authorize a destructive, external-send, or out-of-scope
  action the user did not already ask for; those still need the user.
- A sign-off names the full head SHA it reviewed. Before merging, check it
  equals the PR head; on a mismatch or no SHA, ask for a re-sign-off.
  Exception: a class-closing edit after a failed second adversarial review is
  proven by its named test and does not trigger a third review on SHA mismatch.
- Reviewer evidence: re-run every check on a fresh copy of the artifact; the
  implementer's own tool output is never evidence. A reject names the
  location, the measured value and the expected value. When the work claims a
  live gate, the reviewer exercises live behaviour on a real target (URL,
  build, or rendered page), not only offline fixtures.
- A sign-off on an artifact outside git (document, deck, design file) names
  the version it reviewed (revision id, modified time or hash). Before
  accepting it, compare with the current version; if the artifact changed
  after the review copy was taken, re-review.
- Cap: 3 PDCA iterations without acceptance, owned by
  [delivery cycle](delivery-cycle.md). The in-session reviewer is Check.
  The independent adversarial review chain (one for ordinary reversible work; two
  in sequence for public-contract, irreversible, or outbound work) is the cycle's
  close, not a fourth iteration. Adversarial review 1 starts with the
  self-accept push. For two-review work, they do not start in one step: develop,
  test, and accept the first review's findings before the second review starts,
  and never run them in parallel. Stop and escalate with the open findings and
  each agent's position.

### After each delivery

Every agent runs its own self-improvement round: a lessons pass and a parity
check, per the [router contract](router-contract.md#learning-session).

## Doc-claim vs code (review checklist)

### Rule

Independent reviewers must verify every **Verify** bullet on a lesson card
maps to a real command, flag, default, or unit test in the same PR. If the
card says "fail closed" or "required", the code path and a missing-input test
must exist. Doc-only claims without code are a review FAIL.

### Checklist block (copy into review)

- [ ] Each Verify bullet names a command/flag that exists in this diff
- [ ] Missing/empty input has a FAIL test
- [ ] Defaults match the card (fail-closed, not opt-in)
- [ ] Personal names / client data absent from repo text

### Why

Adversarial review passed packages whose docs over-claimed behaviour; domain
review caught the gap.

### Follow-up

[gate-fail-closed](design-review-video-checklist.md#gate-fail-closed-template),
[design-review-video-checklist](design-review-video-checklist.md).

## Gate fail-closed template

### Rule

Every new observation / receipt / inventory gate **FAIL**s when a required
input is missing, empty, unreadable, or the wrong JSON shape. Never PASS on
absent evidence. Prefer
[`gate_fail_closed.py`](../runtime/gate_fail_closed.py)
(`require_file`, `require_observations`, `fail_hits`).

### Why

Designer review caught gates that passed with zero observations or missing
files after adversarial review had signed off (prior designer-review miss class).

### Check

- Unit tests assert missing path / empty observations → FAIL hits.
- New gate PRs include a missing-input test before the happy path.
- A new gate is untrusted until it fails a seeded known defect
  (`rules/gate_proven_red.py`). A gate that has only ever passed is not evidence.

### Follow-up

[doc-claim review](design-review-video-checklist.md#doc-claim-vs-code-review-checklist), design-skills Verify bullets.

description: Use when a spoken introduction is scripted, synthesized, or reviewed before upload.

## Narration review

Spoken introductions use this list together with the standing section of
[design-review-video-checklist.md](design-review-video-checklist.md).
The owner's bar is stable loudness, no noise bed, no torn or interrupted word,
no gibberish, breaths and pauses at clause boundaries, fillers scattered
rather than clustered, and one performance of the whole script.

Measurements below are the check. A reviewer who cannot run the command does
not pass the item.

### Loudness and level

- Measure the whole file with `ffmpeg` `ebur128=peak=true`. Integrated loudness
  is -16 LUFS ±1, which is the spoken-word target already on the voice-over
  craft card. Apple Podcasts publishes -16 LKFS ±1 and a true peak of -1 dBTP
  ([Apple podcast audio requirements](https://podcasters.apple.com/support/893-audio-requirements)).
  EBU R 128 measures the programme in its entirety and caps true peak at
  -1 dBTP ([R 128-2023](https://tech.ebu.ch/docs/r/r128v5_0.pdf)).
- True peak stays at or below -1 dBTP. Sample peak stays at or below 0.89,
  about -1 dBFS.
- For this voice, the private review listen is -20 LUFS ±2. The owner heard
  -15.8 LUFS as shouting. Do not master that listen back to -16. Apple's -16
  LKFS figure stays the podcast-publish figure, not this review gate.
- Measure integrated loudness on the stereo programme, not on one channel of a
  dual-mono file. On 2026-11-12 one channel of this voice read about 3 LU
  quieter than the stereo file. EBU R 128 measures the programme as distributed
  ([R 128-2023](https://tech.ebu.ch/docs/r/r128v5_0.pdf)).
- One gain for the whole file. AES TD1008 treats loudness normalization as
  uniform gain, not a fader ride
  ([Production Advice on TD1008](https://productionadvice.co.uk/td1008/)).
  The opening sentence is not louder than the rest. Short-term speech
  loudness stays within 3 LU of the integrated loudness. That 3 LU window is
  the gate for the defect where one sentence was mastered hotter. It is not
  an EBU number. Short-term loudness is the 3-second window defined in EBU
  Tech 3341 ([Tech 3341](https://tech.ebu.ch/docs/tech/tech3341.pdf)). Judge
  it only while speech is present, so a pause does not fail the 3 LU window.
- Do not compress phrase by phrase to hide an uneven read. Regenerate it.

### Noise and tears

- A pause of at least 200 ms is at or below -70 dBFS RMS. Do not zero a dip
  shorter than 200 ms. A short dip can be a quiet consonant.
- Clicks, digital tears, and a noise bed under the voice fail the take.
  Regenerate. Do not denoise inside a word.

### One performance

- The file is one synthesis of the whole script. Do not splice a louder take
  into it. A one-second window whose samples match a reference clip is a splice.
- A silence inside a word, or a word cut in half, fails.

### Pronunciation and words

- An automatic transcript catches gibberish, an extra clause, and an
  interrupted word. Content words match the script.
- A proper noun is judged against the owner's recording, not against
  transcript spelling. The reference transcript matches the reference audio.
- Transcribe a 16 kHz resample, not the 48 kHz file samples. Whisper's audio
  is 16 kHz ([Radford et al., 2022](https://arxiv.org/abs/2212.04356)). A
  48 kHz pass on this voice returned a false Russian tag and an empty transcript.

### Cadence, breath, and fillers

- A breath or a pause sits at a clause boundary. Filled pauses in studied
  speech belong at boundaries, not in the middle of a word
  ([Watanabe, 2017](https://www.jstage.jst.go.jp/article/onseikenkyu/21/3/21_24/_pdf)).
- A filler is not clustered: no two fillers inside eight seconds, and no
  sentence carries more than one. Eight seconds is this project's scatter
  rule, about twenty words at a conversational pace.
- A scripted filler is checked on a short slice around its boundary, with
  previous-text conditioning off. A full-file transcript can drop a real
  "Um". On 2026-11-12 the full file had no filler token, and a 1.2 second
  slice of the same file heard "Um" at 43.16 s. Absence on the full pass is
  not absence in the audio.
- Speaking rate is words divided by the whole duration, pauses included.
  The gate is 140 to 175 words a minute. Tauroza and Allison (Applied
  Linguistics, 1990) place an average lecture at 125 to 160 and call a
  lecture faster than normal above 185. The take the owner liked measured
  168. The take he called simply too fast measured 210, with the words
  themselves at about 302 once pauses were removed.
- Articulation rate is words divided by the time whose 10 ms frames sit
  above -40 dBFS. The gate is at or below 280. Do not pass a file whose
  pauses hide a rushed read.
- Do not time-stretch the file. `atempo`, rubberband, and sox tempo are
  failures even when the resulting rate falls inside the gate. The owner
  heard a whole-file slowdown as inhuman. Pace comes from the reference
  recording, not from a later stretch. There is no speech-rate control on
  `generate_voice_clone`.

### Script

Write for the ear. One main claim per sentence, long enough to sound spoken
and short enough for one breath
([Voice Overs guide](https://www.voiceovers.com/guides/how-to-write-a-script-for-voice-over)).
Time the draft. A conversational read is about 150 words a minute
([VoiceJungle](https://www.voicejungle.com/blog/how-to-write-a-voiceover-script/)).
A sixty to ninety second intro lands near 150 to 190 words. Two minutes is
the hard stop.

Use contractions, active voice, and the first person. Write numbers as words.
Put a phonetic note beside a hard name. Do not read that note aloud.
Vary the sentence length so the read is not a metronome
([VoiceBros](https://voicebros.com/en/blog/voice-over-script-writing)).
Facts in the script have a source. Directions stay off the spoken page.

Fillers, when the owner asked for them, sit at a boundary and stay scattered.
They are not piled into one sentence.

### Repair choice

When a take fails this list, ask the owner whether to regenerate the whole file from scratch or to patch the bad spans. Do not choose for them.

The owner's standing preference is to regenerate the whole file, so the
performance stays one consistent read.

Patch only after the owner says to patch.

Independent adversarial reviewer(s) per [delivery cycle](delivery-cycle.md) load this file and the standing section of
the design review checklist. They measure every item they pass. A reviewer
who cannot run the command does not pass the item.

Do not train a likeness, and do not patch a take, from a synthesized file.
The last synthesized introduction is not a reference, not a patch source,
and not a training clip.

Do not spell a dropped word in another writing system to force the token.
That changes the accent. Regenerate from the owner's recording.

The read-aloud and the refuse list are repo-only `references/details/likeness_record_train.py`.

### Not used

- Broadcast -23 LUFS, and the AES speech-distribution -18 LUFS, are not this
  target. The craft card already uses -16 LUFS for spoken stereo.
- A ten-word sentence cap fights a spoken paragraph that still fits one breath.
- A rule that forbids opening with the person's name does not apply when the
  owner asked for the name first.
- A listening-panel MOS score is not available in this review. The transcript
  and the measurements above are the check.

## ICM Architect

Installer-owned advisory companion. Upstream:
[RinDig/icm-architect](https://github.com/RinDig/icm-architect).

### Role

Design any process, idea, or problem into an **ICM workspace** (folder structure
as agent architecture), or restructure an existing folder into one. Two modes:
**Build** and **Restructure**. Validate with the walk test.

### ChaosEngine integration

- Vendored pin: [vendor/icm-architect/INVENTORY.md](../vendor/icm-architect/INVENTORY.md)
- Skill: [vendor/icm-architect/skills/icm-architect/SKILL.md](../vendor/icm-architect/skills/icm-architect/SKILL.md)
- Published plugin: `plugins/icm-architect/` via `hosts.rematerialize_companions`
- Bundle default-on; disable with `--without-icm-architect`
- Doctor component: `companion-icm-architect`
- SessionStart: **advisory** locator only (not an intensity companion)
- Use with [design-loop](design-loop.md) when the work is structural layout;
  intensity companions remain Caveman + Ponytail on implement paths

### Triggers

"ICM this", "structure this for agents", "build me a workspace", "map this repo",
"audit this folder", folder-as-architecture, process pipeline scaffolding.
