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
 "harness/runtime/delete_guard_parts/00.py": 1620,
 "harness/runtime/delete_guard_parts/01.py": 1785,
 "harness/runtime/delete_guard_parts/02.py": 2938,
 "harness/runtime/delete_guard_parts/03.py": 1590,
 "harness/runtime/dependencies_parts/00.py": 1580,
 "harness/runtime/dependencies_parts/01.py": 1860,
 "harness/runtime/dependencies_parts/02.py": 1940,
 "harness/runtime/plan_pane.py": 1749,
 "harness/runtime/retrieve_parts/00.py": 1615,
 "harness/runtime/stores_parts/00.py": 1900,
 "harness/runtime/stores_parts/01.py": 2204,
 "harness/runtime/user_layer.py": 2054,
 "harness/runtime/worktree_overlay.py": 1595,
 "harness/hooks/guard_parts/00.py": 2505,
 "harness/hooks/guard_parts/01.py": 2853,
 "harness/hooks/guard_parts/02.py": 1995,
 "harness/hooks/guard_parts/03.py": 2195,
 "harness/hooks/kernel_parts/00.py": 1615,
 "harness/hooks/retrieve_justification_parts/00.py": 1755,
}
# Owner 2026-12-07. Measured bundle 8911. Cuts drop waste only.
BUNDLE_CAP = 9500
# Prior SIZE_CAP census notes remain in git history.
# 2026-12-26 (#1309,#1310,#1298): Measured census 21447711, 2017 B slack; pruning: test load_mod dedup.
# 2026-12-26 (#1321,#1312): Measured census 21464631, 457 B slack; pruning private sibling auto-discovery.
# 2026-12-26 (#1315,#1319,#1308): Measured census 21618628, 60 B slack; pruning: zero dead_modules, R2 class-close.
# 2026-12-26 (#1331,#1328): Measured census 21647141, 28891 B slack; pruning: moved receipt helpers to upgrade_manifest, user_layer.py -18 lines.
# 2026-12-26 (#1326-#1342): Measured census 22032634, 52998 B slack; pruning: +0 B L1 net-new opt-in packs.
# 2026-12-27 (headed session orchestration doc): Measured census 22037822, 47810 B slack; pruning: none, docs-only reference.
# 2026-12-27 (#1346,#1348): Measured census 22054083, 31549 B slack; pruning: split #1347 out, +0 B L1 delete_guard.
# 2026-12-27 (#1351,#1328): Measured census 22079824, 5808 B slack; pruning: drop Class col & reuse read_regular.
# 2026-12-27 (#1315,#1319): Measured census 22131304, 52632 B slack; pruning: zero dead_modules, +39.6KB Caliber Duo v1.0.0 fonts.
# 2026-12-27 (#1347): Measured census 22157815, 26121 B slack; pruning: zero dead_modules, fail-closed v2.
# 2026-12-27 (#1298,#1328,#1356,#1362): Measured census 22128198, 55738 B slack; pruning: tests/support dedup.
# 2026-12-27 (#1355,#1353,#1354): Measured census 22183168, 768 B slack; pruning: compact governors.
# 2026-12-27 (#1368,#1328,#7197): Measured census 22137135, 46801 B slack; pruning: tests/support _wt/_rt/_mk/_TD reuse.
# 2026-12-27 (#1366): Measured census 22165497, 18439 B slack; pruning: none (+0 B L1, Wave MSK skill curator).
# 2026-12-27 (#1356): Measured census 22170252, 13684 B slack; pruning: reused post-#1364 design-qc rules.
# 2026-12-27 (#1363,#1371,#1372,#1374): Measured census 22180064, 3872 B slack; pruning: tests/support dedup, +0 L1.
# 2026-12-27 (#1349,#1302,#1320,#1354,#1298): Measured census 22156726, 27210 B slack; pruning: test indent reclaim, +0 B L1.
# 2026-12-27 (#1373): Measured census 22181316, 2620 B slack; pruning: none (+0 B L1, Apple router).
# 2026-12-27 (#1376,#1378,#1377,#1380,#1382): Measured census 22168204, 15732 B slack; pruning: AST-identical test indent reclaim, +0 B L1.
# 2026-12-28 (#1388,#1389,#1390,#1392,#1393 + scrub): Measured census 22180171, 3765 B slack; pruning: AST-identical indent reclaim, +0 B L1.
# 2026-12-28 (#1394,#1387,#1399): Measured census 22169502, 14434 B slack; pruning: AST-identical indent reclaim, +0 B L1.
# 2026-12-28 (#1298,#1302,#1308): Measured census 22179307, 4629 B slack; pruning: none (+0 B L1).
# 2026-12-28 (#1395,#1405,#1406): Measured census 22088805, 45979 B slack; pruning: AST-identical tests/addons indent reclaim (-103706 B); ratchet 6304->6256 KiB (+0 B L1; next step: scripts/ dedup toward 5587 KiB).
# 2026-12-28 (#1402): Measured census 22098958, 35826 B slack; pruning: none (+0 B L1).
# 2026-12-28 (#1403): Measured census 22110014, 24770 B slack; pruning: none (+0 B L1).
# 2026-12-29 (#1404): Measured census 22121397, 13387 B slack; pruning: none (+0 B L1).
# 2026-12-29 (#1412): Measured census 22121751, 13033 B slack; pruning: none (+0 B L1).
# 2026-12-29 (#1413): Measured census 22044897, 57119 B slack; pruning: AST+bytecode-identical scripts/ indent reclaim (-77019 B); ratchet 6256->6224 KiB (+0 B L1).
# 2026-12-29 (#1414): Measured census 22061731, 40285 B slack; pruning: none (+0 B L1).
# 2026-12-29 (#1417): Measured census 22084884, 17132 B slack; pruning: 4->1 scripts/ indent (-21447 B), +0 B L1.
# 2026-12-29 (#1419): Measured census 22081326, 20690 B slack; pruning: indent-stack harness/ (-32887 B), +0 B L1.
# 2026-12-29 (#1422): Measured census 22083432, 18584 B slack; pruning: none (+0 B L1).
# 2026-12-29 (#1416): Measured census 22083891, 18125 B slack; pruning: indent-stack deps (-15211 B), +0 B L1.
# 2026-12-29 (#1400): Measured census 22084222, 17794 B slack; pruning: none (+219 B README launch video link).
# 2026-12-29 (#1426,#1427,#1428,#1429,#1430): Measured census 22101392, 624 B slack; pruning: 4->1 rules/ indent (-38757 B).
# 2026-12-29 (#1438,#1439,#1440,#1431,#1432): Measured census 22063780, 38236 B slack; pruning: 4->1 harness/ indent (-90211 B).
# 2026-12-29 (#1442,#1433,#1434,#1436,#1437): Measured census 22078067, 23949 B slack; pruning: 4->1 runtime/ indent (-46839 B), +0 B L1.
# 2026-12-30 (#1444,#1445,#1446,#1447,#1448): Measured census 22071338, 30678 B slack; pruning: 4->1 runtime/ indent (-91815 B), +0 B L1.
# 2026-12-30 (#1451): Measured census 22080194, 21822 B slack; pruning: 4->1 addons/ indent (-4960 B), +0 B L1.
# 2026-12-30 (#1453,#1450): Measured census 22095740, 6276 B slack; pruning: 4->1 explore/ indent (-10656 B), +0 B L1.
# 2026-12-30 (#1461): Measured census 22956994, 46142 B slack; pruning: zero dead_modules, +863 KB Caliber v2.1 dual-theme hero GIFs (+0 B L1).
# 2026-12-30 (#1455): Measured census 22963078, 40058 B slack; pruning: none (+0 B L1).
# 2026-12-30 (#1456): Measured census 23025866, 42806 B slack; pruning: zero dead_modules, +62.5 KB Caliber v2.1 QC & E2E (+0 B L1).
# 2026-12-31 (#1465): Measured census 22163844, 3708 B slack; pruning: moved hero GIFs to AutomatestHQ/.github, ratchet 7168->6288 KiB (+0 B L1).
# 2026-12-31 (#1464): Measured census 22160031, 7521 B slack; pruning: 4->1 runtime/ indent (-22731 B), +0 B L1.
# 2026-12-31 (#1457): Measured census 22167268, 284 B slack; pruning: 4->1 runtime/ indent (-7041 B), +0 B L1.
# 2026-12-31 (#1458,#1471,#1472): Measured census 22126257, 41295 B slack; pruning: 4->1 runtime/skills indent (-81847 B), +0 B L1.
# 2026-12-31 (#1459): Measured census 22153606, 13946 B slack; pruning: 4->1 runtime/ indent (-31302 B), +0 B L1.
# 2026-12-31 (#1468,#1476): Measured census 22159756, 7796 B slack; pruning: none (+0 B L1).
# 2026-12-31 (#1490,#1480,#1481): Measured census 22164480, 3072 B slack; pruning: 4->1 indent (-24384 B), +0 B L1.
# 2026-12-31 (#1462,#1477-1479,#1482-1484): Measured census 22166417, 1135 B slack; pruning: indent-stack (-35202 B), +0 B L1.
# 2026-12-31 (PDCA-2 RSI): Measured census 22119614, 47938 B slack; pruning: test support dedup + AST-identical indent (-46803 B), +0 B L1.
# 2026-12-31 (#1466 OUI-CE-E1): Measured census 22145899, 21653 B slack; pruning: none (+0 B L1).
# 2026-12-31 (macos-nightly): Measured census 22146515, 21037 B slack; pruning: none (+0 B L1).
# 2026-12-31 (#1488,#1489): Measured census 22165098, 2454 B slack; pruning: AST-identical indent (-63705 B), +0 B L1.
# 2026-12-31 (#1511): Measured census 22167853, 723 B slack; pruning: none (+0 B L1, ratchet 6288->6289 KiB).
# 2026-12-31 (#1510): Measured census 22167027, 1549 B slack; pruning: AST-identical indent/blank reclaim (-20355 B), +0 B L1.
# 2027-01-01 (#1519, D4-A, Governance-Approved: #1519): Measured census 22259266, 5003710 B slack; pruning: zero dead_modules, scoped caps (runtime/tests/addons/other), +0 B L1.
# 2027-01-01 (#1547,#1522,#1523,#1526,PDCA-1 RSI): Measured census 22335008, 4927968 B slack; pruning: none (+0 B L1).
# 2027-01-01 (#1541-#1546,#1552): Measured census 22443732, 4819244 B slack; pruning: none (+0 B L1).
# 2027-01-01 (#1562,#1563,#1564,#1565,D26-A): Measured census 22493476, 4769500 B slack; pruning: none (+0 B L1).
# 2027-01-01 (#1508,#1509,#1505,#1502): Measured census 22552492, 4710484 B slack; pruning: none (+0 B L1).
# 2027-01-01 (#1574): Measured census 22571139, 4691837 B slack; pruning: none (+0 B L1).
# 2027-01-01 (#1583,#1577,#1575): Measured census 22610652, 4652324 B slack; pruning: none (+0 B L1).
# 2027-01-02 (ce1-rsi): Measured census 22670629, 4592347 B slack; pruning: none (+0 B L1).
# 2027-01-02 (ce2-security-addons): Measured census 22799145, 4463831 B slack; pruning: none (+0 B L1).
# 2027-01-02 (ce3-hooks-addons): Measured census 22921392, 4341584 B slack; pruning: none (+0 B L1).
# 2027-01-02 (#1603): Measured census 22922015, 4340961 B slack; pruning: none (+0 B L1).
# 2027-01-02 (ce3c-1605): Measured census 22963443, 4299533 B slack; pruning: none (+0 B L1).
# 2027-01-02 (ce4-ui-addons): Measured census 23060516, 4202460 B slack; pruning: none (+0 B L1).
# 2027-01-02 (ce5-addons): Measured census 23239055, 4023921 B slack; pruning: none (+0 B L1).
# 2027-01-02 (ce6-final): Measured census 23338560, 3924416 B slack; pruning: none (+0 B L1).
# 2027-01-02 (ce7-vsr-hooks): Measured census 23377626, 3885350 B slack; pruning: none (+0 B L1).
SIZE_CAP = 13 * 1024 * 1024 + 8 * 1024 * 1024 + 3 * 1024 * 1024 + 2 * 1024 * 1024
_BASELINE_SIZE_CAP = 15 * 1024 * 1024 + 264 * 1024
SCOPED_SIZE_CAPS = {
 "runtime": 13 * 1024 * 1024,
 "tests": 8 * 1024 * 1024,
 "addons": 3 * 1024 * 1024,
 "other": 2 * 1024 * 1024,
}
_RUNTIME_SCOPE_PREFIXES = ("harness/", "installer/", "scripts/")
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

