"""Tip preflight map drift and repo-only command checks (Issue 341)."""
from __future__ import annotations

import sys

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import runtime_root, skills_root  # noqa: E402


def _load(path: Path, name: str):
    """Load a sibling script by path, never by import from another stream."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, path
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TIP = _load(skills_root(ROOT) / "local-agency/scripts/tip_preflight.py", "ce_tip_preflight_341", )


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def _make_repo(tmp_path: Path) -> Path:
    """Build a temp git checkout with an in-sync installed harness map."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")

    overlay = root / ".chaos-engine"
    (overlay / "runtime").mkdir(parents=True)
    (overlay / "references").mkdir(parents=True)
    script = overlay / "runtime/harness_map.py"
    script.write_text((runtime_root(ROOT) / "harness_map.py").read_text(encoding="utf-8"), encoding="utf-8")
    harness_map = _load(script, "ce_test_harness_map_341")
    map_file = overlay / "references/harness-map.md"
    map_file.write_text(harness_map.render(overlay), encoding="utf-8")

    (root / "README.md").write_text("# Test repo\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "initial")
    return root


def _commit_note(root: Path, text: str) -> None:
    (root / "notes.md").write_text(text, encoding="utf-8")
    _git(root, "add", "notes.md")
    _git(root, "commit", "-m", "notes baseline")


def _stage_note(root: Path, text: str) -> None:
    (root / "notes.md").write_text(text, encoding="utf-8")
    _git(root, "add", "notes.md")


def _is_map_failure(failure: str) -> bool:
    return "harness-map.md is stale" in failure and "python3 chaos-engine/runtime/harness_map.py --write" in failure


def _is_repo_only_failure(failure: str) -> bool:
    return "repo-only" in failure


class TestMapDrift:
    def test_stale_harness_map_fails_before_push(self, tmp_path):
        root = _make_repo(tmp_path)
        map_file = root / ".chaos-engine/references/harness-map.md"
        map_file.write_text(map_file.read_text(encoding="utf-8") + "\nunexpected line\n", encoding="utf-8")

        failures = TIP.preflight_failures(root, [".chaos-engine/references/harness-map.md"])

        assert any(_is_map_failure(f) for f in failures), failures

    def test_runtime_python_touch_checks_the_map(self, tmp_path):
        root = _make_repo(tmp_path)
        map_file = root / ".chaos-engine/references/harness-map.md"
        map_file.write_text(map_file.read_text(encoding="utf-8") + "\nunexpected line\n", encoding="utf-8")

        failures = TIP.preflight_failures(root, [".chaos-engine/runtime/harness_map.py"])

        assert any(_is_map_failure(f) for f in failures), failures

    def test_in_sync_map_does_not_fail(self, tmp_path):
        root = _make_repo(tmp_path)

        failures = TIP.preflight_failures(root, [".chaos-engine/references/harness-map.md"])

        assert not [f for f in failures if _is_map_failure(f)], failures

    def test_map_check_does_not_write_the_map(self, tmp_path):
        root = _make_repo(tmp_path)
        map_file = root / ".chaos-engine/references/harness-map.md"
        stale = map_file.read_text(encoding="utf-8") + "\nunexpected line\n"
        map_file.write_text(stale, encoding="utf-8")

        TIP.preflight_failures(root, [".chaos-engine/references/harness-map.md"])

        assert map_file.read_text(encoding="utf-8") == stale

    def test_unrelated_path_does_not_trigger_map_check(self, tmp_path):
        root = _make_repo(tmp_path)
        map_file = root / ".chaos-engine/references/harness-map.md"
        map_file.write_text(map_file.read_text(encoding="utf-8") + "\nunexpected line\n", encoding="utf-8")

        failures = TIP.preflight_failures(root, ["notes.txt"])

        assert not [f for f in failures if _is_map_failure(f)], failures

    @pytest.mark.parametrize(
        "relative", ["runtime/harness_map.py", "references/harness-map.md"]
    )
    def test_bare_map_paths_trigger_check(self, tmp_path, relative):
        root = _make_repo(tmp_path)
        map_file = root / ".chaos-engine/references/harness-map.md"
        map_file.write_text(map_file.read_text(encoding="utf-8") + "\nunexpected line\n", encoding="utf-8")

        failures = TIP.preflight_failures(root, [relative])

        assert any(_is_map_failure(f) for f in failures), failures


class TestPreservedChecks:
    def test_b607_still_reported(self, tmp_path):
        root = _make_repo(tmp_path)
        (root / "bare.py").write_text("import subprocess\nsubprocess.run(['echo', 'hello'])\n", encoding="utf-8")

        failures = TIP.preflight_failures(root, ["bare.py"])

        assert any("B607" in f for f in failures), failures


class TestRepoOnlyCommands:
    def test_added_uninstalled_command_fails(self, tmp_path):
        root = _make_repo(tmp_path)
        _commit_note(root, "# Notes\n")
        _stage_note(root, "# Notes\npython3 tools/uncached.py\n")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert any(_is_repo_only_failure(f) and "tools/uncached.py" in f for f in failures), failures

    def test_added_installed_command_passes(self, tmp_path):
        root = _make_repo(tmp_path)
        _commit_note(root, "# Notes\n")
        _stage_note(root, "# Notes\npython3 .chaos-engine/runtime/harness_map.py --check\n")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert not [f for f in failures if _is_repo_only_failure(f)], failures

    def test_repo_only_marker_passes(self, tmp_path):
        root = _make_repo(tmp_path)
        _commit_note(root, "# Notes\n")
        _stage_note(root, "# Notes\npython3 tools/uncached.py  # repo-only\n")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert not [f for f in failures if _is_repo_only_failure(f)], failures

    def test_existing_unmarked_command_does_not_fail(self, tmp_path):
        root = _make_repo(tmp_path)
        _commit_note(root, "# Notes\npython3 tools/legacy.py\n")
        _stage_note(root, "# Notes\npython3 tools/legacy.py\nA new sentence.\n")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert not [f for f in failures if _is_repo_only_failure(f)], failures

    def test_python_variants_are_checked(self, tmp_path):
        root = _make_repo(tmp_path)
        _commit_note(root, "# Notes\n")
        _stage_note(root, "# Notes\npy -3 tools/one.py\npython tools/two.py\n")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert any(_is_repo_only_failure(f) and "tools/one.py" in f for f in failures), failures
        assert any(_is_repo_only_failure(f) and "tools/two.py" in f for f in failures), failures

    def test_unlisted_overlay_path_is_not_installed(self, tmp_path):
        root = _make_repo(tmp_path)
        _commit_note(root, "# Notes\n")
        _stage_note(root, "# Notes\npython3 .chaos-engine/tools/missing.py\n")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert any(_is_repo_only_failure(f) and "tools/missing.py" in f for f in failures), failures


def _pin_origin_main(root: Path) -> None:
    _git(root, "branch", "-M", "main")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")


class TestCommittedTip:
    def test_committed_uninstalled_command_fails_on_a_clean_tree(self, tmp_path):
        root = _make_repo(tmp_path)
        _commit_note(root, "# Notes\n")
        _pin_origin_main(root)
        _commit_note(root, "# Notes\npython3 tools/uncached.py\n")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert any(_is_repo_only_failure(f) and "tools/uncached.py" in f for f in failures), failures

    def test_command_already_on_the_base_does_not_fail(self, tmp_path):
        root = _make_repo(tmp_path)
        _commit_note(root, "# Notes\npython3 tools/legacy.py\n")
        _pin_origin_main(root)
        _commit_note(root, "# Notes\npython3 tools/legacy.py\nA new sentence.\n")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert not [f for f in failures if _is_repo_only_failure(f)], failures


class TestGitDiffUnavailable:
    def test_missing_git_diff_fails_closed(self, tmp_path):
        root = tmp_path / "plain"
        root.mkdir()
        (root / "notes.md").write_text("python3 tools/uncached.py\n", encoding="utf-8")

        failures = TIP.preflight_failures(root, ["notes.md"])

        assert any("git diff unavailable" in f for f in failures), failures


def test_root_layout_inventory_and_skill_catalog_preflight(tmp_path):
    import json
    from runtime.repo_layout import execution_workflows_corpus

    readme = _load(ROOT / "scripts/ci/validate_chaos_engine_readme.py", "ce_readme_inventory_root")
    assert readme.PACKAGED_PYTHON_SKIP == TIP.PACKAGED_PYTHON_SKIP

    calls = []
    repo = tmp_path / "inv"
    repo.mkdir()
    (repo / "install.py").write_text("# harness\n", encoding="utf-8")
    (repo / "VERSION").write_text("0\n", encoding="utf-8")
    for p in ("official_self_heal.py", "skills/local-agency/scripts/tip_preflight.py"):
        calls.clear()
        fails = TIP.preflight_failures(repo, [p], inventory_validator=lambda r: calls.append(r) or ["source-derived inventory drift: python-libraries"])
        assert calls == [repo] and any("source-derived inventory drift: python-libraries" in item and "--write" in item for item in fails)
    calls.clear()
    TIP.preflight_failures(repo, ["README.md", "tests/test_x.py", "scripts/ci/x.py", ".github/workflows/x.py", "experiments/x.py"], inventory_validator=lambda r: calls.append(r) or [])
    assert calls == []
    prod = tmp_path / "prod"
    prod.mkdir()
    (prod / "install.py").write_text("# product only\n", encoding="utf-8")
    TIP.preflight_failures(prod, ["app.py"], inventory_validator=lambda r: calls.append(r) or [])
    assert calls == []
    ov = tmp_path / "ov"
    ov.mkdir()
    assert any("source-derived inventory drift: python-libraries" in i and "--write" in i for i in TIP.preflight_failures(ov, ["chaos-engine/new_module.py"], inventory_validator=lambda _r: ["source-derived inventory drift: python-libraries"]))
    tip_doc = execution_workflows_corpus(ROOT)
    coach = (skills_root(ROOT) / "local-agency/references/coach-loop.md").read_text(encoding="utf-8")
    for text in (tip_doc, coach):
        assert "install.py" in text and "VERSION" in text and "experiments/" in text

    for indexed, expect_fail in ((False, True), (True, False)):
        cat_repo = tmp_path / f"cat_{indexed}"
        (cat_repo / "references").mkdir(parents=True)
        (cat_repo / "references" / "level-1-catalog.md").write_text("# Dispositioned\n", encoding="utf-8")
        entries = [{"family": "core", "path": "skills/chaos-engine/SKILL.md"}]
        if indexed:
            entries.append({"family": "on-demand", "path": "skills/explore/SKILL.md"})
        (cat_repo / "harness-index.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
        if expect_fail:
            assert any("harness-index.json: skills/explore/SKILL.md" in i for i in TIP.preflight_failures(cat_repo, ["skills/explore/SKILL.md"]))
            assert TIP.skill_catalog_failures(cat_repo, ["skills/chaos-engine/SKILL.md"]) == []
        else:
            assert TIP.skill_catalog_failures(cat_repo, ["skills/explore/SKILL.md"]) == []
            assert TIP.census_failures(cat_repo, ["runtime/explore.py"]) == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
