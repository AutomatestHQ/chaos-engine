# Product owner, five minutes

You do not need Java, and you do not need a SHAFT checkout. Stories, acceptance criteria, and verified Domain Vault briefs are the core artefacts.

## Start

1. Install ChaosEngine into the repository holding your specs ([INSTALL.md](../install.md)). Any supported host works cleanly.
2. Pull an existing Jira, Azure DevOps, GitHub, or GitLab ticket automatically via `python3 .chaos-engine/tool.py intake <ref-or-url> --seed-plan`, or author one crisp problem statement with user-visible bounds.
3. Add falsifiable acceptance criteria (`AC-1..AC-n`). Ambiguous adjectives without measurable numbers (`fast`, `clean UX`, `TBD`) stay flagged under `## Ambiguities & Open Questions`.
4. Leave the item not ready until acceptance criteria pass refinement without mixing independent problems.

## Gates

The ready gate rejects items with named diagnostics: missing criteria (`missing-criteria`), untestable wording (`untestable-criteria`), or mixed unrelated work (`mixed-problems`) via `sdlc_flows.ready_gate` and `sdlc_flows.refine`. One adversarial intent-match review applies even to small edits; high-stakes changes require two reviews. Hand ready items to a [tester](start-tester.md); flow cadence belongs with the [scrum master](start-scrum-master.md).

## Proof in this repo

```bash
python3 -m unittest tests.scripts.test_sdlc_flows_8059
```

## Built-In Product, Business & Executable DSL Layer Studio

To build a full git-excluded `L0 -> L1 -> L2` Product Knowledge tree, 6-state Code-vs-Tracker Traceability Matrix, project-specific Business DSL (`wiki/dsl/spec.json` + Contextive YAML glossaries + AST drift ratchet), `ce-learning-syllabus/v1` Deep Research Scout packets, and Resident Product Owner / Domain Consultant skill:

1. `python3 .chaos-engine/tool.py intake <project-or-board-url> --crawl`
2. `python3 .chaos-engine/tool.py kb bootstrap-layers --seed-scouts`
3. Dispatch isolated web Scouts from `.chaos-engine-user/raw/research-runs/<track_id>/scout-prompt.md` and pin verified reports via `python3 .chaos-engine/tool.py kb ingest-scout --track <track_id> --url <primary-url> --report-file <report.md>`.
4. Verify comprehension & DSL conformance via `python3 .chaos-engine/tool.py kb eval`, and precede every BAU change with `python3 .chaos-engine/tool.py kb bau-delta` + `python3 .chaos-engine/tool.py kb brief "<target>"`.
