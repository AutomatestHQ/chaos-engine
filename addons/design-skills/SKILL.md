---
name: design-skills
description: Use when a web/image/motion/video task needs one verified design card plus objective QC.
permissions: [bash, read, write, env, network]
---

# Design skills (add-on router)

Optional add-on, installed only with `--with-design-skills`, which also
installs its two parts. Without it, use core [ui-delivery](../../harness/references/ui-delivery.md).

## Iron rules

1. Load **one** card per step, then return here for the next step. Web work loads
   [ui-delivery](../../harness/references/ui-delivery.md) first. Cards add judgment; they never
   replace red-then-green tests or the viewport x theme matrix.
2. End every deliverable with its card's **Verify** list via [design_qc.py](../design-qc/scripts/design_qc.py).
   `skipped` is not `pass`: install the tool or report it.
3. Real evidence only: real captures, real command output, real product facts. Mockups
   labelled. No generated text in images. Licences first: record every font, track,
   voice, model and footage source in the asset manifest before using it.
4. Deliver after QC and an independent review pass; earlier files are DRAFT.
5. A design document runs the core [design loop](../../harness/references/design-loop.md) when the owner asks for review.

## Parts

| Part | Load for |
| --- | --- |
| [design-cards](../design-cards/SKILL.md) | web, image, motion, video, audio, slides, craft, lessons, pipelines |
| [design-qc](../design-qc/SKILL.md) | QC scripts, rule helpers, brand pack, studio scripts index |

