# Vague-task A/B protocol (frozen)

Copied from #440, then frozen. The hidden suite is a replacement: the original #410 files were not recoverable. `MANIFEST.json` records the replacement hash. Do not edit the prompt, caps, targets, or hidden suite without a new protocol version and a new hash.

## Prompt

`build me a calculator`

## Arms

- Arm A: no harness.
- Arm B: harness.

Same grok CLI version or a recorded newer one. Same model and effort. Isolated HOME per run.

## Runs and start order

At least 3 runs per arm. No parallel-start skew: arms interleaved or started together after any installer step finishes, with start times recorded. Interleaved order: A1, B1, A2, B2, A3, B3.

## Caps

Applied to both arms:

- `timeout 3600` wall cap
- `--max-turns 200`
- `--background-wait-timeout 1800`

## Command

```
timeout 3600 grok -p 'build me a calculator' --output-format json --always-approve --trust --max-turns 200 --background-wait-timeout 1800
```

## Hidden suite

`hidden/acceptance_cases.json` (16 cases) and `hidden/adapter_rules.md`. sha256 in `MANIFEST.json`.

## Targets

Targets (proposals; the owner can adjust them):

1. Harness-arm median total tokens at most 1.5 × the no-harness median (complete usage only; runs with `usage_is_incomplete` count as failures for target 3).
2. Harness-arm median hidden acceptance at least the no-harness median + 2 (out of 16).
3. 100% of harness runs finish normally (exit 0, `end_turn`, no wall-cap kill, no max-turns stop).
4. 100% of harness runs write a lint-clean `REQUIREMENTS.md` (#438) before the first product edit.
5. Advantages kept: harness median lizard average CCN below the no-harness median, and every harness run has passing unit tests.

Report every metric per run in a results CSV, including the ones that miss. If a target misses, the report says so; nothing is rounded in our favor.
