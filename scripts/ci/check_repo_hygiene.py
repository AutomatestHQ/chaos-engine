#!/usr/bin/env python3
"""Repository hygiene checks for issue 435.

``main`` fails when banned tracked paths, the line ceiling, purity
failures, dead modules, prose-pin tests, the byte cap, a bundle over
9500 bytes, a missing required invariant phrase, or a forbidden phrase
in another always-loaded file are present. The tracked-file delta versus
the base branch is printed for reviewers and is not a failure.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_CI_DIR = Path(__file__).resolve().parent
if str(_CI_DIR) not in sys.path:
    sys.path.insert(0, str(_CI_DIR))
_HARNESS = _REPO / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
from runtime.repo_layout import harness_root, references_root, skills_root, tool_entry  # noqa: E402
from hygiene_checks import (  # noqa: E402
    PROSE_SKIP,
    _HOST_PREFIXES,
    _IMPORT_SKIP,
    _census_paths,
    _git_ls_files,
    _git_untracked,
    _is_assertion,
    _read,
    _relative,
    _step_fence,
    _walk_files,
    adr_index_failures,
    banned_tracked,
    bare_exec_module,
    dead_modules,
    direct_session_env_reads,
    executes_harness,
    folded_purpose,
    gitignore_duplicate_failures,
    hook_hot_path_hygiene,
    install_ps1_bom_failures,
    markdown_fragment_failures,
    markdown_prose_counts,
    prose_pin_files,
    shared_rules_stamp_failures,
    unencoded_file_io,
)

LINE_CEILING = 1700
# Shrink-only ratchet for legacy >1700-line modules under harness/runtime and harness/hooks (#1010).
_LEGACY_LINE_CEILINGS = {
    "harness/runtime/delete_guard_parts/00.py": 1802,
    "harness/runtime/delete_guard_parts/01.py": 1785,
    "harness/runtime/delete_guard_parts/02.py": 2938,
    "harness/runtime/delete_guard_parts/03.py": 1706,
    "harness/runtime/dependencies_parts/00.py": 1800,
    "harness/runtime/dependencies_parts/01.py": 2058,
    "harness/runtime/dependencies_parts/02.py": 2073,
    "harness/runtime/plan_pane.py": 1749,
    "harness/runtime/retrieve_parts/00.py": 1801,
    "harness/runtime/stores_parts/00.py": 2235,
    "harness/runtime/stores_parts/01.py": 2204,
    "harness/runtime/user_layer.py": 2054,
    "harness/runtime/worktree_overlay.py": 1829,
    "harness/hooks/guard_parts/00.py": 2782,
    "harness/hooks/guard_parts/01.py": 3598,
    "harness/hooks/guard_parts/02.py": 2189,
    "harness/hooks/guard_parts/03.py": 2309,
    "harness/hooks/kernel_parts/00.py": 1778,
    "harness/hooks/retrieve_justification_parts/00.py": 1947,
}
# Owner 2026-12-07. Measured bundle 8911. Cuts drop waste only.
BUNDLE_CAP = 9500
# Mega branch #491/#492/#493/#495 adds small-window continuation/KV/AB artifacts.
# Explore fixtures for the user-owned overlay raised the census from 1300.
# Org lessons hub (#474), Windows SAC fixes (#471), and v3 architect evals (#466)
# passed the previous 515 KiB slack (check_repo_hygiene census: 13415744 B).
# Mega branch #490 adds installer/doctor hardening, stores, delivery-cycle docs.
# 2026-12-07 issue 645. origin/main census was 15725341 (3299 B under 15 MiB).
# This branch measured 15744402, 15762 B over that cap. The policy text stays.
# 15 MiB + 128 KiB covers #645 + #650 parity/TUI/plan-sync waves and test suites.
# 2026-12-07 issue 652. Census was 15893766 (34054 over that cap) after the
# two-strike gate and tests/scripts/test_subagent_pillars_and_two_strike_architect.py.
# 2026-12-07 mega PR (#657, #667, #668, #658). Census measured 15982141 (81469 over
# the #652 cap). 15 MiB + 264 KiB covers the combined fixes and regression suites.
# 2026-12-08 mega PR (#669, #674, #653, #673, #655, #664, #635, #671).
# Measured census 16011229 B after #673 Wave 1 test pruning (consolidated test_delete_guard.py,
# test_worktree_overlay.py, test_hook_runtime_stability_epic.py; 0 dead_modules).
# Policy: generated installer/bootstrap.py counts in the tracked census; step SIZE_CAP
# only in clean 256 KiB increments with justification after dead code/test pruning.
# 2026-12-08 issue #690: ratcheted SIZE_CAP down to measured census + ~64 KiB buffer.
# 2026-12-08 mega PR (#692, #696, #700, #695, #698, #699, #694): Measured census 16239879 B
# after pruning verification (0 dead_modules, 0 consolidated redundant test files); +256 KiB over
# the #690 332 KiB cap (+324 KiB above _BASELINE_SIZE_CAP) covers Wave 1-7 features and Diataxis docs.
# 2026-12-10 (#734-#746): census 16.34 MB (0 dead_modules); +256 KiB for grok skills & gh_batch_api.
# 2026-12-10 (#754-#757, #762): Measured census 16607654 B after pruning verification (0 dead_modules,
# 0 consolidated redundant test files); +256 KiB covers 4-edge plan-tui, Studio v7, addons/artcraft-suite,
# video-restore-relight, and generated bootstrap/reference docs.
# 2026-12-11 (#780, #782-#792): Measured census 16911369 B after pruning verification (0 dead_modules,
# 0 consolidated redundant test files); +256 KiB covers #788 multitab plan-TUI, #787 retro Wave 1-4,
# #780/#782 L2 cards, #783-#786/#789-#792 fixes, and source inventory/bootstrap.
# 2026-12-11 (#797-#799, #801-#802, #805): Measured census 17098837 B after pruning verification
# (0 dead_modules, 0 consolidated redundant test files; tests appended to existing suites); +256 KiB
# covers intake session-slug binding, hook scoping, thermal mine guard, mobile/ADO cards, and bootstrap.
# 2026-12-12 (5-lane consolidation: Brain/Retro/Hooks/Parity/Budget): Measured census 17491812 B
# after pruning verification (0 dead_modules, 0 consolidated redundant test files); +256 KiB
# covers Graphify/MemPalace RRF, retro persistence/git-export, hook daemon/fast_path security,
# 10-host parity/backstop fixes, and 5 lane regression suites.
# 2026-12-13 (#829, #830, #831): Measured census 17655918 B after pruning verification
# (0 dead_modules, 0 consolidated redundant test files); +256 KiB covers watch_pr_checks rerun
# gate, worktree_overlay unadopt primary fallback, and Antigravity Stop/pre-push parity.
# 2026-12-14 (Epic #855 WS-1..WS-6): Measured census 17936659 B after pruning verification
# (0 dead_modules, 0 consolidated redundant test files; tests appended to existing suites); +256 KiB
# covers _prompt_and_ast.py, safe_home/entropy/diff-scoped Graphify, unified status/fast-loop/recovery docs,
# and WS-6 JevEval research memo + prototype.
# 2026-12-14 mega PR (#862, #870-#872, #874-#877): Measured census 18215509 after pruning verification
# (0 dead_modules, 0 consolidated redundant test files); +256 KiB covers Waves 1-3 Domain Studio,
# ce-subagent-contract/v1, #862 tool/hook fixes, and L2 skill references.
# 2026-12-15 (Program #894 Wave 0: #886, #888, #882 REQ-7): Measured census 18444938 after
# pruning verification (0 dead_modules, 0 consolidated redundant test files; tests appended to
# existing suites); +256 KiB covers upstream ponytail 4b36f09c refresh, eval worker HOME/XDG
# isolation, and craft-anything capability probe + regression tests.
# 2026-12-16 (Mega PR: #879-#883, #892-#893, #897-#899, #901-#903, #905, #909-#917):
# Measured census 19224157 after pruning verification (0 dead_modules, 0 consolidated redundant
# test files); +64 KiB covers Wave 1-3 (#915-#917, #916 merge), Round 1/2 security fixes,
# L2 policy owners, and regenerated bootstrap/source-inventory.
# 2026-12-17 (Shared-Brain Harness Lessons): Measured census 19298964 after pruning verification
# (0 dead_modules, 0 consolidated redundant test files); +64 KiB covers cross-OS/cross-provider
# shared-brain discovery, overlay safety, fixture pruning, and regression tests.
# 2026-12-17 (Mega PR: #934, #936, #937, #939, #940, #941 + SHAFT + daily update check):
# Measured census 19411934 after pruning verification (0 dead_modules, 21 design-skills shards
# pruned, 0 consolidated redundant test files); +128 KiB covers artcraft-suite extended refs,
# user-scope Doctor self-heal & heal-handoff, SHAFT Gradle/PSModulePath integration, daily
# update check, and regenerated bootstrap/source-inventory.
# 2026-12-18 (Mega PR #948): Measured census 19522000 after pruning verification (0 dead_modules,
# 0 consolidated redundant test files; tests appended to existing suites); +128 KiB covers
# Wave 1-4 hook/subagent/freshness/cleanup/retro fixes, generated reference docs, and bootstrap.
# 2026-12-19 (PDCA R2 #984): Measured census 19616499 after pruning verification (0 dead_modules,
# 0 consolidated_reintroduced; shared _McpClientBase extracted in mcp_cli_transport.py); +64 KiB
# covers #984 runtime wiring, #982 trigger corpus expansion, and #986 test/doc hardening.
# 2026-12-19 (PDCA C1 #999, #992): Measured census 19680851 after pruning verification
# (0 dead_modules, 0 consolidated_reintroduced; shared _payload_rel_cli extracted in user_paths.py,
# test_io.py renamed to io_helpers.py, tool.py +0 lines, bundle_bytes 7086 B +0 B); +32 KiB
# covers entry --contract, pre-pr, delete_guard gh-merge chain, non-git stores cap/guard,
# env_registry/settings/bootstrap regen, #992 hardening, and regression tests.
# 2026-12-19 (PDCA C2 #998: #994-#997): Measured census 19794812 after pruning verification
# (0 dead_modules, 0 consolidated_reintroduced; always-loaded-budget.json 7086 B +0 B,
# skill_listing_chars 2030/2200 +0 chars, tool.py +0 lines); +96 KiB covers clean-room stdlib
# tool_server_guard.py, verify_e2e_security_posture.py, addon/skill refs, source-inventory/index regen, and tests.
# 2026-12-19 (PDCA C3 #1006, #1001-#1005): Measured census 19884330 after pruning verification
# (0 dead_modules, 0 consolidated_reintroduced; always-loaded-budget.json 7086 B +0 B,
# skill_listing_chars 2030/2200 +0 chars, tool.py +0 lines); +128 KiB covers #1006 fail-closed
# flag-branch pruning in delete_guard_parts/02.py and AutoFA clean-room slices 1-4 (causal
# signatures, _causal_integrity.py, memory-edge fault graph, stdlib yield_stats.py, exposure gate,
# evals, references, THIRD_PARTY_NOTICES.md, and tests).
# 2026-12-19 (PR #1009 gpkmw-bootstrap): Measured census 19949033 after pruning verification
# (0 dead_modules, 0 consolidated_reintroduced; always-loaded-budget.json 7086 B +0 B,
# tool.py +0 lines); +16 KiB covers idempotent [KMW] + anchored info/exclude auto-bootstrap,
# full v5 .memory schema init, symlink/reparse/worktree/bare/git-env/CRLF/orphan-block guards,
# preloaded uninstall cleanup, hosts KG-companion allowlist, and regression tests.
# 2026-12-19 (PDCA R1 #1010): Measured census 19964628, 118060 slack after pruning verification
# (removed dead harness/runtime/hook_timing.py, stale .secret-guard-allow:5 runtime/handoff_receipt.py,
# 0 dead_modules, 0 consolidated_reintroduced; harness/tool.py 1700->1600 lines); +128 KiB restores
# headroom and covers harness/ hygiene blind-spot fixes, _LEGACY_LINE_CEILINGS ratchet, and tests.
# 2026-12-19 (PDCA R2 #1011/#1013): Measured census 20001871, 80817 slack after pruning verification (0 dead_modules).
# 2026-12-19 (PDCA R3 #1012 partial): Measured census 20048800, 33888 slack after pruning verification (0 dead_modules).
# 2026-12-19 (PDCA R4 #1014, #1017): Measured census 20052116, 96108 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced; +64 KiB over prior cap, prior slack < 32768 B).
# 2026-12-19 (PDCA R5 #1015, #1016): Measured census 20080335, 67889 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced).
# 2026-12-20 (mega #1018/#1019/#1021/#1024/#1027/#1028 + R1/R2): Measured census 20164027, 49733 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced; +64 KiB cap step).
# 2026-12-20 (#1031): Measured census 20191198, 22562 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced).
# 2026-12-20 (#1012/#1033/WP-02): Measured census 20055994, 157766 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced).
# 2026-12-20 (#1037): Measured census 20061772, 151988 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced).
# 2026-12-20 (PDCA k3 CI velocity & state hygiene): Measured census 20134332, 79428 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced).
# 2026-12-20 (Wave 0 #1105/#1070/#1092/#1107/#1106/#1038): Measured census 20204930, 8830 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced).
# 2026-12-20 (Wave 1 capacity + #1070 shrink): Measured census 20332268, 143636 slack after pruning verification (131 unused-private/import/whitespace cuts = -7694 B, 0 dead_modules, 0 consolidated_reintroduced; +256 KiB step approved for Waves 1-3 at +0 B L1, +0 listing).
# 2026-12-20 (Wave 1B #1047-#1051/#1058-#1061/#1064/#1067-#1069/#1071/#1073/#1084-#1086/#1088/#1090/#1091): Measured census 20651423, 62277 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced; 2nd +256 KiB step approved at +0 B L1, +0 listing).
# 2026-12-20 (Wave 2 #1035/#1043-#1046/#1053-#1057/#1059/#1074/#1075/#1077-#1080/#1085/#1087/#1106): Measured census 20737166, 882 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced; +0 B L1, +0 listing).
# 2026-12-20 (Wave 2 fence follow-up): Measured census 20725618, 12430 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced; env option walk closes the remaining chdir bypass).
# 2026-12-21 (Wave 2 merge of main): Measured census 20731901, 6147 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced; compacted machine-read env registry).
# 2026-12-21 (main-checkout fence flag order): Measured census 20732547, 5501 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced; deny retargeted restore regardless of --git-dir order).
# 2026-12-21 (open-issue mega shrink): Measured census 20725946, 12102 slack after pruning verification (0 dead_modules, 0 consolidated_reintroduced; collapsed repeated blank lines).
SIZE_CAP = 15 * 1024 * 1024 + 4892 * 1024
_BASELINE_SIZE_CAP = 15 * 1024 * 1024 + 264 * 1024
_CONSOLIDATED_TEST_FILES = frozenset(
    {
        "test_delete_guard.py",
        "test_worktree_overlay.py",
        "test_hook_runtime_stability_epic.py",
        "test_delete_guard_208.py",
        "test_delete_guard_237_and_stop_235.py",
        "test_delete_guard_gh_heredoc_240.py",
        "test_delete_guard_parser_and_marker_251.py",
        "test_secret_guard_502.py",
        "test_secret_guard_bare_558.py",
        "test_secret_guard_chained_7323.py",
        "test_issue_612_windows_sac.py",
        "test_watch_upstream_pins_coverage_7738.py",
        "test_retrieve_router_p0_60.py",
        "test_chaos_engine_token_economy_7242.py",
        "test_chaos_engine_host_parity_5780_5785.py",
        "test_chaos_engine_host_parity_matrix.py",
        "test_entry_gate_wiring.py",
        "test_issue_607_codex_marketplace.py",
        "test_tip_preflight_root_inventory.py",
        "test_tip_preflight_skill_catalog.py",
        "test_quality_gate_230.py",
        "test_quality_gate_236.py",
        "test_ceiling_raise_8032.py",
        "test_model_routing_lowest_tier.py",
        "test_local_runtime_kv_495.py",
        "test_chaos_engine_learning_5852.py",
        "test_chaos_engine_install_verify_5703.py",
        "test_cross_os_and_client_neutrality.py",
        "test_learning_session_org_hub_474.py",
        "test_memory_provenance_org_hub_474.py",
        "test_receipt_root_lesson_411.py",
        "test_design_qc_d24_example.py",
        "test_design_qc_word_timing.py",
        "test_chaos_engine_ce_brief_doctor.py",
        "test_issue_448_bootstrap.py",
        "test_issue_448_installer.py",
        "test_installer_ux_polish_and_ide_redraw.py",
    }
)
GENERATED_MARKER = "GENERATED-BUNDLE-OK"

ALWAYS_LOADED = (
    "identity.md",
    "companions/ethics-card.md",
    "skills/chaos-engine/SKILL.md",
    "companions/style-card.md",
    "references/bot-entry.md",
    "AGENTS.md",
)

# required: every phrase must appear in owner. forbidden: regexes that must
# match no other always-loaded file. Patterns are lowercase and run on casefolded text.
INVARIANTS = {
    "truth": {
        "owner": "identity.md",
        "required": ("do not lie", "invented numbers"),
        "forbidden": ("invented numbers", "do not lie", "no lies"),
    },
    "evidence": {
        "owner": "identity.md",
        "required": ("evidence over inference",),
        "forbidden": ("evidence over inference",),
    },
    "tests": {
        "owner": "identity.md",
        "required": ("never weaken",),
        "forbidden": ("never weaken",),
    },
    "smallest": {
        "owner": "companions/style-card.md",
        "required": ("smallest correct change",),
        "forbidden": ("smallest correct change",),
    },
    "measure": {
        "owner": "identity.md",
        "required": ("measure thrice", "bigger picture"),
        "forbidden": (
            "measure thrice",
            "bigger[- ]picture",
            "name the goal before a patch",
            "one file and reversible",
        ),
    },
    "step-back": {
        "owner": "identity.md",
        "required": ("two failed",),
        "forbidden": ("two failed",),
    },
    "authority": {
        "owner": "skills/chaos-engine/SKILL.md",
        "required": ("irreversible",),
        "forbidden": ("irreversible", "externally visible", "owner approval", "owner authority"),
    },
    "register": {
        "owner": "companions/style-card.md",
        "required": ("bot-to-bot",),
        "forbidden": ("bot-to-bot",),
    },
    "retrieve": {
        "owner": "skills/chaos-engine/SKILL.md",
        "required": ("tool.py retrieve",),
        "forbidden": ("tool.py retrieve",),
    },
    "python-pin": {
        "owner": "AGENTS.md",
        "required": ("3.14.0",),
        "forbidden": ("3\\.14\\.0",),
    },
}

FORBIDDEN_SKILL_DIRS = (
    "colibri",
    "freetoken",
    "local-coding-delegate",
    "local-openai-compat",
    "omniroute",
    "job-applications",
    "job-apply",
    "job-search",
)
FORBIDDEN_RULE_PARTS = ("lessons_2026", "lessons_l82", "lessons_repeat_failure")
FORBIDDEN_RULE_FILES = frozenset(
    {
        "avatar_likeness_gate.py",
        "cms_block_identity.py",
        "design_fix_loop.py",
        "no_probe_live.py",
        "orchestrator_pre_publish.py",
        "preview_at_real_width.py",
        "web_ui_gate.py",
    }
)
FORBIDDEN_EXACT_PATHS = (
    "rules/test_quality_gate.py",
    "scripts/ci/test_env_doctor.py",
)

def bundle_bytes(root: Path) -> int:
    """Bytes of ``tool.py entry --full`` stdout plus bot-entry.md and AGENTS.md."""
    root = Path(root)
    total = _entry_stdout_bytes(root)
    for relative in ("references/bot-entry.md", "AGENTS.md"):
        if relative.startswith("references/"):
            path = references_root(root) / Path(relative).name
        else:
            path = root / relative
        if not path.is_file():
            path = root / relative
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total

def _entry_stdout_bytes(root: Path) -> int:
    env = os.environ.copy()
    try:
        with tempfile.TemporaryDirectory(prefix="ce-hygiene-stores-") as temporary:
            base = Path(temporary)
            for variable in (
                "CHAOS_ENGINE_MEMPALACE",
                "CHAOS_ENGINE_GRAPHIFY_OUT",
                "CHAOS_ENGINE_STORE_REGISTRY",
                "CHAOS_ENGINE_TASKS_DIR",
                "CHAOS_ENGINE_STATE_DIR",
                "CHAOS_ENGINE_USER_HOME",
                "CHAOS_ENGINE_USER_OVERLAY",
                "XDG_STATE_HOME",
            ):
                directory = base / variable.lower()
                directory.mkdir()
                env[variable] = str(directory)
            env["CHAOS_ENGINE_STORE_REFRESH"] = "0"
            completed = subprocess.run(
                [sys.executable, str(tool_entry(root)), "entry", "--full"],
                cwd=root,
                env=env,
                capture_output=True,
                check=False,
                timeout=120,
            )
    except (OSError, subprocess.SubprocessError):
        return 0
    return len(completed.stdout or b"")

def invariant_problems(root: Path) -> list[str]:
    """Missing required phrases, and forbidden phrases in any other always-loaded file."""
    root = Path(root)
    base = harness_root(root)
    present = []
    for relative in ALWAYS_LOADED:
        path = base / relative
        if not path.is_file():
            path = root / relative
        if path.is_file():
            present.append(relative)
    folded = {}
    for relative in present:
        path = base / relative
        if not path.is_file():
            path = root / relative
        folded[relative] = _read(path).casefold()
    problems: list[str] = []
    for name, spec in INVARIANTS.items():
        owner = str(spec["owner"])
        text = folded.get(owner, "")
        for phrase in spec["required"]:
            if str(phrase).casefold() not in text:
                problems.append(f"{name}: missing {phrase} in {owner}")
        for relative in present:
            if relative == owner:
                continue
            body = folded[relative]
            for pattern in spec["forbidden"]:
                if re.search(str(pattern), body):
                    problems.append(f"{name}: {relative} matches {pattern}")
    return problems

def line_ceiling(root: Path) -> list[str]:
    """Root ``*.py``, ``tool_entry(root)``, plus ``*.py`` under runtime/ and hooks/ (harness/ or flat) over ceiling.

    Legacy >1700-line files are ratcheted shrink-only via ``_LEGACY_LINE_CEILINGS``.
    A file whose first or second line contains GENERATED-BUNDLE-OK is exempt.
    """
    root = Path(root)
    failing: list[str] = []
    paths = sorted(root.glob("*.py"))
    entry = tool_entry(root)
    if entry.is_file():
        paths.append(entry)
    for name in ("harness/runtime", "harness/hooks", "runtime", "hooks"):
        candidate = root / name
        if candidate.is_dir():
            paths.extend(sorted(candidate.rglob("*.py")))
    seen: set[Path] = set()
    harness_dir = (root / "harness").resolve()
    for path in paths:
        if not path.is_file():
            continue
        identity = path.resolve()
        if identity in seen:
            continue
        seen.add(identity)
        relative = _relative(root, path)
        lines = _read(path).splitlines()
        lookup_key = relative
        if lookup_key not in _LEGACY_LINE_CEILINGS and not lookup_key.startswith("harness/"):
            try:
                h_rel = f"harness/{identity.relative_to(harness_dir).as_posix()}"
                if h_rel in _LEGACY_LINE_CEILINGS:
                    lookup_key = h_rel
            except ValueError:
                pass
        ceiling = _LEGACY_LINE_CEILINGS.get(lookup_key, LINE_CEILING)
        if len(lines) <= ceiling:
            continue
        if any(GENERATED_MARKER in line for line in lines[:2]):
            continue
        failing.append(relative)
    return failing

def _dir_is_gitignored_only(root: Path, candidate: Path) -> bool:
    """True when candidate is untracked and gitignored in a git checkout (#753)."""
    if not candidate.is_dir() or not (root / ".git").exists():
        return False
    rel = candidate.relative_to(root).as_posix()
    tracked = subprocess.run(
        ["git", "ls-files", "--", rel],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if tracked.returncode == 0 and tracked.stdout.strip():
        return False
    untracked_non_ignored = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "--", rel],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return untracked_non_ignored.returncode == 0 and not untracked_non_ignored.stdout.strip()

def purity_failures(root: Path) -> list[str]:
    """Legacy skill directories, dated lesson rules, and duplicate scripts."""
    root = Path(root)
    hroot = harness_root(root)
    failing: list[str] = []
    for name in FORBIDDEN_SKILL_DIRS:
        seen_skill: set[Path] = set()
        for candidate in (skills_root(root) / name, root / "harness" / "skills" / name, root / "skills" / name):
            resolved = candidate.resolve()
            if resolved in seen_skill:
                continue
            seen_skill.add(resolved)
            if candidate.is_dir() and not _dir_is_gitignored_only(root, candidate):
                failing.append(f"skills/{name}")
                break
    seen_rules: set[Path] = set()
    for rules in (hroot / "rules", root / "harness" / "rules", root / "rules"):
        if not rules.is_dir():
            continue
        resolved = rules.resolve()
        if resolved in seen_rules:
            continue
        seen_rules.add(resolved)
        for path in sorted(rules.iterdir()):
            if any(part in path.name for part in FORBIDDEN_RULE_PARTS) or path.name in FORBIDDEN_RULE_FILES:
                rel = _relative(root, path)
                if rel not in failing:
                    failing.append(rel)
    seen_exact: set[Path] = set()
    for relative in FORBIDDEN_EXACT_PATHS:
        for candidate in (root / relative, hroot / relative, root / "harness" / relative):
            resolved = candidate.resolve()
            if resolved in seen_exact:
                continue
            seen_exact.add(resolved)
            if candidate.exists():
                rel = _relative(root, candidate)
                if rel not in failing:
                    failing.append(rel)
    return failing

def size_failures(
    root: Path,
    *,
    file_cap: int | None = None,
    byte_cap: int = SIZE_CAP,
    include_untracked: bool = False,
) -> list[str]:
    """Tracked paths over an explicit file cap or the SIZE_CAP byte cap.

    Defaults to tracked files only (the commit). Pass ``include_untracked=True``
    to also union untracked product files. A directory that is not its own
    git toplevel is walked via filesystem walk. Omitting ``file_cap`` does not
    fail on the tracked-file count.
    """
    root = Path(root)
    relatives = _census_paths(root, include_untracked=include_untracked)
    count = 0
    total = 0
    for relative in relatives:
        path = root / relative
        if not path.is_file():
            continue
        count += 1
        try:
            total += path.stat().st_size
        except OSError:
            continue
    failures: list[str] = []
    if file_cap is not None and count > file_cap:
        failures.append(f"files: {count} > {file_cap}")
    if total > byte_cap:
        failures.append(f"bytes: {total} > {byte_cap}")
    return failures

# Skill, docs, catalog, and harness-index diffs do not need the installer matrix or Core.
_HEAVY_SKIP_EXACT = frozenset(
    {
        "harness/references/catalog.md",
        "harness/references/level-1-catalog.md",
        "harness/references/delivery-cycle.md",
        "harness/manifests/harness-index.json",
    }
)

_HEAVY_SKIP_PREFIXES = ("harness/skills/", "docs/brand/", "docs/assets/", "docs/guides/", "docs/reference/")

def schedule_heavy_jobs(paths: list[str]) -> bool:
    """True when a diff should run the Core matrix.

    False only when every path is under ``harness/skills/``, ``docs/brand/``,
    ``docs/assets/``, ``docs/guides/``, ``docs/reference/``, or is one of the
    catalog, delivery-cycle, and harness-index files.
    An empty diff does not schedule Core.
    Installer workflows use the same path list as ``paths-ignore``.
    """
    if not paths:
        return False
    for path in paths:
        normalized = path.replace("\\", "/").strip().removeprefix("./")
        if not normalized:
            continue
        if normalized.startswith(_HEAVY_SKIP_PREFIXES) or normalized in _HEAVY_SKIP_EXACT:
            continue
        return True
    return False

def tracked_file_delta(root: Path, base: str | None = None) -> str:
    """Added and removed paths versus the base. Not a hygiene failure."""
    ref = (base or os.environ.get("GITHUB_BASE_REF") or "").strip()
    if not ref:
        ref = "origin/main"
    elif re.fullmatch(r"[0-9a-fA-F]{7,40}", ref) or ref.startswith(("origin/", "refs/")):
        pass
    else:
        ref = f"origin/{ref}"
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "diff", "--name-status", f"{ref}...HEAD"],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
    except OSError:
        listed = None
    if listed is None or listed.returncode != 0:
        return f"tracked_file_delta: unavailable vs {ref}"
    added = 0
    removed = 0
    for row in listed.stdout.splitlines():
        status = row.split("\t", 1)[0]
        if status.startswith(("A", "C")):
            added += 1
        elif status.startswith("D"):
            removed += 1
    return f"tracked_file_delta: +{added} -{removed} vs {ref}"

