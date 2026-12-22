# Scrum master, five minutes

You do not need Java, and you do not need a SHAFT checkout. Ticket refinement, live plan visibility, and delivery gate hygiene require only this repository.

## Refinement workflow

1. Pull one candidate item (`tool.py intake <ref-or-url>` summarizes raw ticket context, parent/children, and open questions).
2. Split items that combine multiple unrelated changes (`mixed-problems`).
3. Ensure every `AC-*` criterion specifies a concrete pass/fail boundary (`missing-criteria` / `untestable-criteria` guardrails).
4. Record open ambiguities cleanly instead of inventing missing product answers.
5. Exit strictly `ready` or `not ready` via `sdlc_flows.refine`; inspect `sdlc_flows.role_gates("scrum-master")`.

## Live plan tracking (`ce-plan`) & review floor

- Track multi-step deliveries interactively in a clean zero-scrollbar alternate-screen viewport via `ce-plan` or `python3 .chaos-engine/tool.py plan open`.
- Every change — including small copy or test-plan edits — requires at least one fresh-context adversarial intent-match review (`sdlc_flows.review_floor` keeps `waived=false`). Public, irreversible, or outbound work requires two independent reviews.

Coordinate story intent with the [product owner](start-product-owner.md) and executable checks with the [tester](start-tester.md).

## Proof in this repo

```bash
python3 -m unittest tests.scripts.test_sdlc_flows_8059
```
