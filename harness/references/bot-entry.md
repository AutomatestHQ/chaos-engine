# Bot entry

No auto-load (Grok Bot, OpenBot, GPT): Delegation ladder; chaos-control and shaft-mcp use mcp_cli presets. `tool.py entry` loads `identity.md`, `companions/ethics-card.md`, `skills/chaos-engine/SKILL.md`, `companions/style-card.md`; [retrieve](retrieve-first.md).
Fresh worktree: `.chaos-engine/runtime/`. Identity: [H-IDENTITY](execution-workflows.md#commit-identity-h-identity). Never `--no-verify`.
Slice ~90 (`size_waiver`: vertical slice / batch waiver). PDCA cap is 3; `blocking: unverifiable` (`runtime/owner_gate.py`). Never arm `gh pr merge --auto`; `gh pr merge --merge` after required checks are green; owner has authorized the merge. Learning Session after every final delivery. Definition of Done: `tool.py dod <PR>`.

## Mechanical gates

`tool.py ethics-check` on assessment submit / live answer-feed (exit 0; exit 2 `live_feed`). `tool.py pre-done --gate`, `tool.py dod`, `tool.py delete-check`, `tool.py resume`, `tool.py signoff-verify`. Judgement stays prose. backup dir = push.

## Session cap

35m (3 calls). `tool.py checkpoint TASK STEP --start --spec PATH` (`spec-<task>.md`; 4). Ask first: send, pay, delete. No private-skill publish.