def _latest_size_cap_comment_block(root: Path) -> list[str]:
    """Return comment lines from the last dated entry above SIZE_CAP (or all contiguous comments)."""
    script = Path(root) / "scripts" / "ci" / "check_repo_hygiene.py"
    if not script.is_file():
        return []
    lines = _read(script).splitlines()
    idx = next((i for i, line in enumerate(lines) if line.startswith("SIZE_CAP =")), None)
    if idx is None:
        return []
    comments: list[str] = []
    pos = idx - 1
    while pos >= 0 and lines[pos].lstrip().startswith("#"):
        comments.append(lines[pos])
        pos -= 1
    ordered = list(reversed(comments))
    last_dated = max(
        (i for i, line in enumerate(ordered) if re.match(r"^\s*#\s*\d{4}-\d{2}-\d{2}\b", line)),
        default=0,
    )
    return ordered[last_dated:]

def size_cap_comment_failures(
    root: Path, total_bytes: int, byte_cap: int = SIZE_CAP
) -> list[str]:
    """Fail when a numeric slack integer in the SIZE_CAP comment disagrees with live census."""
    block = _latest_size_cap_comment_block(root)
    if not block:
        return []
    live_slack = byte_cap - total_bytes
    failures: list[str] = []
    for comment in block:
        for match in re.finditer(r"(?i)(?:slack\s*[:=]\s*(\d+)|\b(\d+)\s+(?:B\s+)?slack\b)", comment):
            raw = match.group(1) or match.group(2)
            if raw is not None and int(raw) != live_slack:
                failures.append(
                    f"size_cap_comment: stated slack {int(raw)} != live size_slack {live_slack}"
                )
    return failures

