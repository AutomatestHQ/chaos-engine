# Unit and component testing

On demand. Load this for an isolated code unit, a mounted GUI component, or an in-process API or service component. Do not load a second spoke this turn.

Delegate framework syntax through `route(pack_kind, addon_present, denied)` in [route.py](../route.py). This skill stays language-agnostic.

## Load one

| Question | Load |
| --- | --- |
| Isolation, invalid partitions, BVA, branch coverage | [isolation.md](isolation.md) |
| JUnit 5/6, TestNG, or Maven Surefire config | [junit](junit.md), [testng](testng.md), [surefire](maven-surefire.md) |
| OOP, Java 17/21+, strict TypeScript | [oop](../../engineering-craft/references/oop-principles.md), [java](../../engineering-craft/references/java-coding.md), [ts](../../engineering-craft/references/typescript-coding.md) |
| Hub, risk depth, oracles | [test-engineering](../SKILL.md) |

## Rules

- One invalid partition per test so one fault does not hide another.
- 2-value BVA is the on-point and one off-point. 3-value BVA is `min-1`, `min`, `min+1` or `max-1`, `max`, `max+1`.
- 100% branch coverage subsumes statement coverage. Do not claim statement coverage as branch coverage.
- A component test mounts the component and asserts what the user can observe. It does not boot the whole system.
- An in-process service test calls the service in the same process. It is not a wire test. Wire tests belong to [api-integration-testing](api-integration-testing.md).
- No blind sleep. No `assert True`. No production URL or live PII.
- **2-tier verification fast-loop:** keep inner-loop Tier-1 runs `<30s` (targeted module + single new/modified `test_*.py` before push; no inner-loop coverage, clean builds, upstream rebuilds, or serial CI matrices); delegate Tier-2 full/coverage/matrix suites to CI (or `#600` topic-split runs).
