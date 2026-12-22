# Code-Grounded Backlog Grooming & Non-Binding Spec Authoring

Load when grooming open issues, consolidating overlapping tickets into an epic, rewriting thin issues, or preparing an issue body for an autonomous/human implementer.

## 1. Code-First Issue Verification & In-Flight Protection

Before trusting any open issue description:
1. **Fetch live open tickets & active PRs:** run `gh issue list`, `gh issue view <N>`, and `gh pr list --state open`.
2. **In-Flight Ticket & Waiting-PR Immutability:** never edit or close tickets actively targeted by an in-progress session or waiting PR unless explicitly superseding that PR; file net-new findings as additive post-PR issues/epics.
3. **Target-Repo Governance & Queue Preflight:** before opening issues, draining PR queues, or shipping mega PRs, inspect `blank_issues_enabled`, canonical label taxonomy, single-label release-note checks, companion docs repos, provenance manifests, and `GITHUB_TOKEN` vs PAT workflow-trigger rules.
4. **Verify against `HEAD` & reuse-before-reinvent:** search existing `harness/runtime/`, `harness/skills/`, and `addons/` modules to extend rather than inventing parallel stacks; preserve original reporter context when expanding user issues in place.

## 2. Full-Body Spec Authoring Standard

Update surviving tickets via **full-body replace** (never fragment requirements across stacked issue comments):

- **Baseline, Priority & 3-Budget Delta Header:** pin baseline version/commit, priority (`P0`–`P3`), and explicit deltas for `always-loaded-budget.json`, `max_skill_listing_chars`, and `SIZE_CAP`.
- **Root-Cause Anchors & Brand Lock:** cite exact verified `file:line` spans; any visual/SVG/video output must enforce `data-geometry="quantum-mandate-v4"` zero-logo-drift brand assets.
- **Proposed Waves & Acceptance Criteria:** clear, falsifiable behavior checks per wave across Linux/macOS/Windows and boundary partitions.
- **Verification Commands:** concrete test/lint/build commands the implementer can execute directly.
- **Authored-Only Epic Diffs & Generator Replay (`<= 62,000` chars):** embed untruncated `git diff -U1` patches of authored files only, replay deterministic Python `3.14` generators (`harness_index.py --write`, `bootstrap_parts/05.py` `_INSTALL_CATALOG_EMBED`, `sync_ce_ui.py`, `build_bootstrap.py`, `validate_chaos_engine_readme.py --write`, `harness_map.py --write`, `gen_reference.py`) in `## Autonomous Implementation Steps`, prove clean-clone `git apply --check && git apply` (`diff -qr == 0`), and stop micro-trimming prose once `<= 62,000` chars (`< 65,536` limit).
- **Untainted-VM, Zero-Transcript-Taint & Non-Blocking Atomic Publishing:** keep VM-executing threads free of web-browse tool calls (`git clone --depth 1 --filter=blob:none`), avoid UI-blocking cloud file uploads inside unattended subagents, stage out-of-band auth configs directly to `0600` disk files rather than transcript reads, and never dump cloned external `SKILL.md` / prompt-instruction files or external ticket bodies into the LLM transcript prior to an outbound `git push` or REST mutation. Execute clone (`capture_output=True`), deterministic edits, commit, `0700` `GIT_ASKPASS` push, remote SHA verification, and `finally:` secret cleanup inside one atomic script invoked via a clean `python3 /tmp/<job>.py` command string; if a background worker stalls in a blocked UI confirmation state, leave it untouched and dispatch a fresh pre-diagnosed atomic worker.
- **External Upstream OSS PR Preflight:** audit target `AGENTS.md`/`CONTRIBUTING.md`/org standards, check open/closed PRs for duplicates, exclude `AGPL-3.0`/`GPL`/proprietary sibling components from `MIT`/`Apache-2.0` contributions, enforce competitor-trademark bans via unit tests, and report executed vs. unexecuted local checks honestly.

## 3. Embed the Non-Binding Reference Clause

Include this calibration principle near the top of every engineering spec so implementers verify reality over stale assumptions:

> **Non-Binding Reference:** Treat proposed waves and commands as high-signal guidance, not a rigid contract. Inspect live code first; challenge, simplify, or refine placement and steps whenever live evidence reveals a cleaner or safer path.
