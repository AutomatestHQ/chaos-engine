# Stage gates: shift-left, Swiss-cheese testing

Test early, in independent layers; the final check is the last layer, not the only one. Enforced for every tracked `*.stage-gates.json` by `scripts/ci/check_stage_gates.py` (CI, pre-push). #820.

Why: defects are cheapest at their own stage ([shift left](https://learn.microsoft.com/en-us/devops/develop/shift-left-make-testing-fast-reliable)); every check has holes, so layers must not line up (Reason, BMJ 2000;320:768, not re-read); stop at the first failure ([fail fast](https://martinfowler.com/ieeeSoftware/failFast.pdf)).

## Declare

`<workflow>.stage-gates.json` (`chaos-engine/stage-gates/v1`): `workflow`, `work_type` (code, media, docs, web, data, other), `risks[]` (id, severity), `stages[]` in run order (id, cost cheap|medium|expensive, `gates[]`, or `exempt` reason on a cheap stage), `final_gate.gates[]`. Gate: id, `layer` (input, static, unit, smoke, metric, review, final), `cost_s`, `check` (`command`, or `manual` with how and evidence), `covers[]`, `fix_hint`, optional `when: "before"`.

## Enforced

SG001 shape, SG002 every stage gated, SG003 final gate, SG004 expensive stage has an input/static/unit/smoke gate before it, SG005 fix hint, SG006 cost_s (early gates at most 300 s), SG007 every risk covered, SG008 blocker covered by 2+ layers, SG009 blocker/major caught before the final stage, SG010 layer and covers valid, SG011 unique ids, SG013 runnable or manual check.

`tool.py stage-gates validate F --coverage` (or `stage_gates.py`) prints the risk map (one-layer rows are holes). `audit [ROOT] [--strict]` checks per-skill `qa.yaml` trees for missing `mechanical` items or single-layer stages. `run F` stops at the first failure with stage, gate and fix hint, pauses at manual gates until `--ack`, logs to `.chaos-engine-state/logs/`.