def size_scope_for_path(relative: str) -> str:
 """Classify a tracked relative path into a D4-A scoped size bucket (#1519)."""
 norm = relative.replace("\\", "/")
 while norm.startswith("./"):
  norm = norm[2:]
 norm = norm.lstrip("/")
 if norm.startswith(_RUNTIME_SCOPE_PREFIXES):
  return "runtime"
 if norm.startswith("tests/"):
  return "tests"
 if norm.startswith("addons/"):
  return "addons"
 return "other"

def scoped_size_counts(
 root: Path,
 *,
 include_untracked: bool = False,
) -> dict[str, int]:
 """Return tracked byte totals per D4-A scope bucket (#1519)."""
 root = Path(root)
 counts = {bucket: 0 for bucket in SCOPED_SIZE_CAPS}
 for relative in _census_paths(root, include_untracked=include_untracked):
  path = root / relative
  if not path.is_file():
   continue
  try:
   size = path.stat().st_size
  except OSError:
   continue
  bucket = size_scope_for_path(relative)
  counts[bucket] = counts.get(bucket, 0) + size
 return counts

def scoped_size_failures(
 root: Path,
 *,
 caps: dict[str, int] | None = None,
 include_untracked: bool = False,
) -> list[str]:
 """Fail when any D4-A scoped tree exceeds its dedicated byte cap (#1519)."""
 active_caps = SCOPED_SIZE_CAPS if caps is None else caps
 counts = scoped_size_counts(root, include_untracked=include_untracked)
 failures: list[str] = []
 for bucket, cap in active_caps.items():
  used = counts.get(bucket, 0)
  if used > cap:
   failures.append(f"scope[{bucket}]: {used} > {cap}")
 return failures

