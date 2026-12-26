---
name: ontology-observability
description: Use when running clean-room bi-temporal ontology RCA (14 namespaces, SHACL-lite write gate, 5-layer ladder, dual-horizon MAD correlator, single-shot evidence verifier, Laplace flywheel, SemVer diff, Holm-Bonferroni eval). Pure Python stdlib (+0 B L1).
license: MIT
---

# Ontology Observability Add-On

Use `addons/ontology-observability/scripts/ontology_rca_ctl.py` for deterministic, clean-room root-cause analysis over operational events without external graph DBs or cloud LLM keys.

## Commands
- `python3 addons/ontology-observability/scripts/ontology_rca_ctl.py --self-check`

## Guardrails
- Three-clock anti-leakage (`occurred_ms <= ingested_ms <= available_ms <= t0_ms`) with mandatory post-`T0` canary check.
- Refuses generic `Service` types; use `ops:Application`, `ops:DeviceSlot`, `ops:TestTarget`, or `ops:RenderStage`.
- Quarantines unknown entities into `ops:UnregisteredCandidate`.
- Single-prompt fact bundle default; escalate to specialists only when `top1 - top2 < 0.15`.
- Closed-world evidence verifier forbids unreturned citation IDs.
- Pure stdlib provenance firewall blocks external graph/LLM packages, cloud API keys, and unapproved upstream license classes.
- Propose-only mode refuses remediation execution (`PROPOSED_REMEDIATION_EXECUTION_FORBIDDEN`).