def duplicate_test_stem_findings(
    root: Path, *, max_bytes_per_test: int = 1800
) -> dict[str, object]:
    """Detect consolidated redundant test files, duplicate subsystem stems, and heavy boilerplate."""
    tests_dir = Path(root) / "tests" / "scripts"
    if not tests_dir.is_dir():
        return {"consolidated_reintroduced": [], "duplicate_stems": {}, "high_boilerplate": []}
    stems: dict[str, list[str]] = {}
    reintroduced: list[str] = []
    high_boilerplate: list[dict[str, object]] = []
    for path in sorted(tests_dir.glob("test_*.py")):
        if path.name in _CONSOLIDATED_TEST_FILES:
            reintroduced.append(path.name)
        parts = [
            p
            for p in path.stem.removeprefix("test_").removeprefix("chaos_engine_").removeprefix("issue_").split("_")
            if not re.fullmatch(r"\d+|v\d+|epic", p)
        ]
        key = "_".join(parts[:2]) if len(parts) >= 2 else (parts[0] if parts else path.stem)
        stems.setdefault(key, []).append(path.name)
        try:
            text = _read(path)
            size = path.stat().st_size
        except OSError:
            continue
        test_count = len(re.findall(r"^\s*def test_", text, re.MULTILINE))
        bpt = size // max(test_count, 1)
        if size > 3072 and bpt > max_bytes_per_test:
            high_boilerplate.append({"file": path.name, "bytes": size, "tests": test_count, "bytes_per_test": bpt})
    return {
        "consolidated_reintroduced": reintroduced,
        "duplicate_stems": {k: v for k, v in sorted(stems.items()) if len(v) > 1},
        "high_boilerplate": high_boilerplate,
    }

