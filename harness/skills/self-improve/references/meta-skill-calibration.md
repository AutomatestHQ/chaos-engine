# Self-Development Meta-Skill Calibration Loop

Load during post-delivery retrospectives when session friction, wasted turns, gate false positives, or budget creep point to defects in the harness's **own** skills, hooks, or rules.

## 1. Calibration Principle

A self-improving harness must stay **leaner and more accurate** after each cycle—never monotonically append rules or skills when pruning, merging, or narrowing existing triggers solves the failure mode.

## 2. Six-Step Meta-Audit

1. **Collect real session failures:** inspect gate blocks, self-block catch-22s, missed triggers, stale test quarantines, and wasted turns from actual runs (not hypothetical fears).
2. **Trace the failing layer:** classify whether the root cause was:
   - Always-loaded bloat or tight frontmatter descriptions exceeding listing ceilings.
   - Missing sibling coverage (e.g., new execution mode added to one gate but skipped by a read-budget or installer gate).
   - Over-broad or ambiguous trigger keywords causing wrong-skill activation.
3. **Prune & consolidate first:** merge duplicate guidance, delete obsolete rules/quarantines, and demote rare workflows from L1 always-loaded into L2 `references/*.md` cards (`<= 4.5 KiB`).
4. **Calibrate triggers:** ensure skill `description:` frontmatter keeps distinct trigger boundaries (`Use when...` / `Use for...`) with zero synonym collisions across peer skills.
5. **Prove with an executable check:** add a compact table-driven regression test verifying both the fixed behavior and unchanged existing invariants (never rely on prose-only rules when code can enforce it).
   - During eval and grading review, verify implicit factual/process claims against real outputs, reject superficial existence-only checks, and inspect paired assertions flagged as `always_pass_both` (non-discriminating) via `evals/error_analysis.py` (`classify_paired_assertions`) without ever coercing unmeasured `null` token usage to `0` or character counts.
6. **Verify all system budgets:** confirm bundle bytes, skill-listing chars, L1 byte caps, repo hygiene, and all test shards remain green.
