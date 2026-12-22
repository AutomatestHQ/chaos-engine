# Delivery loop

Source of truth: [router](../../harness/skills/chaos-engine/SKILL.md#check-and-deliver), [overview](../guides/overview.md).

Work defaults to **single mode**: one autonomous engineer hydrates requirements, checks the Business KB, implements bottom-up waves on a fresh branch from `origin/main`, verifies all local test and budget gates, opens a **Draft PR**, triggers one **fresh-context adversarial review** in parallel with CI, fixes every finding, and marks the PR **Ready for Review**.

![5-Layer Portable Hook Pipeline](../assets/chaosengine-hook-pipeline.svg)

```mermaid
flowchart LR
    accTitle: Delivery loop
    accDescr: A task moves from intake and research through solo branch waves, Draft PR, fresh-context adversarial review, and ready merge.
    Intake[Intake & Retrieve] --> Plan[Seed ce-plan & Fresh Branch]
    Plan --> Wave[Solo Bottom-Up Waves + Push]
    Wave --> Gates[Pre-Done, Lint & Shards]
    Gates --> DraftPR[Draft PR + Adversarial Review]
    DraftPR --> Ready[Fix Findings -> Ready PR]
```

## Enforcement across hosts

- **Hooked hosts (Claude, Cursor, Gemini, Copilot CLI, OpenCode, etc.):** Run `launch.py` / `launch.js` at `SessionStart`, `PreToolUse`, `PostToolUse`, and `Stop`, optionally routed through a local < 5 ms `hook_daemon.py` worker.
- **Hookless hosts:** Run `tool.py entry` on session start and `tool.py pre-done --gate` before claiming done, producing identical receipts without drift.
- **Business KB & walkthroughs:** Product domain edits update the vault/KB (`tool.py kb build-kb && tool.py vault lint`), and user-facing web UI flows can generate synced video + `.vtt`/`.srt` + Markdown guides via `tool.py guide-video`.

## Next steps

- [How ChaosEngine thinks](how-chaosengine-thinks.md)
- [Architecture & trust boundaries](../guides/architecture.md)
- [Choose a workflow](../how-to/choose-a-workflow.md)
