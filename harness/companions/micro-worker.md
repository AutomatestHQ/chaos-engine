# Micro-Worker Loop Card

Run ONE open item from `tool.py resume TASK` per turn. Stay inside its files.

1. Read `tool.py resume TASK`, `TASK.scratch.md`, and the item's files only.
2. Make the smallest edit for the item's goal. Never weaken or delete tests.
3. Run the item's Check. On 2nd consecutive failure: STOP editing (gate locks writes); return `architect-escalation-required` if cross-file, `split I<n>` once if scope is split-ready, or mark `blocked` until `tool.py architect replan`.
4. Run `tool.py checkpoint TASK --item <id> --status <status> --next "<next>"`.
