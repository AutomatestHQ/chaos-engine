# How ChaosEngine thinks

Source of truth: [identity](../../harness/identity.md#principles), [router](../../harness/skills/chaos-engine/SKILL.md#triage).

ChaosEngine matches exploration, planning, and verification effort to the true blast radius of the request. Small reversible fixes move fast without ceremony; multi-wave or public-contract work earns structured specs, code-backed impact checks, and fresh-context adversarial review.

```mermaid
flowchart TD
    accTitle: Triage to depth
    accDescr: One file stays a direct fix, one module gets a short plan, and a public contract gets a written spec.
    A[Request] --> B{Blast radius}
    B -->|1 file / localized| C[Read, fix, prove]
    B -->|Multi-file feature| D[Seed ce-plan + KB impact]
    B -->|Public contract / mega epic| E[Spec + Waves + Adversarial review]
```

## Core mental models

1. **Retrieve before broad grepping:** Check `tool.py retrieve` (or `tool.py kb impact` on product code) first so symbol callers, existing business rules, and Level 2 skill cards (`harness-index.json`) guide reads cleanly within a <15 ms offline BM25 index.
2. **Reuse before adding:** Before writing a new module or helper, inspect live `HEAD` and unify shared primitives (for example, `proc_utils.py`, `atomic_io.py`, and existing test suites).
3. **Challenge specs against code:** Issue descriptions and implementation hints are high-signal inputs, never blind orders; if live code reveals a cleaner or safer abstraction, simplify without breaking acceptance criteria.
4. **Two-strike replan rule:** Two failed fix attempts on the same root hypothesis trigger `tool.py architect replan` rather than blind third patches.
5. **Measured truth only:** Claims of completion cite the exact command run and verified counts after the final edit.
6. **Dual-scope asymmetry & composite progress:** Resolve executables from `project -> git_main_root -> active_user_payload` while keeping mutable stores project-bound, and judge long-running jobs by multi-signal progress (stdio + tree CPU + DB/WAL growth) rather than rigid wall-clock cutoffs.

## Next steps

- [Delivery loop](delivery-loop.md)
- [Memory and retrieval](memory-and-retrieval.md)
- [Safety gates](safety-gates.md)
