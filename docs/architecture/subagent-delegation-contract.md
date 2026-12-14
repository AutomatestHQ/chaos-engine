# Subagent Delegation Contract (`ce-subagent-contract/v1`)

## Scope & Budget Placement
- **Layer**: L2 On-Demand Architecture Reference (`+0 B` L1 `always-loaded-budget.json`, `+0` `host_skill_metadata_globs`).
- **Validator & Brief Generator**: `harness/scripts/orchestration_preflight.py` (`--check-subagent-brief`, `--airgapped-fixture-test`, `--emit-subagent-brief`, `--self-test`).

## Two-Vector Taint Isolation vs. Execution Pre-Authorization

Subagent stalls and mid-run policy blocks stem from conflating **web-taint isolation** with **outbound network disablement**. `ce-subagent-contract/v1` separates them strictly:

| Axis | Allowed / Pre-Authorized | Strictly Forbidden |
| :--- | :--- | :--- |
| **1. `untainted_vm`** | Out-of-band parent-staged credentials unlinked in `finally: os.unlink(...)`; in-memory inspection prior to mutations | Web-taint tools (`google:*`, `web_browser_agent`, `image_agent`, in-subagent `drive:*`), forwarded web-tool skills, pre-mutation external stdout dumps |
| **2. `pre_authorized_full_network`** | Outbound HTTPS to SDK mirrors (`dl.google.com`), Maven Central, PyPI, npm, crates.io, and GitHub REST/GraphQL/Git Data (`Accept-Encoding: gzip`, `Connection: close`, 4-attempt retry) | Artificial `"100% OFFLINE"` / `"ZERO network calls"` brief bans (unless `--airgapped-fixture-test` is passed explicitly) |
| **3. `pre_authorized_full_vm`** | Full VM process/filesystem/toolchain execution; `/tmp` scratch routing when workspace headroom `< 100 MB` | Interactive `ask_question` prompts (`interactive_questions=forbidden`, `0` questions) |
| **4. `owner_escalation_and_stall_replacement`** | Immediate structured return `(Completed & Staged Paths, Exact Blocker, 2 Unblock Options)` on genuine auth/policy block or `>= 50%` budget burn; proactive parent kill-and-replace on stalled workers | Silent infinite retry loops or waiting on frozen workers |
