# Minimal Repro and Bisect

Reproduce smallest, then bisect.

## Steps

- Reduce to minimal input/state.
- Automate repro (script/test).
- Git bisect for regressions; mark good/bad.
- Isolate variable (change one thing).

## Failure modes

- Fixing without repro.
- Bisecting on flaky tests.
- Changing multiple variables.

## Checklist

- [ ] Minimal repro exists
- [ ] Repro automated
- [ ] Bisect range set
- [ ] Single variable changed