def size_failures(
 root: Path,
 *,
 file_cap: int | None = None,
 byte_cap: int = SIZE_CAP,
 include_untracked: bool = False,
 scoped_caps: dict[str, int] | None = None,
 check_scoped: bool | None = None,
) -> list[str]:
 """Tracked paths over an explicit file cap, SIZE_CAP, or D4-A scoped caps (#1519).

    Defaults to tracked files only (the commit). Pass ``include_untracked=True``
    to also union untracked product files. A directory that is not its own
    git toplevel is walked via filesystem walk. Omitting ``file_cap`` does not
    fail on the tracked-file count. Scoped caps are enforced whenever
    ``check_scoped=True``, ``scoped_caps`` is supplied, or ``byte_cap`` is
    left at the default ``SIZE_CAP`` (set ``check_scoped=False`` to opt out
    or ``check_scoped=True`` to enforce even with a custom total ``byte_cap``).
    """
 root = Path(root)
 relatives = _census_paths(root, include_untracked=include_untracked)
 count = 0
 total = 0
 scope_totals = {bucket: 0 for bucket in (SCOPED_SIZE_CAPS if scoped_caps is None else scoped_caps)}
 for relative in relatives:
  path = root / relative
  if not path.is_file():
   continue
  count += 1
  try:
   sz = path.stat().st_size
  except OSError:
   continue
  total += sz
  bucket = size_scope_for_path(relative)
  scope_totals[bucket] = scope_totals.get(bucket, 0) + sz
 failures: list[str] = []
 if file_cap is not None and count > file_cap:
  failures.append(f"files: {count} > {file_cap}")
 if total > byte_cap:
  failures.append(f"bytes: {total} > {byte_cap}")
 enforce_scoped = check_scoped if check_scoped is not None else (scoped_caps is not None or byte_cap == SIZE_CAP)
 if enforce_scoped:
  active_caps = SCOPED_SIZE_CAPS if scoped_caps is None else scoped_caps
  for bucket, cap in active_caps.items():
   used = scope_totals.get(bucket, 0)
   if used > cap:
    failures.append(f"scope[{bucket}]: {used} > {cap}")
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
 for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE"):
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

