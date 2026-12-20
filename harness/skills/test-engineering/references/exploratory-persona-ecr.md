# Exploratory Persona ECR
L2 (`is_origin_only:false`; +0B L1/+0 list). [ecr_witness.py](../../../runtime/ecr_witness.py).
## Loop
1. **Explore:** 2-4 personas (`shaft-cli --session <p>`/`ChaosControl` `#1035`), turn budgets.
2. **Witness:** 1-shot clean replay; unconfirmed -> `unverified_observations`.
3. **Compile:** Confirmed -> `shaft.ecr.trace/v1`/`.knownDefect()`, off L6 oracles.
4. **Replay:** Zero-LLM CI, no secrets.
## Handback
JSON (not `report.md` alone): `persona`,`turns_used`/`turn_budget`,`routes_visited`,`candidates`,`errors`. Missing -> `missing_handback`.
## Merge
`gate_witness_replay`: require `witness_replayed` & `witness_confirmed`. `merge_persona_findings`: dedupe `(route,fingerprint)`, max severity (`blocker>high>medium>low`), union `personas`, map `shaft.ecr.trace/v1` -> `covered_routes`,`locked_defects`,`coverage_pct`.
## Guardrails
Block unapproved L6/oracle edits, cross-origin secrets, unconfirmed payments, unredacted JWT/key/auth/cookie traces. Clean-room: `web-agent-testers`(MIT),`explore-compile-replay`(Apache-2.0),`mobile-agent-testers`(MIT); `#1108`.
