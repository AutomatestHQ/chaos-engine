# Test and CI Discovery

Find how correctness is proven.

## Steps

- Locate test dirs and frameworks.
- Read CI pipeline files.
- Identify required checks and coverage gates.
- Find fixtures, factories, test data.
- Run the smallest test suite; record baseline.

## Failure modes

- Mistaking integration for unit.
- Ignoring flaky/skipped tests.
- Not running baseline before edits.

## Checklist

- [ ] Test commands documented
- [ ] CI gates listed
- [ ] Baseline run recorded
- [ ] Gaps noted
