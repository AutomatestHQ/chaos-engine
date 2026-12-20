"""Issue 435 hygiene checker fixtures.

Loads scripts/ci/check_repo_hygiene.py. Does not reimplement the checks.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import tool_entry  # noqa: E402
HYGIENE_PATH = ROOT / "scripts" / "ci" / "check_repo_hygiene.py"


def _load():
    spec = importlib.util.spec_from_file_location("issue_435_hygiene", HYGIENE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load check_repo_hygiene.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


hygiene = _load()


def test_dead_module_without_caller(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "orphan.py").write_text("VALUE = 1\n", encoding="utf-8")
    (runtime / "used.py").write_text("VALUE = 2\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("import used\n", encoding="utf-8")
    found = hygiene.dead_modules(tmp_path)
    assert "runtime/orphan.py" in found
    assert "runtime/used.py" not in found


def test_banned_pyc_in_gitless_tree(tmp_path: Path) -> None:
    (tmp_path / "widget.pyc").write_bytes(b"\x00")
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    found = hygiene.banned_tracked(tmp_path)
    assert "widget.pyc" in found
    assert "ok.py" not in found


def test_line_ceiling_reports_1501_and_skips_generated_marker(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "big.py").write_text("\n".join(["x"] * 1701) + "\n", encoding="utf-8")
    generated = ["# GENERATED-BUNDLE-OK"] + ["y"] * 1701
    (runtime / "generated.py").write_text("\n".join(generated) + "\n", encoding="utf-8")
    found = hygiene.line_ceiling(tmp_path)
    assert "runtime/big.py" in found
    assert "runtime/generated.py" not in found

    harness_dir = tmp_path / "harness"
    harness_dir.mkdir()
    (harness_dir / "tool.py").write_text("\n".join(["x"] * 1701) + "\n", encoding="utf-8")
    assert "harness/tool.py" in hygiene.line_ceiling(tmp_path)


def test_purity_reports_dated_lessons_rule(tmp_path: Path) -> None:
    rules = tmp_path / "rules"
    rules.mkdir()
    (rules / "lessons_2026_11_01.py").write_text("x = 1\n", encoding="utf-8")
    (rules / "keep.py").write_text("x = 1\n", encoding="utf-8")
    found = hygiene.purity_failures(tmp_path)
    assert "rules/lessons_2026_11_01.py" in found
    assert "rules/keep.py" not in found


def test_folded_purpose_joins_folded_scalar() -> None:
    assert hygiene.folded_purpose("description: >-\n  hello\n  world\n") == "hello world"
    body = "---\nname: sample\ndescription: >-\n  hello\n  world\nlicense: MIT\n---\n"
    assert hygiene.folded_purpose(body) == "hello world"


def test_prose_pin_flags_markdown_only_and_skips_harness(tmp_path: Path) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    sentence = "this sentence is long enough to count as prose"
    (tests / "test_pin.py").write_text("from pathlib import Path\n" "def test_words():\n" "    text = Path('readme.md').read_text(encoding='utf-8')\n" f"    assert {sentence!r} in text\n", encoding="utf-8", )
    (tests / "test_runs.py").write_text(
        "import subprocess\n"
        "from pathlib import Path\n"
        "def test_runs():\n"
        "    text = Path('readme.md').read_text(encoding='utf-8')\n"
        f"    assert {sentence!r} in text\n"
        "    subprocess.run(['true'])\n",
        encoding="utf-8",
    )
    found = hygiene.prose_pin_files(tmp_path)
    assert "tests/test_pin.py" in found
    assert "tests/test_runs.py" not in found


def test_tree_has_no_prose_pins_and_share_is_under_ten_percent() -> None:
    assert hygiene.prose_pin_files(ROOT) == []
    prose, total = hygiene.markdown_prose_counts(ROOT)
    assert total > 0
    assert prose * 10 < total


_NAMED_PROSE = (
    "test_chaos_engine_learn_contracts.py",
    "test_ce_entry_coverage.py",
    "test_chaos_engine_s3_self_improve.py",
    "test_learning_intake_422_424.py",
    "test_cross_os_and_client_neutrality.py",
    "test_wave2_delegation_and_intake.py",
    "test_spec_template_155.py",
    "test_chaos_engine_public_landing.py",
    "test_chaos_engine_learning_5790_5791.py",
    "test_chaos_engine_learning_5852.py",
    "test_delegation_rule_328.py",
    "test_epic_doc_acceptance_8032_8048.py",
    "test_delivery_close_keywords_160.py",
    "test_chaos_engine_learning_5767_5770.py",
    "test_chaos_engine_learning_5882_5883.py",
    "test_source_bundle_skips_install_trees.py",
    "test_chaos_engine_host_parity_matrix.py",
    "test_chaos_engine_ci_event_wake_6521.py",
    "test_attribution_418.py",
    "test_chaos_engine_learning_5795.py",
    "test_retro_round_1.py",
    "test_chaos_engine_learning_5787.py",
    "test_parallel_one_pr.py",
    "test_filing_gate_417.py",
    "test_chaos_engine_register_rule_7242.py",
    "test_chaos_engine_install_golden_path.py",
    "test_host_writer_always_approve.py",
)


def test_named_prose_files_are_absent_or_execute_harness() -> None:
    for name in _NAMED_PROSE:
        hits = list((ROOT / "tests").rglob(name))
        if not hits:
            continue
        text = hits[0].read_text(encoding="utf-8")
        assert hygiene.executes_harness(text), name


def test_size_failures_report_a_tiny_cap(tmp_path: Path) -> None:
    (tmp_path / "one.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "two.py").write_text("y = 2\n", encoding="utf-8")
    found = hygiene.size_failures(tmp_path, file_cap=1, byte_cap=4)
    assert any(item.startswith("files:") for item in found)
    assert any(item.startswith("bytes:") for item in found)


def test_size_failures_default_omits_untracked_includes_flag(tmp_path: Path) -> None:
    """One committed file plus one untracked extra.py.

    Default census omits extra.py; --include-untracked includes it.
    Ignored files stay out in both modes.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    (repo / "committed.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "extra.py").write_text("y = 2\n", encoding="utf-8")
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    subprocess.run(["git", "-C", str(repo), "init"], check=True, env=env, capture_output=True, )
    # Remove the corrupt index so git add works properly
    (repo / ".git" / "index").unlink(missing_ok=True)
    subprocess.run(["git", "-C", str(repo), "add", "committed.py"], check=True, env=env, capture_output=True, )
    # Create a .gitignore that ignores ignore_me.py
    (repo / ".gitignore").write_text("ignore_me.py\n", encoding="utf-8")
    (repo / "ignore_me.py").write_text("ignored = True\n", encoding="utf-8")

    # Default: only tracked files
    found_default = hygiene.size_failures(repo, file_cap=10, byte_cap=1024 * 1024)
    assert found_default == []
    census_default = hygiene._census_paths(repo)
    assert "committed.py" in census_default
    assert "extra.py" not in census_default
    assert "ignore_me.py" not in census_default

    # With include_untracked: untracked included, ignored still excluded
    found_untracked = hygiene.size_failures(repo, file_cap=10, byte_cap=1024 * 1024, include_untracked=True)
    assert found_untracked == []
    census_untracked = hygiene._census_paths(repo, include_untracked=True)
    assert "committed.py" in census_untracked
    assert "extra.py" in census_untracked
    assert "ignore_me.py" not in census_untracked


def test_one_added_file_passes_and_delta_is_not_a_failure(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    subprocess.run(["git", "-C", str(repo), "init"], check=True, env=env, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "delta@example.com"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Delta"], check=True, env=env)
    (repo / "a.py").write_text("a = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "a.py"], check=True, env=env, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "a"], check=True, env=env, capture_output=True, )
    base = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True, env=env, ).strip()
    (repo / "b.py").write_text("b = 2\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "b.py"], check=True, env=env, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "b"], check=True, env=env, capture_output=True, )
    assert hygiene.size_failures(repo) == []
    report = hygiene.tracked_file_delta(repo, base=base)
    assert report.startswith("tracked_file_delta:")
    assert "+1" in report
    assert "-0" in report
    skill_only = [
        "harness/skills/local-agency/SKILL.md",
        "harness/references/catalog.md",
        "harness/references/level-1-catalog.md",
        "harness/references/delivery-cycle.md",
        "harness/manifests/harness-index.json",
        "docs/guides/overview.md",
        "docs/reference/keywords.md",
    ]
    assert hygiene.schedule_heavy_jobs(skill_only) is False
    assert hygiene.schedule_heavy_jobs(skill_only + ["scripts/ci/check_repo_hygiene.py"]) is True
    assert "FILE_CAP" not in HYGIENE_PATH.read_text(encoding="utf-8")


def _valid_timeout(timeout: object) -> bool:
    return (isinstance(timeout, int) and not isinstance(timeout, bool) and timeout > 0) or (
        isinstance(timeout, str) and bool(re.fullmatch(r"\$\{\{\s*[^}]+\s*\}\}", timeout.strip()))
    )


def _valid_permissions(perms: object) -> bool:
    return isinstance(perms, dict) or perms in ("read-all", "write-all")


def _valid_skip(raw: object, expected_skip: set[str]) -> bool:
    return isinstance(raw, list) and len(raw) == len(expected_skip) and set(raw) == expected_skip


def test_skill_only_diff_skips_installer_and_keeps_offline_job() -> None:
    import yaml

    assert all(not _valid_timeout(bad) for bad in ("abc", "0", "-5", True, False, 0, -5))
    assert _valid_timeout(15) and _valid_timeout("${{ matrix.timeout }}")
    assert _valid_permissions({}) and _valid_permissions("read-all") and not _valid_permissions(123)
    expected_skip = hygiene._HEAVY_SKIP_EXACT | {p + "**" for p in hygiene._HEAVY_SKIP_PREFIXES}
    sample_skip = sorted(expected_skip)
    assert _valid_skip(sample_skip, expected_skip) and not _valid_skip(sample_skip + [sample_skip[0]], expected_skip)
    workflows = ROOT / ".github" / "workflows"
    for name in ("installer-contract.yml", "install-windows.yml"):
        doc = yaml.safe_load((workflows / name).read_text(encoding="utf-8"))
        triggers = doc.get(True) if True in doc else doc.get("on")
        assert isinstance(triggers, dict), name
        assert _valid_skip(triggers["pull_request"]["paths-ignore"], expected_skip), name
    for wf in sorted((*workflows.glob("*.yml"), *workflows.glob("*.yaml"))):
        doc = yaml.safe_load(wf.read_text(encoding="utf-8"))
        triggers = doc.get(True) if True in doc else doc.get("on")
        assert isinstance(triggers, dict), wf.name
        if wf.name == "installer-macos.yml":
            assert set(triggers) == {"workflow_dispatch"}
        jobs = doc.get("jobs") or {}
        assert jobs, wf.name
        top_perms = doc.get("permissions")
        for job_name, job in jobs.items():
            perms = job.get("permissions") if "permissions" in job else top_perms
            assert _valid_permissions(perms), f"{wf.name}:{job_name} invalid permissions"
            assert _valid_timeout(job.get("timeout-minutes")), f"{wf.name}:{job_name} invalid timeout-minutes"
    mac_text = (workflows / "installer-macos.yml").read_text(encoding="utf-8")
    assert "./.github/actions/setup-py" in mac_text
    assert "pip install" not in mac_text
    manifest = json.loads((ROOT / "evals" / "harness-suite" / "manifest.json").read_text(encoding="utf-8"))
    for task in manifest["tasks"]:
        mod_file = ROOT.joinpath(*task["module"].split(".")).with_suffix(".py")
        assert mod_file.is_file(), f"missing eval module {task['module']} -> {mod_file}"
    ci = (workflows / "ci.yml").read_text(encoding="utf-8")
    offline = ci.split("  harness-tests:", 1)[0]
    assert "name: Offline structure and syntax checks" in offline
    assert "paths-ignore:" not in offline
    assert "python3 scripts/ci/docs_drift.py --all" in offline
    assert "needs: offline-checks" in ci
    assert "needs.offline-checks.outputs.core == 'true'" in ci
    assert "run_test_shard.py" in ci


def test_tree_size_dead_modules_and_production_loader() -> None:
    assert hygiene.size_failures(ROOT) == []
    assert hygiene.dead_modules(ROOT) == []
    spec = importlib.util.spec_from_file_location("ce_tool_production", tool_entry(ROOT))
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load tool.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    loaded = module.load_production_runtime(ROOT)
    assert loaded == module.PRODUCTION_RUNTIME
    assert "conformance.py" in loaded
    assert "sdlc_flows.py" in loaded


def _clean_invariants(root: Path) -> None:
    (root / "identity.md").write_text("do not lie\nInvented Numbers\nevidence over inference\nnever weaken\n" "measure thrice\nBigger Picture\ntwo failed\n", encoding="utf-8", )
    skill = root / "skills" / "chaos-engine"
    skill.mkdir(parents=True, exist_ok=True)
    (skill / "SKILL.md").write_text("irreversible\ntool.py retrieve\n", encoding="utf-8")
    companions = root / "companions"
    companions.mkdir(exist_ok=True)
    (companions / "style-card.md").write_text("smallest correct change\nbot-to-bot\n", encoding="utf-8")
    (companions / "ethics-card.md").write_text("No unrun checks.\n", encoding="utf-8")
    refs = root / "references"
    refs.mkdir(exist_ok=True)
    (refs / "bot-entry.md").write_text("tool.py delete-check\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("3.14.0\n", encoding="utf-8")


def test_invariant_problems_reject_a_dropped_or_reworded_decision(tmp_path: Path) -> None:
    _clean_invariants(tmp_path)
    assert hygiene.invariant_problems(tmp_path) == []
    (tmp_path / "identity.md").write_text("do not lie\nevidence over inference\nnever weaken\n" "measure thrice\nbigger picture\ntwo failed\n", encoding="utf-8", )
    (tmp_path / "companions" / "ethics-card.md").write_text("No unrun checks.\n", encoding="utf-8")
    dropped = hygiene.invariant_problems(tmp_path)
    assert any("invented numbers" in item and "identity.md" in item for item in dropped)
    _clean_invariants(tmp_path)
    (tmp_path / "identity.md").write_text("do not lie\ninvented numbers\nevidence over inference\nnever weaken\n" "measure thrice\ntwo failed\n", encoding="utf-8", )
    (tmp_path / "skills" / "chaos-engine" / "SKILL.md").write_text("irreversible\ntool.py retrieve\nOne file and reversible: one line.\n", encoding="utf-8", )
    (tmp_path / "references" / "bot-entry.md").write_text("Name the goal before a patch ([card](bigger-picture-first.md)).\n", encoding="utf-8", )
    reworded = hygiene.invariant_problems(tmp_path)
    assert any("bigger picture" in item and "identity.md" in item for item in reworded)
    assert any("one file and reversible" in item and "SKILL.md" in item for item in reworded)
    assert any("bot-entry.md" in item and "bigger[- ]picture" in item for item in reworded)
    assert any("name the goal before a patch" in item for item in reworded)
    assert hygiene.invariant_problems(ROOT) == []


def test_installer_output_goldens_stay_within_cap() -> None:
    output = ROOT / "tests" / "scripts" / "golden" / "installer-output"
    frames = ROOT / "tests" / "scripts" / "golden" / "installer-frame"
    assert output.is_dir()
    assert len(list(output.iterdir())) <= 33
    if frames.is_dir():
        assert len([path for path in frames.iterdir() if path.is_file()]) <= 4


def test_issue_653_ci_hygiene_workflows_and_red_head_analyst_gate(tmp_path: Path) -> None:
    import time

    # Wave 1: tracked-only overlay_pre_push skips .opencode/node_modules (2000+ JSONs) & untracked entities.json
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}}
    subprocess.run(["git", "-C", str(repo), "init"], check=True, env=env, capture_output=True)
    (repo / "ok.json").write_text('{"ok": true}\n', encoding="utf-8")
    (repo / "README.md").write_text("[ok](ok.json)\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "ok.json", "README.md"], check=True, env=env, capture_output=True)
    nm = repo / ".opencode" / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    for i in range(2050):
        (nm / f"package_{i}.json").write_text("{broken", encoding="utf-8")
    (repo / "entities.json").write_text("{broken", encoding="utf-8")
    spec_pp = importlib.util.spec_from_file_location("ce_653_pp", ROOT / "scripts" / "ci" / "overlay_pre_push.py")
    pp = importlib.util.module_from_spec(spec_pp)
    spec_pp.loader.exec_module(pp)
    t0 = time.monotonic()
    assert pp._json_syntax_failures(repo) == []
    assert pp._markdown_link_failures(repo) == []
    assert (time.monotonic() - t0) < 1.0

    # Wave 2 & 4: _census_paths excludes __pycache__/*.pyc; size_cap_comment_failures; quarantine_audit
    nongit = tmp_path / "nongit"
    (nongit / "__pycache__").mkdir(parents=True)
    (nongit / "__pycache__" / "a.pyc").write_bytes(b"\x00")
    (nongit / "a.py").write_text("x = 1\n", encoding="utf-8")
    assert hygiene._census_paths(nongit) == ["a.py"]
    (nongit / "scripts" / "ci").mkdir(parents=True)
    (nongit / "scripts" / "ci" / "check_repo_hygiene.py").write_text("# 999 slack\nSIZE_CAP = 1000\n", encoding="utf-8")
    assert hygiene.size_cap_comment_failures(nongit, 100, byte_cap=1000)
    assert not hygiene.size_cap_comment_failures(nongit, 1, byte_cap=1000)
    (nongit / "scripts" / "ci" / "check_repo_hygiene.py").write_text(
        "# 2026-12-18: 999 slack\n# 2026-12-19: 900 slack\nSIZE_CAP = 1000\n", encoding="utf-8"
    )
    assert not hygiene.size_cap_comment_failures(nongit, 100, byte_cap=1000)
    (nongit / "scripts" / "ci" / "check_repo_hygiene.py").write_text(
        "# 2026-12-18: 900 slack\n# 2026-12-19: 999 slack\nSIZE_CAP = 1000\n", encoding="utf-8"
    )
    assert hygiene.size_cap_comment_failures(nongit, 100, byte_cap=1000)
    (nongit / "tests" / "scripts").mkdir(parents=True)
    (nongit / "tests" / "scripts" / "quarantine.txt").write_text("tests/scripts/test_a.py\n", encoding="utf-8")
    q_count, q_fail = hygiene.quarantine_audit(nongit)
    assert q_count == 1 and q_fail
    (nongit / "tests" / "scripts" / "quarantine.txt").write_text("tests/scripts/test_a.py  # issue-123\n", encoding="utf-8")
    q_count2, q_fail2 = hygiene.quarantine_audit(nongit)
    assert q_count2 == 1 and q_fail2 == []

    # Wave 3 / #708: Windows & macOS workflow deduplication and 6->2 macOS VM budget
    win_yml = (ROOT / ".github" / "workflows" / "install-windows.yml").read_text(encoding="utf-8")
    assert "ChaosEngine/installer-revamp" not in win_yml
    assert "./.github/actions/setup-py" in win_yml
    assert "-n 4 --dist worksteal" in win_yml
    assert "test_hook_parity.py" not in win_yml  # already covered in Core windows-latest
    mac_yml = (ROOT / ".github" / "workflows" / "installer-macos.yml").read_text(encoding="utf-8")
    assert "tests/installer/test_hook_parity.py" not in mac_yml
    assert "workflow_dispatch:" in mac_yml and "pull_request:" not in mac_yml
    ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "--verify-no-stranded-tests" in ci_yml
    assert "shard: [1, 2, 3, 4, 5, 6]" in ci_yml
    assert "macOS offline installer tests" in ci_yml

    # Wave 4: Red-head CI analyst mechanical edit gate (#665)
    sys.path.insert(0, str(ROOT / "harness"))
    from runtime import orchestrator_state, pr_watch  # noqa: E402
    assert pr_watch.classify_rollup({"state": "OPEN", "statusCheckRollup": [{"name": "ci", "state": "PENDING"}]}) == ("pending", [])
    assert pr_watch.classify_rollup({"state": "OPEN", "statusCheckRollup": [{"name": "req", "conclusion": "SUCCESS", "isRequired": True}, {"name": "opt", "state": "PENDING"}]}) == ("pending", [])
    assert pr_watch.classify_rollup({"state": "OPEN", "statusCheckRollup": [{"name": "ci", "conclusion": "FAILURE"}]}) == ("red", ["ci"])
    proj = tmp_path / "proj"
    proj.mkdir()
    orchestrator_state.record_head_ci_status(proj, sha="abc123456789", status="pending")
    assert pr_watch.red_head_edit_block(proj, tool_name="Edit", tool_input={"file_path": "harness/a.py"}) == ""
    info = orchestrator_state.record_head_ci_status(proj, sha="abc123456789", status="red", red_checks=["ci"])
    block = pr_watch.red_head_edit_block(proj, tool_name="Edit", tool_input={"file_path": "harness/a.py"})
    assert "red-head CI analyst gate" in block
    assert pr_watch.red_head_edit_block(proj, tool_name="Write", tool_input={"file_path": info["analyst_report"]}) == ""
    (proj / str(info["analyst_report"])).write_text("# RCA\n", encoding="utf-8")
    assert pr_watch.red_head_edit_block(proj, tool_name="Edit", tool_input={"file_path": "harness/a.py"}) == ""


def test_issue_673_efficiency_gates_duplicate_stems_and_size_cap_discipline(tmp_path: Path) -> None:
    stems = hygiene.duplicate_test_stem_findings(ROOT)
    assert stems["consolidated_reintroduced"] == []
    assert hygiene.size_cap_bump_failures(ROOT) == []

    # Reintroducing a consolidated test file or omitting pruning justification fails size_cap_bump_failures
    fake = tmp_path / "repo"
    (fake / "tests" / "scripts").mkdir(parents=True)
    (fake / "scripts" / "ci").mkdir(parents=True)
    (fake / "tests" / "scripts" / "test_delete_guard.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    (fake / "scripts" / "ci" / "check_repo_hygiene.py").write_text("# arbitrary bump\nSIZE_CAP = 99999999\n", encoding="utf-8")
    bad = hygiene.size_cap_bump_failures(fake, byte_cap=99999999, base_cap=100)
    assert any("Measured census" in f for f in bad)
    assert any("consolidated redundant tests" in f for f in bad)

    # Pre-done diff efficiency + sibling checklist on real root
    sys.path.insert(0, str(ROOT / "harness"))
    from runtime import pre_done_review  # noqa: E402

    eff = pre_done_review.diff_efficiency_summary(ROOT)
    assert isinstance(eff["net_tracked_bytes"], int)
    assert "add_delete_ratio" in eff and eff["bundle_cap"] == 9500
    assert len(pre_done_review.sibling_entrypoint_checklist(["harness/hooks/guard_parts/00.py"])) == 3
    assert pre_done_review.sibling_entrypoint_checklist(["README.md"]) == []
    lines, rc = pre_done_review.render_efficiency_summary(ROOT, run_shards=False)
    assert rc == 0 and any("diff-efficiency" in line for line in lines)
    lat = pre_done_review.hook_latency_summary(ROOT, samples=1, measure_fn=lambda _n: {"pre_read": {"p50": 42.1, "p95": 55.2}, "stop": {"p50": 120.4, "p95": 150.0}}, )
    assert lat == ["pre-done: hook-latency p50/p95: pre_read=42.1/55.2ms, stop=120.4/150.0ms"]
    assert pre_done_review.hook_latency_summary(Path("/nonexistent/root")) == []


def test_issue_705_bundle_bytes_invariant_to_task_checkpoints(tmp_path: Path, monkeypatch) -> None:
    """#705: active task checkpoints in ambient state dirs must not inflate bundle_bytes()."""
    baseline = hygiene.bundle_bytes(ROOT)
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    (tasks_dir / "active-demo.jsonl").write_text(json.dumps({"t": 1893456000.0, "step": "working", "workdir": str(ROOT), "next": "finish wave"}) + "\n", encoding="utf-8", )
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks_dir))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(tmp_path / "ce-state"))
    assert hygiene.bundle_bytes(ROOT) == baseline
    assert baseline <= 9500


def test_issue_709_credits_release_and_history_prune_contracts(tmp_path: Path) -> None:
    """#709: issue/commenter credits, conditional daily release, and non-destructive prune audit."""
    sys.path.insert(0, str(ROOT / "harness"))
    from runtime import credits, pre_done_review  # noqa: E402

    doc = credits.collect_issue_credits("ShaftHQ/chaos-engine", [697], root=ROOT, offline_only=True)
    trailers = credits.render_coauthor_trailers(doc)
    assert any("115443056+OmarElsheikh1@users.noreply.github.com" in t for t in trailers)
    assert credits.pre_done_credits_problems({"linked_issues": [697], "pr_body": "Closes #697", "commit_trailers": []}, root=ROOT, )
    assert any("credits:" in item for item in pre_done_review.mechanical_problems({"linked_issues": [697], "pr_body": "Closes #697", "commit_trailers": [], "project_root": str(ROOT)}))
    assert (credits.pre_done_credits_problems({"linked_issues": [697], "pr_body": "Closes #697\n- @OmarElsheikh1", "commit_trailers": trailers, }, root=ROOT, ) == [])
    rel_yml = (ROOT / ".github" / "workflows" / "release-daily.yml").read_text(encoding="utf-8")
    assert 'cron: "25 0 * * *"' in rel_yml
    assert 'derive_commit_version(Path("."), ref="HEAD")' in rel_yml
    assert "should_release" in rel_yml
    assert "CONTRIBUTORS.md" in (ROOT / "scripts" / "maint" / "sync_issue_contributors.py").read_text(encoding="utf-8")

    # Parent-repo prune tool defaults safely to dry-run and refuses dirty tree on --execute
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "maint" / "prune_parent_repo_history.py"), "--repo", str(ROOT), "--json"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=30, )
    assert proc.returncode == 0, proc.stderr
    audit = json.loads(proc.stdout)
    assert audit["totalCommits"] >= audit["retainedCommits"] >= 1
    assert isinstance(audit["legacyTags"], list)

    # #718 + #719 + #720: pre-#528 RETAIN_PATHS, -m flag, empty LAST_TAG guard, bulk credits & user daemon stop
    import inspect
    from unittest import mock as _mock
    import scripts.maint.prune_parent_repo_history as prune_mod
    for p528 in (".chaos-engine", "chaos-engine", "skills", "agent-plugins/chaos-engine"):
        assert p528 in prune_mod.RETAIN_PATHS
    assert '"-m"' in inspect.getsource(prune_mod._author_counts)
    assert '[ -n "$t" ] || t="$(git tag --sort=-v:refname | head -n 1 || true)"' in rel_yml
    calls = []
    def fake_gh(argv, **_kw):
        calls.append(argv)
        ep = argv[-1]
        if ep.startswith("repos/") and "issues?" in ep:
            return subprocess.CompletedProcess(argv, 0, json.dumps([
                {"number": 720, "user": {"login": "alice", "id": 101, "type": "User"}},
                {"number": 719, "pull_request": {}, "user": {"login": "prbot", "id": 999, "type": "User"}},
            ]), "")
        if ep.startswith("repos/") and "comments?" in ep:
            return subprocess.CompletedProcess(argv, 0, json.dumps([
                {"issue_url": "https://api.github.com/repos/x/y/issues/720", "user": {"login": "bob", "id": 202, "type": "User"}},
                {"issue_url": "https://api.github.com/repos/x/y/issues/719", "user": {"login": "ignored", "id": 303, "type": "User"}},
            ]), "")
        if ep.startswith("users/"):
            return subprocess.CompletedProcess(argv, 0, json.dumps({"id": 101 if "alice" in ep else 202, "name": ep.split("/")[-1].title()}), "")
        return subprocess.CompletedProcess(argv, 1, "", "err")
    bulk = credits.collect_issue_credits("ShaftHQ/chaos-engine", [720, 719, 9999], root=ROOT, runner=fake_gh)
    logins = {c["login"] for c in bulk["contributors"]}
    assert {"alice", "bob"} <= logins and "prbot" not in logins and "ignored" not in logins
    assert len([c for c in calls if "issues?" in c[-1] or "comments?" in c[-1]]) == 2
    from runtime import user_layer
    user_state = tmp_path / "user-state"
    user_state.mkdir()
    (user_state / "hook-daemon.json").write_text('{"pid": 424242}', encoding="utf-8")
    killed = []
    with _mock.patch("os.kill", side_effect=lambda pid, sig: killed.append((pid, sig))):
        user_layer._stop_user_hook_daemon(user_state)
    if os.name != "nt":
        assert killed and killed[0][0] == 424242


