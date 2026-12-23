# Skill Forge Replay Gates (G1..G5)

Exit codes: `0` pass/promoted/rolled back; `1` lint/validation fail; `2` hard block (collision, bad license, missing 40-hex pin, PII, tombstoned digest, non-loopback endpoint); `3` `EXIT_INCONCLUSIVE` (`<20` cases or no improvement).

1. `G1_invariants`: `skill_overrides.validate_override_payload` passes.
2. `G2_privacy`: `privacy_leak_score == 0` (no PII/secrets).
3. `G3_eval`: `skill_eval.evaluate_suite` 70/30 holdout, dual-run determinism, Wilson 95% LB.
4. `G4_paired`: paired assertions, `0` `treatment_regresses`, `always_pass_both` excluded, `>=25%` discriminating ratio.
5. `G5_beats_baseline`: holdout score beats baseline; ties resolved via GEPA Pareto frontier (`quality`, `token_cost`).