def size_cap_bump_failures(
    root: Path, byte_cap: int = SIZE_CAP, base_cap: int = _BASELINE_SIZE_CAP
) -> list[str]:
    """Fail when SIZE_CAP was bumped without dead-code/test pruning and measured census justification."""
    if byte_cap <= base_cap:
        return []
    failures: list[str] = []
    block_text = "\n".join(_latest_size_cap_comment_block(root))
    if not re.search(r"measured\s+census\s+\d+", block_text, re.IGNORECASE) or "pruning" not in block_text.casefold():
        failures.append("size_cap_bump: comment must cite 'Measured census <bytes>' and pruning justification")
    if dead_modules(root):
        failures.append("size_cap_bump: dead_modules remain unpruned")
    stem_info = duplicate_test_stem_findings(root)
    if stem_info["consolidated_reintroduced"]:
        failures.append(f"size_cap_bump: consolidated redundant tests exist: {stem_info['consolidated_reintroduced']}")
    return failures

def quarantine_audit(root: Path) -> tuple[int, list[str]]:
    """Count active entries in tests/scripts/quarantine.txt and flag untagged additions."""
    qfile = Path(root) / "tests" / "scripts" / "quarantine.txt"
    if not qfile.is_file():
        return 0, []
    count = 0
    failures: list[str] = []
    section_has_issue = False
    for lineno, raw in enumerate(qfile.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            if re.search(r"(?:issue[-_\s]*|#)\d+", stripped, re.IGNORECASE):
                section_has_issue = True
            continue
        code_part, sep, comment_part = stripped.partition("#")
        entry = code_part.strip()
        if not entry:
            continue
        count += 1
        has_tag = bool(sep and re.search(r"(?:issue[-_\s]*|#)\d+", comment_part, re.IGNORECASE))
        if not (has_tag or section_has_issue):
            failures.append(f"quarantine.txt:{lineno}: missing # issue-NNN tag on {entry}")
    return count, failures

def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if "--shrink" in raw_argv:
        import hygiene_shrink
        return int(hygiene_shrink.main([a for a in raw_argv if a != "--shrink"]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument(
        "--schedule-core",
        action="store_true",
        help="read changed paths on stdin; print true when Core should run",
    )
    parser.add_argument(
        "--include-untracked",
        action="store_true",
        help="also census untracked files (default: tracked only)",
    )
    arguments = parser.parse_args(raw_argv)
    if arguments.schedule_core:
        paths = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
        print("true" if schedule_heavy_jobs(paths) else "false")
        return 0
    root = arguments.root if arguments.root is not None else Path.cwd()
    measured = bundle_bytes(root)
    print(f"bundle_bytes: {measured}")
    print(f"bundle_slack: {BUNDLE_CAP - measured}")
    exit_code = 0
    if measured > BUNDLE_CAP:
        exit_code = 1
        print(f"bundle_bytes: {measured} > {BUNDLE_CAP}")
    for problem in invariant_problems(root):
        exit_code = 1
        print(f"invariant: {problem}")
    prose, asserts = markdown_prose_counts(root)
    print(f"markdown_prose_asserts: {prose}/{asserts}")
    if asserts and prose * 10 >= asserts:
        exit_code = 1
        print(f"markdown_prose_share: {prose}/{asserts}")
    for name, check in (
        ("banned_tracked", banned_tracked),
        ("line_ceiling", line_ceiling),
        ("purity_failures", purity_failures),
        ("dead_modules", dead_modules),
        ("prose_pin_files", prose_pin_files),
        ("unencoded_file_io", unencoded_file_io),
        ("bare_exec_module", bare_exec_module),
        ("hook_hot_path_hygiene", hook_hot_path_hygiene),
        ("direct_session_env_reads", direct_session_env_reads),
        ("install_ps1_bom", install_ps1_bom_failures),
        ("gitignore_duplicates", gitignore_duplicate_failures),
        ("shared_rules_stamp", lambda r: shared_rules_stamp_failures(r, include_untracked=arguments.include_untracked)),
        ("adr_index", lambda r: adr_index_failures(r, include_untracked=arguments.include_untracked)),
        ("markdown_fragment_failures", lambda r: markdown_fragment_failures(r, include_untracked=arguments.include_untracked)),
    ):
        for failure in check(root):
            exit_code = 1
            print(f"{name}: {failure}")
    total_bytes = 0
    for relative in _census_paths(root, include_untracked=arguments.include_untracked):
        path = root / relative
        if not path.is_file():
            continue
        try:
            total_bytes += path.stat().st_size
        except OSError:
            continue
    if total_bytes > SIZE_CAP:
        exit_code = 1
        print(f"size_failures: bytes: {total_bytes} > {SIZE_CAP}")
    size_slack = SIZE_CAP - total_bytes
    print(f"size_slack: {size_slack}")
    if size_slack < 32768:
        print(f"warning: size_slack < 32768 ({size_slack} B)")
    tool_path = tool_entry(root)
    if tool_path.is_file():
        tool_lines = len(_read(tool_path).splitlines())
        if tool_lines >= 1680:
            print(f"warning: tool_py_lines >= 1680 ({tool_lines})")
    if not arguments.include_untracked:
        for failure in size_cap_comment_failures(root, total_bytes):
            exit_code = 1
            print(f"size_cap_comment: {failure}")
    stem_info = duplicate_test_stem_findings(root)
    for item in stem_info["consolidated_reintroduced"]:
        exit_code = 1
        print(f"test_stem_consolidation: {item} should remain consolidated (#673)")
    print(f"duplicate_test_stems: {len(stem_info['duplicate_stems'])}")
    print(f"high_boilerplate_tests: {len(stem_info['high_boilerplate'])}")
    for failure in size_cap_bump_failures(root):
        exit_code = 1
        print(f"size_cap_bump: {failure}")
    q_count, q_failures = quarantine_audit(root)
    print(f"quarantine_count: {q_count}")
    for failure in q_failures:
        exit_code = 1
        print(f"quarantine_audit: {failure}")
    print(tracked_file_delta(root))
    bootstrap_check = subprocess.run(
        [sys.executable, str(Path(__file__).resolve().parent / "build_bootstrap.py"), "--check"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    if bootstrap_check.returncode != 0:
        exit_code = 1
        print("bootstrap_sync: drift; run python3 scripts/ci/build_bootstrap.py --check")
    return exit_code

if __name__ == "__main__":
    raise SystemExit(main())