def test_issue_721_contributor_identity_merging_mailmap_and_dag_attribution(tmp_path: Path) -> None:
    """#721: accountMerges, .mailmap, bot exclusion, 4-tier DAG attribution, and non-ancestor coreCommit."""
    sys.path.insert(0, str(ROOT / "harness"))
    from runtime import credits  # noqa: E402
    import scripts.maint.prune_parent_repo_history as prune_mod  # noqa: E402

    aliases = credits.load_contributor_aliases(ROOT)
    assert credits.resolve_account_merge("OmarElsheikh-QA", aliases) == "OmarElsheikh1"
    assert ".mailmap" in prune_mod.RETAIN_PATHS
    assert (ROOT / ".mailmap").is_file()
    contributors_md = (ROOT / "CONTRIBUTORS.md").read_text(encoding="utf-8")
    assert "@OmarElsheikh1" in contributors_md and "@OmarElsheikh-QA" not in contributors_md
    for bot in ("cursoragent", "claude", "anthropic", "github-actions[bot]"):
        assert credits.is_bot_account(bot)
    suspects = credits.detect_duplicate_accounts([
        {"login": "JaneDoe", "name": "Jane Doe"},
        {"login": "janedoe-qa", "name": "Jane Doe"},
    ])
    assert suspects and suspects[0][2] == "handle-stem-match"

    merged_doc = credits.collect_issue_credits(
        "ShaftHQ/chaos-engine",
        [697],
        root=ROOT,
        runner=lambda argv, **_kw: subprocess.CompletedProcess(
            argv,
            0,
            json.dumps([{"number": 697, "user": {"login": "OmarElsheikh-QA", "id": 247170555, "type": "User"}}])
            if "issues?" in argv[-1]
            else "[]",
            "",
        ),
    )
    assert [c["login"] for c in merged_doc["contributors"]] == ["OmarElsheikh1"]
    assert merged_doc["contributors"][0]["id"] == 115443056

    # Synthetic git repo for 4-tier DAG attribution + non-ancestor rewrite verification
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Mohab Mohie"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "19201898+MohabMohie@users.noreply.github.com"], check=True)
    (repo / ".github").mkdir()
    (repo / ".github" / "contributor-aliases.json").write_text((ROOT / ".github" / "contributor-aliases.json").read_text(encoding="utf-8"), encoding="utf-8")
    (repo / "a.txt").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "chore: root commit"], check=True)
    (repo / "b.txt").write_text("fix\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run([
        "git", "-C", str(repo), "commit", "-q", "-m",
        "fix: handle edge case (#697)\n\nCo-authored-by: OmarElsheikh-QA <247170555+OmarElsheikh-QA@users.noreply.github.com>\nCo-authored-by: cursoragent <cursoragent@example.com>",
    ], check=True)
    old_head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    old_tree = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], text=True).strip()

    plan = prune_mod.plan_retroactive_attribution(
        repo,
        issues_data=[
            {"number": 697, "state": "closed", "state_reason": "completed", "closed_at": "2026-12-01T00:00:00Z", "user": {"login": "OmarElsheikh-QA", "id": 247170555, "type": "User"}},
            {"number": 999, "state": "closed", "state_reason": "completed", "closed_at": "2099-01-01T00:00:00Z", "user": {"login": "AfnanElnomrosy", "id": 11061082, "type": "User"}},
        ],
        comments_data=[],
    )
    assert plan["uncreditedClosedIssueContributors"] == []
    assert plan["tierHits"]["tier1"] >= 1 and plan["tierHits"]["tier4"] >= 1
    new_head = prune_mod.rewrite_attribution_dag(repo, plan, target_ref="refs/heads/main")
    assert new_head != old_head
    assert subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], text=True).strip() == old_tree
    log_body = subprocess.check_output(["git", "-C", str(repo), "log", "--format=%B"], text=True)
    assert "OmarElsheikh-QA" not in log_body and "cursoragent" not in log_body
    assert "115443056+OmarElsheikh1@users.noreply.github.com" in log_body
    assert "11061082+AfnanElnomrosy@users.noreply.github.com" in log_body

    # _stale_checkout_version_drift allows rewritten non-ancestor coreCommit when upgrading
    sys.path.insert(0, str(ROOT / "installer"))
    import importlib
    install_mod = importlib.import_module("install")
    overlay = repo / ".chaos-engine"
    overlay.mkdir()
    (overlay / "VERSION").write_text("1.20261209.9\n", encoding="utf-8")
    (overlay / "manifest.json").write_text(json.dumps({"source": {"commit": old_head}}), encoding="utf-8")
    (repo / "VERSION").write_text("1.20261209.8\n", encoding="utf-8")
    intended = repo / "VERSION"
    drift = install_mod._stale_checkout_version_drift(overlay, intended, "1.20261209.9", "1.20261209.8")
    assert isinstance(drift, dict) and drift.get("checkoutDrift") is True


