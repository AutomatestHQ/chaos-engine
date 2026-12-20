"""Installer scenarios split from test_install_scenarios.py (balanced CI shards)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime.repo_layout import runtime_root  # noqa: E402
from bash_path import posix_bash  # noqa: E402
from test_issue33_shaft import NEW, OLD, REPO, ROOT, _ShaftServer, _modules, _pom  # noqa: E402
from _install_scenarios_support import DROP_LINE, _addons, _assert_host_skills, _assert_ran, _core_tree, _distribution, _doctor, _env, _isolate_home_env, _run, _seed_host_skills  # noqa: E402,F401


def test_core_checkout_installs_both_addons_and_runs_local_post_install(tmp_path):
    project = tmp_path / "core"
    project.mkdir()
    _core_tree(project)
    agents, claude = _seed_host_skills(project)
    completed = _run(project, [], _env(tmp_path, "http://127.0.0.1:1"))
    _assert_ran(completed)
    assert _distribution(project) == "repository"
    installed = set(_addons(project)["installed"])
    assert {"shaft-engine-users", "shaft-core-developers"} <= installed
    assert not (project / ".chaos-engine" / "addons" / "shaft-engine-users" / "post-install.json").exists()
    marker = (project / "agentic-tools-ran").read_text(encoding="utf-8")
    assert marker.strip() == "--install-shaft-skills --install-shaft-cli"
    _assert_host_skills(agents, claude)
    _doctor(project)


def test_pack_post_install_failure_keeps_the_core(tmp_path):
    project = tmp_path / "core-fail"
    project.mkdir()
    _core_tree(project, exit_code=1)
    completed = _run(project, [], _env(tmp_path, "http://127.0.0.1:1"))
    assert completed.returncode != 0
    assert "pack postInstall failed" in completed.stderr
    assert "ChaosEngine itself is installed" in completed.stderr
    assert (project / ".chaos-engine" / "manifest.json").is_file()
    assert (project / "agentic-tools-ran").is_file()


def test_skip_pack_post_install_does_not_run_the_script(tmp_path):
    project = tmp_path / "core-skip"
    project.mkdir()
    _core_tree(project)
    completed = _run(project, ["--skip-pack-post-install"], _env(tmp_path, "http://127.0.0.1:1"))
    _assert_ran(completed)
    assert "Skipped shaft pack postInstall (--skip-pack-post-install)." in completed.stderr
    assert not (project / "agentic-tools-ran").exists()
    assert (project / ".chaos-engine" / "manifest.json").is_file()


def test_dry_run_prints_the_shaft_line_and_writes_nothing(tmp_path):
    boot, *_rest = _modules()
    server = _ShaftServer(boot)
    origin = server.start()
    project = tmp_path / "dry"
    project.mkdir()
    (project / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
    before = sorted(path.relative_to(project).as_posix() for path in project.rglob("*"))
    try:
        completed = _run(project, ["--dry-run"], _env(tmp_path, origin))
        _assert_ran(completed)
        text = completed.stdout + completed.stderr
        assert f"SHAFT {NEW} from pom.xml → shaft-engine-users @ {NEW}" in text
        after = sorted(path.relative_to(project).as_posix() for path in project.rglob("*"))
        assert after == before
    finally:
        server.close()


def test_unknown_addon_fails_closed_and_lists_names(tmp_path):
    project = tmp_path / "unknown"
    project.mkdir()
    (project / "package.json").write_text("{}\n", encoding="utf-8")
    completed = _run(project, ["--with-not-an-addon"], _env(tmp_path, "http://127.0.0.1:1"))
    assert completed.returncode != 0
    text = completed.stdout + completed.stderr
    assert "unknown ChaosEngine add-on: not-an-addon" in text
    assert "design-skills" in text
    assert not (project / ".chaos-engine").exists()


def test_removing_a_required_addon_is_refused(tmp_path):
    project = tmp_path / "refuse"
    project.mkdir()
    _core_tree(project)
    completed = _run(
        project,
        ["--without-shaft-engine-users", "--with-shaft-core-developers"],
        _env(tmp_path, "http://127.0.0.1:1"),
    )
    assert completed.returncode != 0
    text = completed.stdout + completed.stderr
    assert "cannot remove ChaosEngine add-on shaft-engine-users: required by shaft-core-developers" in text
    assert DROP_LINE not in text
    assert not (project / ".chaos-engine").exists()
    denial = project / ".chaos-engine-state" / "addon-denials.json"
    if denial.is_file():
        assert "shaft-engine-users" not in denial.read_text(encoding="utf-8")


def test_without_users_on_a_core_checkout_is_remembered(tmp_path):
    project = tmp_path / "optout"
    project.mkdir()
    (project / "pom.xml").write_text(
        "<project><artifactId>shaft-parent</artifactId></project>\n",
        encoding="utf-8",
    )
    (project / "shaft-skills" / "ce-pack").mkdir(parents=True)
    (project / "shaft-skills" / "ce-pack" / "profile.json").write_text(
        json.dumps({"repository": "ShaftHQ/SHAFT_ENGINE", "name": "shaft"}) + "\n",
        encoding="utf-8",
    )
    (project / "shaft-skills" / "ce-pack" / "entrypoint.md").write_text("entrypoint\n", encoding="utf-8")
    env = _env(tmp_path, "http://127.0.0.1:1")
    first = _run(project, ["--without-shaft-engine-users"], env)
    _assert_ran(first)
    assert DROP_LINE in (first.stdout + first.stderr)
    assert not (project / ".chaos-engine" / "addons" / "shaft-engine-users").exists()
    assert not (project / ".chaos-engine" / "addons" / "shaft-core-developers").exists()
    denial = json.loads((project / ".chaos-engine-state" / "addon-denials.json").read_text(encoding="utf-8"))
    assert denial["denied"] == ["shaft-engine-users"]
    second = _run(project, [], env)
    _assert_ran(second)
    assert not (project / ".chaos-engine" / "addons" / "shaft-engine-users").exists()
    assert not (project / ".chaos-engine" / "addons" / "shaft-core-developers").exists()


def test_no_auto_addons_does_not_detect_shaft(tmp_path):
    boot, *_rest = _modules()
    server = _ShaftServer(boot)
    origin = server.start()
    project = tmp_path / "manual"
    project.mkdir()
    (project / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
    try:
        completed = _run(project, ["--no-auto-addons"], _env(tmp_path, origin))
        _assert_ran(completed)
        assert "shaft-engine-users" not in set(_addons(project)["installed"])
        assert not any(f"/repos/{REPO}/" in hit for hit in server.hits)
    finally:
        server.close()


def test_design_skills_installs_only_when_asked(tmp_path):
    project = tmp_path / "design"
    project.mkdir()
    (project / "package.json").write_text("{}\n", encoding="utf-8")
    flagged = _run(project, ["--with-design-skills"], _env(tmp_path, "http://127.0.0.1:1"))
    _assert_ran(flagged)
    assert "design-skills" in set(_addons(project)["installed"])
    assert "shaft-engine-users" not in set(_addons(project)["installed"])
    env = _env(tmp_path, "http://127.0.0.1:1")
    env["CHAOS_ENGINE_ADDONS"] = "design-skills"
    other = tmp_path / "design-env"
    other.mkdir()
    (other / "package.json").write_text("{}\n", encoding="utf-8")
    selected = _run(other, [], env)
    _assert_ran(selected)
    assert "design-skills" in set(_addons(other)["installed"])