def unresolved_conflicts(root: Path) -> list[str]:
 """Return unique paths with unresolved Git index conflict stages (``git ls-files -u``)."""
 root = Path(root)
 if not (root / ".git").exists():
  return []
 env = os.environ.copy()
 for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE"):
  env.pop(key, None)
 try:
  proc = subprocess.run(
   ["git", "-C", str(root), "ls-files", "-u"],
   capture_output=True,
   text=True,
   check=False,
   env=env,
  )
 except OSError as exc:
  return [f"<git-ls-files-error:{exc}>"]
 if proc.returncode != 0:
  return [f"<git-ls-files-failed:{proc.returncode}>"]
 if not proc.stdout:
  return []
 paths: list[str] = []
 seen: set[str] = set()
 for line in proc.stdout.splitlines():
  _, sep, rel = line.partition("\t")
  if sep and rel and rel not in seen:
   seen.add(rel)
   paths.append(rel)
 return sorted(paths)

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
 conflicts = unresolved_conflicts(root)
 if conflicts:
  for rel in conflicts:
   print(f"unresolved_conflicts: {rel}")
  print("check_repo_hygiene: resolve merge conflicts before running census")
  return 1
 crush_hits = []
 crush_suffixes = {".py", ".go", ".json", ".yml", ".yaml", ".toml"}
 for path in root.rglob("*"):
  if path.suffix.lower() not in crush_suffixes:
   continue
  if "tests" in path.parts or ".git" in path.parts or path.name == "check_repo_hygiene.py":
   continue
  try:
   text = path.read_text(encoding="utf-8")
  except OSError:
   continue
  if "charmbracelet/crush" in text or "github.com/charmbracelet/crush" in text:
   crush_hits.append(str(path.relative_to(root)))
 measured = bundle_bytes(root)
 print(f"bundle_bytes: {measured}")
 print(f"bundle_slack: {BUNDLE_CAP - measured}")
 exit_code = 0
 if measured > BUNDLE_CAP:
  exit_code = 1
  print(f"bundle_bytes: {measured} > {BUNDLE_CAP}")
 for hit in crush_hits:
  exit_code = 1
  print(f"crush_vendor: {hit}")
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
  ("module_layers", lambda r: __import__("module_layers").layer_failures(r) if (r / "harness" / "identity.md").is_file() else []),
  ("elf_floor", lambda r: __import__("elf_floor").scan_tree(r)),
 ):
  for failure in check(root):
   exit_code = 1
   print(f"{name}: {failure}")
 total_bytes = 0
 scope_bytes = {bucket: 0 for bucket in SCOPED_SIZE_CAPS}
 for relative in _census_paths(root, include_untracked=arguments.include_untracked):
  path = root / relative
  if not path.is_file():
   continue
  try:
   sz = path.stat().st_size
  except OSError:
   continue
  total_bytes += sz
  bkt = size_scope_for_path(relative)
  scope_bytes[bkt] = scope_bytes.get(bkt, 0) + sz
 if total_bytes > SIZE_CAP:
  exit_code = 1
  print(f"size_failures: bytes: {total_bytes} > {SIZE_CAP}")
 for bkt, cap in SCOPED_SIZE_CAPS.items():
  used = scope_bytes.get(bkt, 0)
  print(f"scope_size[{bkt}]: {used}/{cap} (slack: {cap - used})")
  if used > cap:
   exit_code = 1
   print(f"size_failures: scope[{bkt}]: {used} > {cap}")
 size_slack = SIZE_CAP - total_bytes
 print(f"size_slack: {size_slack}")
 if size_slack < 32768:
  print(f"warning: size_slack < 32768 ({size_slack} B)")
 elif size_slack < 50000:
  print(f"warning: pre-commit byte-delta slack tight ({size_slack} B < 50000 B before SIZE_CAP={SIZE_CAP})")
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