def test_issue_1010_harness_hygiene_ratchet_and_allowlist(tmp_path: Path, monkeypatch, capsys) -> None:
    hr = tmp_path / "harness" / "runtime"
    hh = tmp_path / "harness" / "hooks"
    hru = tmp_path / "harness" / "rules"
    hr.mkdir(parents=True)
    hh.mkdir(parents=True)
    hru.mkdir(parents=True)

    # dead_modules scans harness/runtime and harness/rules even without identity.md
    (hr / "orphan_mod.py").write_text("VALUE = 1\n", encoding="utf-8")
    (hru / "orphan_rule.py").write_text("VALUE = 2\n", encoding="utf-8")
    (hr / "used_mod.py").write_text("VALUE = 3\n", encoding="utf-8")
    (tmp_path / "caller.py").write_text("import used_mod\n", encoding="utf-8")
    dead = hygiene.dead_modules(tmp_path)
    assert "harness/runtime/orphan_mod.py" in dead
    assert "harness/rules/orphan_rule.py" in dead
    assert "harness/runtime/used_mod.py" not in dead

    # line_ceiling flags new >1700-line file under runtime/hooks, skips GENERATED-BUNDLE-OK, ratchets legacy, dedupes symlink aliases
    (hr / "new_big.py").write_text("\n".join(["x"] * 1701) + "\n", encoding="utf-8")
    (hh / "big_hook.py").write_text("\n".join(["x"] * 1701) + "\n", encoding="utf-8")
    (hh / "gen_hook.py").write_text("\n".join(["# GENERATED-BUNDLE-OK"] + ["x"] * 1701) + "\n", encoding="utf-8")
    (hr / "plan_pane.py").write_text("\n".join(["x"] * 1749) + "\n", encoding="utf-8")
    lc = hygiene.line_ceiling(tmp_path)
    assert "harness/runtime/new_big.py" in lc and "harness/hooks/big_hook.py" in lc
    assert "harness/hooks/gen_hook.py" not in lc and "harness/runtime/plan_pane.py" not in lc
    (hr / "plan_pane.py").write_text("\n".join(["x"] * 1750) + "\n", encoding="utf-8")
    assert "harness/runtime/plan_pane.py" in hygiene.line_ceiling(tmp_path)
    flat_rt = tmp_path / "runtime"
    flat_rt.mkdir()
    symlinks_ok = True
    try:
        (flat_rt / "plan_pane.py").symlink_to(hr / "plan_pane.py")
        (tmp_path / "plan_pane.py").symlink_to(hr / "plan_pane.py")
    except OSError:
        symlinks_ok = False
    if symlinks_ok:
        (hr / "plan_pane.py").write_text("\n".join(["x"] * 1749) + "\n", encoding="utf-8")
        lc_sym = hygiene.line_ceiling(tmp_path)
        assert "plan_pane.py" not in lc_sym and "runtime/plan_pane.py" not in lc_sym and "harness/runtime/plan_pane.py" not in lc_sym
        (hr / "plan_pane.py").write_text("\n".join(["x"] * 1750) + "\n", encoding="utf-8")
        assert sum(p.endswith("plan_pane.py") for p in hygiene.line_ceiling(tmp_path)) == 1

    # purity_failures covers harness/rules (including FORBIDDEN_RULE_FILES/FORBIDDEN_EXACT_PATHS) and harness/skills without identity.md
    (hru / "lessons_2026_12_01.py").write_text("x = 1\n", encoding="utf-8")
    (hru / "test_quality_gate.py").write_text("x = 1\n", encoding="utf-8")
    (hru / "web_ui_gate.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "harness" / "skills" / "colibri").mkdir(parents=True)
    purity = hygiene.purity_failures(tmp_path)
    assert "harness/rules/lessons_2026_12_01.py" in purity
    assert "harness/rules/test_quality_gate.py" in purity
    assert "harness/rules/web_ui_gate.py" in purity
    assert "skills/colibri" in purity

    # direct_session_env_reads uses path-scoped exemptions and detects os.getenv
    (hh / "bad_hook.py").write_text('import os\nSID = os.environ.get("CHAOS_ENGINE_SESSION_ID", "")\n', encoding="utf-8")
    (hh / "user_paths.py").write_text('import os\nSID = os.getenv("CHAOS_ENGINE_SESSION_ID", "")\n', encoding="utf-8")
    (hr / "user_paths.py").write_text('import os\nSID = os.getenv("CHAOS_ENGINE_SESSION_ID", "")\n', encoding="utf-8")
    env_hits = hygiene.direct_session_env_reads(tmp_path)
    assert any(item.startswith("harness/hooks/bad_hook.py:2:") for item in env_hits)
    assert any(item.startswith("harness/hooks/user_paths.py:2:") for item in env_hits)
    assert not any(item.startswith("harness/runtime/user_paths.py:") for item in env_hits)

    # size_cap_bump_failures scopes regex check to latest dated entry block
    (tmp_path / "scripts" / "ci").mkdir(parents=True)
    (tmp_path / "scripts" / "ci" / "check_repo_hygiene.py").write_text(
        "# 2026-12-18 (old): Measured census 100 after pruning\n# 2026-12-19 (new): unreasoned bump\nSIZE_CAP = 999\n",
        encoding="utf-8",
    )
    assert any("Measured census" in f for f in hygiene.size_cap_bump_failures(tmp_path, byte_cap=999, base_cap=100))

    # check_repo_hygiene.main() prints non-fatal headroom warnings
    mini = tmp_path / "mini"
    mini.mkdir()
    _clean_invariants(mini)
    (mini / "harness").mkdir()
    (mini / "harness" / "tool.py").write_text("\n".join(["x = 1"] * 1680) + "\n", encoding="utf-8")
    mini_bytes = sum(p.stat().st_size for p in mini.rglob("*") if p.is_file())
    monkeypatch.setattr(hygiene, "SIZE_CAP", mini_bytes + 100)
    monkeypatch.setattr(hygiene, "size_cap_bump_failures", lambda _r: [])
    monkeypatch.setattr(hygiene.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, "", ""))
    assert hygiene.main(["--root", str(mini)]) == 0
    out = capsys.readouterr().out
    assert "warning: size_slack < 32768" in out and "warning: tool_py_lines >= 1680" in out

    # Standalone tool.py load without harness/ on sys.path and with a shadowing runtime package
    import types
    fake_runtime = types.ModuleType("runtime")
    orig_path = list(sys.path)
    orig_runtime = sys.modules.get("runtime")
    orig_brain = sys.modules.get("runtime.brain_cli")
    orig_layout = sys.modules.get("runtime.repo_layout")
    harness_str = str(ROOT / "harness")
    try:
        sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != Path(harness_str).resolve()]
        sys.modules["runtime"] = fake_runtime
        sys.modules.pop("runtime.brain_cli", None)
        sys.modules.pop("runtime.repo_layout", None)
        spec = importlib.util.spec_from_file_location("ce_tool_standalone_1010", ROOT / "harness" / "tool.py")
        standalone = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(standalone)
        rows = standalone.search_local_tools("chaos engine skill", limit=3, root=ROOT)
        assert isinstance(rows, list) and rows
        assert sys.modules["_ce_brain_cli_tool"].search_local_tools("mempalace", limit=3, root=ROOT)
        assert "_chaos_engine_tool_search" not in sys.modules
    finally:
        sys.path[:] = orig_path
        if orig_runtime is None:
            sys.modules.pop("runtime", None)
        else:
            sys.modules["runtime"] = orig_runtime
        if orig_brain is not None:
            sys.modules["runtime.brain_cli"] = orig_brain
        if orig_layout is not None:
            sys.modules["runtime.repo_layout"] = orig_layout

    # Live repo invariants: clean direct_session_env_reads, tool.py <= 1600, allowlist entries exist
    assert hygiene.direct_session_env_reads(ROOT) == []
    assert len((ROOT / "harness" / "tool.py").read_text(encoding="utf-8").splitlines()) <= 1600
    allow_lines = [
        line.strip()
        for line in (ROOT / ".secret-guard-allow").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert allow_lines
    missing = [entry for entry in allow_lines if not (ROOT / entry).exists()]
    assert missing == []


def test_bare_exec_module_scans_addons_and_installer_incl_bootstrap(tmp_path: Path) -> None:
    bare_src = (
        "import importlib.util\n"
        "def load(p):\n"
        "    spec = importlib.util.spec_from_file_location('m', p)\n"
        "    mod = importlib.util.module_from_spec(spec)\n"
        "    spec.loader.exec_module(mod)\n"
        "    return mod\n"
    )
    for rel in (
        "addons/sample/mod.py",
        "harness/runtime/ce_ui.py",
        "installer/install_parts/09.py",
        "installer/bootstrap.py",
        "installer/bootstrap_parts/00.py",
    ):
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(bare_src, encoding="utf-8")
    two_calls = (
        "import importlib.util, sys\n"
        "def load_two(p1, p2):\n"
        "    s1 = importlib.util.spec_from_file_location('m1', p1)\n"
        "    m1 = importlib.util.module_from_spec(s1)\n"
        "    sys.modules[s1.name] = m1\n"
        "    try:\n"
        "        s1.loader.exec_module(m1)\n"
        "    except BaseException:\n"
        "        sys.modules.pop(s1.name, None)\n"
        "        raise\n"
        "    s2 = importlib.util.spec_from_file_location('m2', p2)\n"
        "    m2 = importlib.util.module_from_spec(s2)\n"
        "    s2.loader.exec_module(m2)\n"
        "    return m1, m2\n"
    )
    two_path = tmp_path / "addons" / "sample" / "two.py"
    two_path.write_text(two_calls, encoding="utf-8")
    hits = hygiene.bare_exec_module(tmp_path)
    assert "addons/sample/mod.py:5:exec_module" in hits
    assert "addons/sample/two.py:13:exec_module" in hits
    assert "addons/sample/two.py:7:exec_module" not in hits
    assert "harness/runtime/ce_ui.py:5:exec_module" in hits
    assert "installer/install_parts/09.py:5:exec_module" in hits
    assert "installer/bootstrap.py:5:exec_module" in hits
    assert "installer/bootstrap_parts/00.py:5:exec_module" in hits
    assert hygiene.bare_exec_module(ROOT) == []


def test_bare_exec_module_flags_post_control_flow_bare_second_call(tmp_path: Path) -> None:
    cases = {
        "addons/sample/after_with.py": (
            "import importlib.util, sys\n"
            "def load(ctx, p1, p2):\n"
            "    with ctx:\n"
            "        s1 = importlib.util.spec_from_file_location('m1', p1)\n"
            "        m1 = importlib.util.module_from_spec(s1)\n"
            "        sys.modules[s1.name] = m1\n"
            "        try:\n"
            "            s1.loader.exec_module(m1)\n"
            "        except BaseException:\n"
            "            sys.modules.pop(s1.name, None)\n"
            "            raise\n"
            "    s2 = importlib.util.spec_from_file_location('m2', p2)\n"
            "    m2 = importlib.util.module_from_spec(s2)\n"
            "    s2.loader.exec_module(m2)\n",
            8,
            14,
        ),
        "addons/sample/after_for.py": (
            "import importlib.util, sys\n"
            "def load(items, p2):\n"
            "    for p1 in items:\n"
            "        s1 = importlib.util.spec_from_file_location('m1', p1)\n"
            "        m1 = importlib.util.module_from_spec(s1)\n"
            "        sys.modules[s1.name] = m1\n"
            "        try:\n"
            "            s1.loader.exec_module(m1)\n"
            "        except BaseException:\n"
            "            sys.modules.pop(s1.name, None)\n"
            "            raise\n"
            "    s2 = importlib.util.spec_from_file_location('m2', p2)\n"
            "    m2 = importlib.util.module_from_spec(s2)\n"
            "    s2.loader.exec_module(m2)\n",
            8,
            14,
        ),
        "addons/sample/after_try.py": (
            "import importlib.util, sys\n"
            "def load(p1, p2):\n"
            "    try:\n"
            "        s1 = importlib.util.spec_from_file_location('m1', p1)\n"
            "        m1 = importlib.util.module_from_spec(s1)\n"
            "        sys.modules[s1.name] = m1\n"
            "        s1.loader.exec_module(m1)\n"
            "    except BaseException:\n"
            "        sys.modules.pop(s1.name, None)\n"
            "        raise\n"
            "    s2 = importlib.util.spec_from_file_location('m2', p2)\n"
            "    m2 = importlib.util.module_from_spec(s2)\n"
            "    s2.loader.exec_module(m2)\n",
            7,
            13,
        ),
        "addons/sample/try_finally.py": (
            "import importlib.util, sys\n"
            "def load(p1, p2):\n"
            "    try:\n"
            "        s1 = importlib.util.spec_from_file_location('m1', p1)\n"
            "        m1 = importlib.util.module_from_spec(s1)\n"
            "        sys.modules[s1.name] = m1\n"
            "        s1.loader.exec_module(m1)\n"
            "    except BaseException:\n"
            "        sys.modules.pop(s1.name, None)\n"
            "        raise\n"
            "    finally:\n"
            "        s2 = importlib.util.spec_from_file_location('m2', p2)\n"
            "        m2 = importlib.util.module_from_spec(s2)\n"
            "        s2.loader.exec_module(m2)\n",
            7,
            14,
        ),
    }
    for rel, (src, _ok_line, _bad_line) in cases.items():
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(src, encoding="utf-8")
    hits = hygiene.bare_exec_module(tmp_path)
    for rel, (_src, ok_line, bad_line) in cases.items():
        assert f"{rel}:{bad_line}:exec_module" in hits, hits
        assert f"{rel}:{ok_line}:exec_module" not in hits, hits
    # #1024: registered exec_module without BaseException rollback must be flagged
    no_be = tmp_path / "harness" / "sample" / "no_be.py"
    no_be.parent.mkdir(parents=True, exist_ok=True)
    no_be.write_text(
        "import importlib.util, sys\n"
        "def load(p):\n"
        "    spec = importlib.util.spec_from_file_location('m', p)\n"
        "    mod = importlib.util.module_from_spec(spec)\n"
        "    sys.modules[spec.name] = mod\n"
        "    try:\n"
        "        spec.loader.exec_module(mod)\n"
        "    except Exception:\n"
        "        sys.modules.pop(spec.name, None)\n"
        "        raise\n"
        "    return mod\n",
        encoding="utf-8",
    )
    assert "harness/sample/no_be.py:7:exec_module" in hygiene.bare_exec_module(tmp_path)
    fake_rb = tmp_path / "harness" / "sample" / "fake_rb.py"
    fake_rb.write_text(
        "import importlib.util, sys\n"
        "def load(p):\n"
        "    spec = importlib.util.spec_from_file_location('m', p)\n"
        "    mod = importlib.util.module_from_spec(spec)\n"
        "    sys.modules[spec.name] = mod\n"
        "    try:\n"
        "        spec.loader.exec_module(mod)\n"
        "    except BaseException:\n"
        "        _ = sys.modules[spec.name]\n"
        "        if False:\n"
        "            raise\n"
        "    return mod\n",
        encoding="utf-8",
    )
    assert "harness/sample/fake_rb.py:7:exec_module" in hygiene.bare_exec_module(tmp_path)
    early_raise = tmp_path / "harness" / "sample" / "early_raise.py"
    early_raise.write_text(
        "import importlib.util, sys\n"
        "def load(p):\n"
        "    spec = importlib.util.spec_from_file_location('m', p)\n"
        "    mod = importlib.util.module_from_spec(spec)\n"
        "    sys.modules[spec.name] = mod\n"
        "    try:\n"
        "        spec.loader.exec_module(mod)\n"
        "    except BaseException:\n"
        "        raise\n"
        "        sys.modules.pop(spec.name, None)\n"
        "        raise\n"
        "    return mod\n",
        encoding="utf-8",
    )
    assert "harness/sample/early_raise.py:7:exec_module" in hygiene.bare_exec_module(tmp_path)
    assert hygiene.bare_exec_module(ROOT) == []
