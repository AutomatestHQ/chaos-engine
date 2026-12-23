# Multilingual Comms Guard (#1218)
- Write/lint only; human uploads (`hold: awaiting-owner`).
- Triage: `Questions`/`Corrections`/`Praise`/`Bait`(ignore); `<30`-word answer in sentence 1.
- Outliers: separate `short`/`long` medians (`>=4` items).
- Split Unicode words (`[^\W_]+`, strip harakat), never `[a-z]`-only; keep numeric filenames.
- Gate: [verify.py](../../../harness/skills/security-audit/verify.py).
