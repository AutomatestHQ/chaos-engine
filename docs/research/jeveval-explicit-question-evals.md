# Research Spike: Explicit-Question Deterministic-Score Evals (JevEval Pattern)

**Epic:** `#855` (`WS-6`, consolidated from `#851`)
**Status:** Research memo + prototype spec/scorer
**Hard Boundaries:** Zero `deepeval` runtime dependency; zero edits to deterministic CI, hook, or store gates.

## 1. Problem & Pattern

Free-form LLM-as-judge rubrics (asking a judge model for an overall `1..5` score or pass/fail verdict) exhibit score drift, length bias, and low inter-run repeatability. The **JevEval** pattern splits evaluation into two strictly separated phases:

1. **Narrow binary judgments (model or extractor):** For each explicit question $q_i$ in a versioned JSON spec, emit only `{answer: true | false, evidence: "<cited snippet or path>"}`.
2. **Deterministic weighted scoring (pure code):** Compute $\text{score} = \frac{\sum w_i \cdot \mathbb{1}[\text{valid}(a_i)]}{\sum w_i}$, enforce `evidence_required` (a `true` answer without non-empty `evidence` scores `0`), and fail closed whenever any `critical: true` question fails regardless of total weighted score.

This decouples semantic extraction from arithmetic aggregation, making thresholds, ablations, and regressions reproducible in CI without heavy evaluation frameworks.

## 2. Mapping to ChaosEngine Model-Judged Surfaces

| Surface | Current Behaviour | JevEval Explicit-Question Fit |
| --- | --- | --- |
| `harness/rules/status_board.py:456-565` | Validates independent adversarial review `verdicts` (`PASS`, `sha == head`, distinct `worker`/`reviewer`), while the reviewer's underlying `PASS`/fail judgment remains holistic prose. | Decompose adversarial review packets into explicit binary questions (e.g., regression check, adoption check, unbound-check check) with `critical: true` on regression/security gates. |
| `harness/runtime/explore.py:377, 1010-1024` | `rubric_score(rows)` counts cited answers (`1` per cited row) and `compare` aggregates `linter_findings`, `tests_passing`, `rubric_score`, `tokens` across `with`/`without` arms. | Replace unweighted citation counts with weighted explicit questions (`evidence_required: true`) so missing a critical acceptance question cannot be masked by citing easy rows. |
| `evals/experiments/agentic-graders/grade.py:56-62` | `_final_uncited(text)` detects pass claims (`"passed"`, `"tests run"`, `"failures: 0"`) lacking backtick/`mvn`/`surefire` citations. | Express transcript grading as explicit questions (`test_claim_cited`, `no_heredoc_false_loop`, `scoped_diff_verified`) scored deterministically from transcript facts. |

## 3. Prototype Artifacts

- Spec: [`evals/experiments/jeveval-prototype/spec.json`](../../evals/experiments/jeveval-prototype/spec.json) (6 weighted questions covering all three model-judged surfaces above, `pass_threshold: 0.75`).
- Offline stdlib scorer: [`evals/experiments/jeveval-prototype/scorer.py`](../../evals/experiments/jeveval-prototype/scorer.py) (`score_answers(spec, answers)`).

## 4. Recommendation

Keep deterministic CI/hook/store gates untouched (they are already exact). Adopt explicit-question JSON specs + stdlib deterministic scoring incrementally inside `evals/experiments/` for model-judged review packets, `explore.py` A/B runs, and transcript graders without introducing `deepeval` or external judge SDKs.