Related: [public landing](../../harness/references/public-landing.md), [AI asset provenance](../artcraft-suite/references/ai-asset-provenance.md), [short-form video QC](../course-studio/references/short-form-video-production-and-qc.md).
Project packs add brand facts; this add-on is project-neutral.
Pins: [INVENTORY.md](INVENTORY.md), [NOTICE.md](NOTICE.md), [license-cve-firewall](../design-cards/references/web-craft/anti-generic-lint.md#license--cve-firewall-registry-wave-9).

## Clean-Room Governors (`+0 B` L1)

- `scripts/astryx_agent_design_governor.py` — Agent design system guard, anti-slop checks & supply-chain firewall.
- `scripts/motion_director_choreography_governor.py` — Motion choreography curve & hold governor.
- `scripts/remocn_scene_registry_governor.py` — Offline Remotion registry, 4-op planner & readability hold gate.
- `scripts/spatial_3d_suite_governor.py` — Clean-room spatial 3D suite governor.
- `scripts/youtube_creator_skill_governor.py` — YouTube creator connect/injection firewall, 20-upload median reconciler & 1-var A/B linter.
- `scripts/visual_ab_studio_governor.py` — Interactive Side-by-Side Visual A/B Picker Studio compiler, WOFF2/OTS verifier, `HB5` gate & ballot parser.
- `scripts/kid_game_studio_governor.py` — Kid-safe educational game SPDX firewall (10 families/11 repos), ECD stealth, FSRS & WCAG 2.3.1 guard.
- `scripts/raea_cleanroom_render_governor.py` — Clean-room FSL-1.1-ALv2/SA-1.0 firewall, 2-stage render goal gate, 120 BPM cue decompiler & taste fingerprint.
- `scripts/langextract_span_grounding_governor.py` — Clean-room DP + density-gated LCS span grounder, static-prefix/dynamic-suffix prompt layout, few-shot alignment gate & IoU multi-pass consensus.
- `scripts/vr_glasses_and_byoa_governor.py` — Opt-in VR-glasses 15-modality depth firewall, pediatric IPD/parallax/acoustic/WCAG 2.3.1 clamp & zero-knockoff BYOA clean-room governor.
- `scripts/aaa_subsystem_contract_governor.py` — AAA subsystem SPDX/firewall auditor, 4-breakpoint header capsule (1..3 subs, +0 B L1), 4-tier SRT/VFS & FastNoise2 DAG validator.
- `scripts/caliber_v2_motion_and_component_governor.py` — Caliber v2.1 motion/UX laws (`[11]..[20]`), `[T01]..[T20]` polish, 12-component 8-state, `DESIGN.md` cap & prod-strip governor ([spec](references/web-craft/caliber-v21-shared-motion-and-components.md), [Chaos VR emblem](references/brand-chaos-vr-green-lantern.md)).
- `scripts/caliber_future_app_scaffolder.py` — Turnkey Caliber v2.1 starter scaffolder (`android`/`ios`/`web`/`desktop`).
- `scripts/caliber_ascii_meshic_governor.py` — Clean-room Meshic 9-effect compound SVG/RGBA PNG/ANSI compiler & license firewall.
- `scripts/pbr_visual_realism_governor.py` — Clean-room 12-primitive PBR realism governor, linear/sRGB ORM guard, mobile FP16/GI fallbacks & AgX/ACES/PBR-Neutral selector.
- `scripts/byte_cap_video_governor.py` — Clean-room byte-cap bitrate solver, resolution/FPS degradation ladder, SPDX firewall & ByteCapBench 5-gate contract.
- `scripts/vr_cinema_media_core_governor.py` — Wave CMC real-time VR cinema media core clean-room governor, SPDX firewall & frame/audio-budget contract.
- `scripts/vr_nav_diagnostics_and_caliber_test_governor.py` — Mobile/VR predictive-back, zero-PII ring-diagnostics, Caliber v2.1 parity & 4-layer VR test governor.
- `scripts/strata_moe_tiering_governor.py` — Wave STR clean-room 3-tier hybrid MoE residency, MTP drafting, Qwen4 effort normalization & SPDX firewall governor.
- `scripts/agent_trace_eval_and_lifecycle_governor.py` — Wave OVM specialized-agent trace provenance, leak-free split, calibrated simplex eval & 8-state lifecycle governor.
- `scripts/future_agi_trajectory_and_epoch_governor.py` — Wave FAG ATQL trajectory matcher, Merkle prefix-cache analyzer, epoch release-proof & LICENSE-EE/telemetry governor.
- `scripts/mechanical_done_gate_governor.py` — Wave SKY zero-LLM mechanical done-gate, 6-tier assertion-strength lattice, offline slopsquatting guard & base-worktree triage.
- `scripts/disney_ui_motion_physics_governor.py` — Wave DMP clean-room Disney 12 UI motion principles, closed-form analytic spring compiler & 10-source SPDX firewall.
- `scripts/open_ui_interaction_spec_governor.py`: Wave OUI clean-room Open-UI interaction spec governor, split-license firewall & Caliber v2.1 CSS compiler (#1466).
- `scripts/stitch_design_md_dtcg_governor.py`: Wave DMD clean-room Stitch DESIGN.md (0.5.0 + 9-Section) AST governor, W3C DTCG 2025.10 reconciler, WCAG 2.2 AA auto-remediator & ingress firewall (#1509).
- `scripts/bloodshot_cleanroom_studio_governor.py`: Wave BLS clean-room Bloodshot & Blood studio governor, 5-repo provenance pins, 30-rule pre-render QA contract, nanosecond BeatGrid & surface firewall (#1590).
- `scripts/blood_capability_and_sim_governor.py`: Wave BLS clean-room capability DI (`tls.Disabled` fail-closed), seeded SplitMix64 fiber SimLog, lexicon AST lint, api-diff & Host.observe snapshot boundary (#1591).
- `scripts/webshot_film_protocol_governor.py`: Wave OPF clean-room WebShot Protocol 0.1 integer frame-snapping governor, 9-axis SPDX/supply-chain firewall & earlyoom/WebGL fleet pool governor (#1571).
- `scripts/shotcraft_recipe_workbench_and_dsh_governor.py`: Wave VSC clean-room Progress-t Shotcraft recipe DSL validator, non-destructive `shot_overrides.json` speed-ramp solver, PolyForm/HiAPI SPDX firewall & DeepSeek Harness (`.dsh`) host governor (#1570).
- `scripts/console_recomp_and_porting_governor.py`: Wave CSK clean-room console static-recomp governor, Dual-CRC & `SYSTEM.CNF` verifier, MIPS ELF32 bounds, 9-tier log ranker & 10-repo SPDX/asset firewall (#1566).
- `scripts/uiux101_dictionary_and_bento_governor.py`: Wave UXD clean-room UI/UX 101 prompting dictionary (`OG01..ST10`), 2-seed OKLCH DTCG 2025.10 bento synthesizer, 4x3 DCT-II BlurHash -> 286 B BMP LQIP & `+D/12` optical-center governor ([spec](references/web-craft/ui-ux-101-prompting-dictionary.md), #1525).
- `scripts/twenty_design_terms_governor.py`: Wave CDT clean-room 20 Design Terms (`DT01..DT20`) typography, fallback-metric zero-CLS, Arabic `0em` tracking, C1 spring & shared-element FLIP governor ([guide](references/web-craft/twenty-design-terms-field-guide.md), #1530).
- `scripts/atheros_microinteraction_and_lesson_governor.py`: Wave ATH clean-room tri-viewport visual lesson & 25-pattern micro-interaction physics/WCAG governor (#1531).
- `scripts/unslop_design_md_and_wireframe_tournament_governor.py`: Wave UNS clean-room anti-slop `design.md` constraint compiler, 6 surface taste profiles, greyscale wireframe-first gate & N=10 trait tournament ([spec](references/web-craft/anti-slop-design-md-and-wireframe-tournament.md), #1532).
- `scripts/website_unslop_10tips_and_pass_dag_governor.py`: Wave USP clean-room Website Unslop 10-tip diagnostic dictionary (`US01..US10`), P0..P9 monotonic craft pass DAG, OKLCH gradient dead-zone solver & log-harmonic stagger governor (#1533).
- `scripts/ux_engine_border_and_slop_governor.py`: Wave UXE clean-room 7+1 border-free surface hierarchy solver, concentric radius, 4-axis restyle classifier & 0/2/1 slop/stale-waiver governor (#1535).
- `scripts/kinetic_text_36_governor.py`: Wave KTX clean-room 36 kinetic text effects (`TX01..TX36`) governor, UAX #29 graphemes, W3C `alreq-gap` Arabic cursive lock & `.sr-only` split-DOM firewall (#1558).
- `scripts/progressive_rag_architecture_governor.py`: Wave RGA clean-room 8-architecture progressive RAG escalation ladder, SPDX/telemetry firewall, CRAG injection fence & zero-training Self-RAG rubric (#1494).
- `scripts/test_observability_dashboard_governor.py`: Wave SDB clean-room 12-source test observability SPDX firewall, 2-cycle fix-budget & SKY assertion-receipt correlator (#1496).
- `scripts/chaos_microgen_governor.py`: Wave CMG clean-room sub-1-MB `.cmg1` L2 cartridge codec, CopyAST-PDA transducer, Shannon-entropy gate & SPDX/VRAM firewall (#1498).
- `scripts/window_seat_auth_and_concentric_governor.py`: Wave WSA clean-room Window Seat Auth unslop policy schema, WS01..WS07 deterministic oracle registry & UI integrity scanner (#1559).
- `scripts/felix_bravo_motion_registry_chart_governor.py`: Wave FBM clean-room deterministic 3-branch spring physics, curated UI registry, accessible chart & design-mode agent governor (#1568).
- `scripts/fgs_cleanroom_3dgs_spdx_governor.py`: Wave FGS clean-room 60 Hz 3DGS 23-target commercial SPDX firewall & shared-VRAM governor (#1597).
- `scripts/fgs_biomechanical_60hz_invariants.py`: Wave FGS clean-room 60.000 Hz 3DGS biomechanical & rig geometry invariants governor (#1598).
- `scripts/skh_corpus_frontmatter_and_slot_pack_governor.py`: Wave SKH clean-room 67/100 catalog slot-packing, ADR-SKE frontmatter & addon de-nesting governor (#1601).
