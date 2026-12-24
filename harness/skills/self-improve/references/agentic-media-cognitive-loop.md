# 3-Machine Agentic Media Production Cognitive Loop

Zero-assumption operational loop for multi-machine agentic media production across local GPU workstations and Cloud-VM sandboxes (`#1262`, extends `#1245`, `+0 B` L1).

## 1. Turn-1 Parallel 3-Machine Split (Pre-Taint Network Isolation)

Reading confidential cloud storage taints the orchestrator VM or hits `10 MB` connector payload caps. On **Turn 1**, run in parallel:
1. Unlock storage and domain skills in `Self`.
2. Prune stale `/tmp` archives so scratch overlay keeps `> 1.1 GB` free.
3. Spawn a **Pre-Approved Untainted Network Subagent** (`invoke_subagent`, read-only for user data, public web egress with `Google-Agent` `User-Agent`) writing verified public assets and `provenance.json` into shared `/tmp/<slug>_fetch/`.

## 2. Stage-0 Multimodal Ground-Truth Audit

Never trust written scripts or blind timestamps. Before audio DSP or video rendering:
- Extract mono `raw_ear_check.mp3`, `silencedetect` log, and `0.20s`-grid `open_frames.jpg` / `end_frames.jpg` strips; inspect all three via `view_file`.
- **Spoken Words Win:** Transcribe live phrasing deviations verbatim into captions and `.srt` sidecars rather than copying unuttered script lines.
- **Gesture-Preserving Out-Point:** Lock the A-roll end timestamp on the presenter's closing smile or natural gesture before the hand drops or reaches toward the camera (`0` look-away/reach frames).

## 3. Subagent Internal `view_file` Self-Audit Before Handoff

Any untainted subagent fetching logos or B-roll clips MUST render `logo_dark_preview.png` (over `#090D16`) and a `5x3` start/mid/end `broll_contact_sheet.jpg`, inspect both via `view_file` inside the subagent turn, and re-crop or re-slice clips showing watermarks, console headers, arcade bezels, doorway fades, or internal cuts before returning.

## 4. `> 10 MB` Quota-Safe Scratch-Copy Ingest & Immediate Raw Unlink

When an input video exceeds the `10 MB` connector RPC download cap and `/working_dir` has `< 250 MB` free:
1. Copy the source file into a dedicated scratch folder (`drive:copy_file`) and grant temporary `anyoneWithLink` `reader` access (`drive:share_file`).
2. Stream directly into `/tmp/<slug>_work/inputs/` via `curl`.
3. Extract `24-bit 48 kHz` WAV + fast CFR preclean MP4 and verify both with `ffprobe`.
4. Immediately remove the raw MP4 with `Path.unlink(missing_ok=True)` (never `rm -rf`).

## 5. Clean-Source Re-Master Escalation Law

If a draft fails human or QA review (over-processed audio, dark/burnt curves), **never** stack corrective EQ or grades onto the rendered `.mp4`. Move the superseded draft out of delivery into scratch quarantine, root-cause the DSP/grade parameter, and reprocess strictly from the untouched camera-original take.

## 6. Dual-Bitrate Delivery & Explicit Approval Hold

Deliver both:
- Full high-bitrate Studio Master (`CRF 17-18`) directly via `google:show_file`.
- A `<= 6.8 MB` (`-c:a copy` 1st-gen AAC) companion + `5x4` 20-frame `qa_contact_sheet.png` + `publish_metadata.json` + `.ar.srt`/`.en.srt` to cloud storage.

Never rename a job folder `(Done) ` or publish externally until explicit owner sign-off.
