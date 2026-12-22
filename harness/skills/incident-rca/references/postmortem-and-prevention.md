# Postmortem and Prevention

Blameless, actionable.

## Required

- Timeline with timestamps.
- Root cause (5 whys).
- Impact and detection gap.
- Action items with owner and date.
- Detection improvement (alert/test).

## Failure modes

- Blame.
- Vague actions.
- No follow-through.

## Checklist

- [ ] Timeline complete
- [ ] Root cause proven
- [ ] Variants searched ([variant-search.md](variant-search.md))
- [ ] Actions owned
- [ ] Regression test added
- [ ] Fault side attributed (`prompt-or-skill`, `hook-or-guard`, `tool-or-cli`, `memory-or-brain`, `subagent-handoff`, `grader-or-test`, or `environment`)
- [ ] Self-patch diff passed `reflection.check_self_patch_integrity()` (`0` deleted tests, added skips, dropped assertions, or uncensused budget bumps)
