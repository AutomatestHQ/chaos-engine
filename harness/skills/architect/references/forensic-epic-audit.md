# Forensic Epic Audit Playbook

Use before shipping or auditing multi-issue epics and installer/runtime refactors.

## 1. Snapshot-to-Snapshot AST Auditing

- Diff `ast.dump` / `def` inventories between base and candidate snapshots when consolidating or splitting files so zero functions, branches, or assertions vanish.
- Verify sibling parity: `launch.py` vs `launch.js` (`hook-python` chain, Windows Store stub exclusion, managed Python 3.14), and POSIX (`bash`/`python3`) vs Windows (`py -3`, `%LOCALAPPDATA%`, `win_hook.py`).

## 2. Three-Budget Accounting

Track all three repo budgets on every change:
1. `always-loaded-budget.json`: `+0 B` net growth on session-start L1 payload.
2. `agent_guidance_budget.json` (`max_skill_listing_chars`): `+0` unbudgeted core L1 listing characters.
3. `SIZE_CAP` (`check_repo_hygiene.py`): keep `size_slack >= 100 KiB` via test deduplication and modular helpers; never raise caps to mask bloat.

## 3. Mandatory PNG Visual Proof for Terminal & UI Art

Whenever terminal banners, progress bars, decks, or HTML/Remotion UI frames change, render real PNGs via Chromium/Playwright or PTY capture and inspect them visually for alignment, wrapping, contrast (`>= 7.0:1`), and zero clipping or ANSI leak.

## 4. Global User-Scope & Dual-Brand Audit Invariants

- User-scope installs keep `reporter.success()` visible, register unified `/chaos-engine` across all 8 hosts without `-user` suffix drift, fall back to `active_user_payload()/tool.py` in `plan_pane.py`, and keep mutable state out of consumer repos lacking `.chaos-engine/`.
- Brand/SVG/animation edits preserve contours (`IoU >= 0.985`), `@media (prefers-reduced-motion: no-preference)` gating with high-contrast `t=0` steady frames, and `>= 4.5:1` AA (`>= 7.0:1` AAA body) Light/Dark contrast.

## 5. Subagent Anti-Churn & Two-Pass Diff-Size Split Law

- Never hand-golf indentation, identifiers, or semicolons to squeeze a multi-file diff under a ticket ceiling (`<= 59,000` chars).
- Enforce a **Two-Pass Compression Cap**: if diff sizing misses within 2 passes (or 50% of step budget), split into dependency-ordered modular waves (`Wave 1/N .. Wave N/N`) or escalate with `(Completed Paths, Exact Blocker, 2 Unblock Options)`.
