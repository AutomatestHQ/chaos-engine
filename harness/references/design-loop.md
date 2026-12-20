---
name: design-loop
description: Use when a design document needs write-review-revise rounds until zero open review issues remain.
---

# Design loop

Portable write-review-revise contract for a design document. Host-specific
spawn tools, scratch helpers, and pager labels stay on that host.

## Use when

The owner asks to design, write a design doc, architecture doc, or technical
spec.

## Durable rules

- The orchestrator coordinates only. A writer subagent authors the document. A
  reviewer subagent authors findings. The orchestrator does not write the doc
  or invent review issues.
- **Media generation** (video, avatar / lip-sync, stills, voice renders, QC
  pipelines) is owned by the design-capable implementer (Designer in multi-bot
  teams). The orchestrator plans, delegates, and accepts or rejects; it does
  not generate those artifacts itself or via its own executors.
- Loop until the reviewer reports **0 open issues**. Nits count. For **media
  / video / caption** loops: freeze a committed `METHOD.md` plus measurement
  script **before** round 1 (L53);
  cap **2 fix rounds**, then the orchestrator adjudicates (do not open a
  third silent fix). A complex video or audio edit is not closed by this document loop.
  Its close is the standing section of design-review-video-checklist.md.
  Other design docs keep the open-ended loop, but a writer
  `wontfix` that the reviewer reopens is a stalemate: escalate to the owner once.
- Every design document includes **Key Decisions** (with rationale) and a
  **PR Plan** of independently reviewable pull requests.
- Owner answers to open questions and stalemates are final.
- Keep one design-doc path, one summary path, and one review path for the
  whole loop. Every claimed spawn is a real dispatch in the same turn.

When the design file is still absent and the writer has finished the citations the prompt required, the orchestrator stops that writer and reseeds once with those citations, telling it to write the files before any further search. There is no numeric tool-call cap. A second absence is reported to the owner. A writer still reading a file the prompt named is not stalled.

Video briefs, storyboards, and visual-direction documents from the optional
`design-skills` [add-on](addons.md) use this same loop.

This contract does not execute the PR plan; delivery stays on
[work-github-playbook](work-github-playbook.md).

A round carries one of four labels: **rejected** when a mechanical fail comes with fewer open findings, **unverified** when a mechanical pass leaves the finding count unchanged, **improved** when a viewed pass reduces findings, and **cycle** when the artifact hash matches the previous round. A missing tool stays unchecked and is not a pass.

## Brief Contract, Calibration & Anti-Regression (`ROUNDS.md`)

- **Brief-as-verbatim-critic-contract:** copy active domain hard bans (`HB1..HBn`) and explicit brand-supplied exceptions verbatim into `BRIEF.md` and pass `BRIEF.md` directly to fresh-context reviewers. Verified `HB*` hits are non-downgradeable and non-waivable regardless of duration or visual size (`brief_contract.py`).
- **Delta re-review:** subsequent rounds pass `{changed_files_or_frames, fixed_issue_ids}` — inspect changed regions hardest and do not re-report verified-fixed items.
- **Zero-context multi-critic median:** critics see only the deliverable, non-collapsed 5–7 axis rubric, and target bar (zero builder self-score or narrative). Take per-axis **median** across `>= 2` critics; spread `> 10/100` (`1.0/10`) spawns a tiebreaker; vision-only critics emit `"not reviewed"` on audio axes (`design_round.py`).
- **Calibration & revert ledger (`ROUNDS.md`):** persist `calibration_offset = owner_score - raw_critic_median`, report both raw and calibrated medians, tag every claim `measured` or `eyeballed`, close verbatim owner feedback only with artifact proof, record `best_round_commit` (revert on score regression), and resume compaction from `BRIEF.md` + last `2` rounds only.

## ICM Architect (advisory)

For workspace / process structure ("ICM this", folder-as-architecture), load
[icm-architect.md](design-review-video-checklist.md#icm-architect) (vendor skill; `--without-icm-architect` to disable).

