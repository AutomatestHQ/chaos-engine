---
name: course-studio
description: Use when building a branch-tested technical course repo, student extracts, or multi-chapter training decks.
permissions: [bash, read, write, env]
---

# Course studio (add-on)

Optional add-on installed only with `--with-course-studio`.

## Capabilities

- [course_repo_builder.py](scripts/course_repo_builder.py): compile curriculum spec JSON into CI-tested `lesson-XX-<slug>` Git branches/tags + clean student starter & solution archives.
- [course_preflight.py](scripts/course_preflight.py): validate AI disclosure, pricing/coupon validity window, video loudness (`-14`/`-16 LUFS`), caption completeness, and cross-chapter slide-deck WCAG coherence.
- [agentic_course_eval_memory_and_bpe_governor.py](scripts/agentic_course_eval_memory_and_bpe_governor.py): enforce 6-key skill-registry Zip-Slip/license firewall, nanodollar cache-disjoint Pareto hold gate, topological trajectory credit and SLO frontier, and loopback sleep-memory/BPE safety audit.
- [DESIGN-SPEC.md](references/DESIGN-SPEC.md): `1920x1080` slide-deck palette, contrast (`>= 4.5:1`), and layout coherence spec.
- [short-form-video-production-and-qc.md](references/short-form-video-production-and-qc.md): `1080x1920` vertical 5-beat arc, Face-Exclusion Zone (`y: 120..860`), vocal-pocket audio, and 10-point `--audit-storyboard` QC.
- [speech-clip-content-qa.md](references/speech-clip-content-qa.md): spoken-content publishability filter, post-edit full rescan, word-timestamp cuts, title meaning preservation, RAW-vs-normalized ASR split, `<= 2 s` / `<= 10%` hard-mute cap, whole-file loudness meter, and post-upload captions-OFF verification.
