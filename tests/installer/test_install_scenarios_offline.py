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
from _install_scenarios_support import OFFER, OFFER_LINE, _addons, _assert_host_skills, _assert_ran, _cli, _distribution, _doctor, _env, _isolate_home_env, _offer_module, _run, _seed_host_skills, _skill_project  # noqa: E402,F401


def test_offline_reports_package_install_and_the_offer(tmp_path, monkeypatch):
    """Windows winget argv is a list. Offline reports it and does not run it."""
    module = _offer_module()
    project, _addon = _skill_project(tmp_path, "offline")
    calls: list[object] = []

    def runner(argv, **_kwargs):
        calls.append(list(argv))
        return type("Done", (), {"returncode": 0})()

    def version_of(_exe):
        return ()

    monkeypatch.setenv("CHAOS_ENGINE_OFFLINE", "1")
    monkeypatch.setattr(module.shutil, "which", lambda *_args, **_kwargs: None)
    report = module.provision(
        project,
        env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=runner,
        windows=True,
        version_of=version_of,
    )
    assert calls == []
    winget = next(row for row in report["tools"] if row["tool"] == "winget")
    assert winget["action"] == "install"
    assert winget["status"] == "reported"
    assert "Add-AppxPackage" in str(winget["command"])
    hook = dict(OFFER)
    hook["upgrader"] = "https://example.invalid/upgrader.py"
    hook["latestReleaseRepository"] = "ShaftHQ/SHAFT_ENGINE"

    def refuse(*_args, **_kwargs):
        raise AssertionError("offline offer must not ask or fetch")

    steps = module.framework_steps(
        project,
        hook,
        install_ok=True,
        env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=runner,
        ask=refuse,
        latest_tag=refuse,
    )
    assert steps["agenticInstall"] == "reported"
    assert steps["upgrade"] == "latest-unknown"
    assert calls == []
    monkeypatch.delenv("CHAOS_ENGINE_OFFLINE")
    module.provision(
        project,
        env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=runner,
        windows=True,
        version_of=version_of,
    )
    assert calls
    assert calls[0][0] == "powershell"


def test_provision_names_the_tool_on_stderr(tmp_path, monkeypatch, capsys):
    """Tool names stay off stderr. The captured trace keeps the argv (#131)."""
    module = _offer_module()
    project, _addon = _skill_project(tmp_path, "stderr-tool")

    def which(exe, *_args, **_kwargs):
        # pom.xml marks mvn. Finding the exe with no version is a skip, not an install.
        return r"C:\maven\bin\mvn.cmd" if exe == "mvn" else None

    monkeypatch.setattr(module.shutil, "which", which)
    seen: list = []

    def runner(argv, **_kwargs):
        seen.append(argv)
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    report = module.provision(
        project,
        env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=runner,
        windows=True,
        version_of=lambda _exe: (),
    )
    captured = capsys.readouterr()
    bare = [line.strip() for line in captured.err.splitlines()]
    assert "winget" not in bare
    assert "mvn" not in bare
    assert "winget" not in captured.out
    assert "mvn" not in captured.out
    assert any(row["tool"] == "winget" for row in report["tools"])
    skipped = next(row for row in report["tools"] if row["tool"] == "mvn")
    assert skipped["action"] == "skip"
    assert seen
    assert any("winget" in str(part).lower() or "powershell" in str(part).lower() for argv in seen for part in argv)
    trace = getattr(report["tools"], "trace", None)
    assert trace
    assert any("powershell" in record["argv"] for record in trace)


def test_bootstrap_invokes_the_installed_offer(tmp_path):
    boot, *_rest = _modules()
    project = tmp_path / "wired"
    overlay = project / ".chaos-engine"
    overlay.mkdir(parents=True)
    (overlay / "prerequisites.py").write_text(
        "def run(project, *, install_ok):\n"
        "    from pathlib import Path\n"
        "    Path(project, 'offer-called').write_text('yes\\n', encoding='utf-8')\n"
        "    return {'mode': 'report'}\n",
        encoding="utf-8",
    )
    boot._run_framework_offers(project)
    assert (project / "offer-called").read_text(encoding="utf-8") == "yes\n"


def test_plain_project_stays_portable_without_shaft_addons(tmp_path):
    project = tmp_path / "plain"
    project.mkdir()
    (project / "package.json").write_text("{}\n", encoding="utf-8")
    agents, claude = _seed_host_skills(project)
    env = _env(tmp_path, "http://127.0.0.1:1")
    completed = _run(project, ["--hosts", "grok"], env)
    _assert_ran(completed)
    assert _distribution(project) == "portable"
    installed = _addons(project)["installed"]
    assert "shaft-engine-users" not in installed
    assert "shaft-core-developers" not in installed
    assert "design-skills" not in installed
    assert "grok" not in installed
    _assert_host_skills(agents, claude)
    assert not (project / "agentic-offer-ran").exists()
    assert not (project / "agentic-tools-ran").exists()
    _doctor(project)
    owned = project / ".chaos-engine" / "install.py"
    owned.write_text(owned.read_text(encoding="utf-8") + "\n# edited-by-test\n", encoding="utf-8")
    verified = _cli(project, "verify")
    assert verified.returncode == 1
    assert "install.py" in verified.stderr
    kept = _run(project, ["--keep-edits"], env)
    _assert_ran(kept, 3)
    assert "fix-next: review those files, then rerun without --keep-edits" in kept.stderr
    assert "# edited-by-test" in owned.read_text(encoding="utf-8")
    removed = _cli(project, "uninstall")
    assert removed.returncode == 0, removed.stderr[-2000:]
    assert not (project / ".chaos-engine").exists()
    saved = list((project / ".chaos-engine-state" / "kept-edits").rglob("install.py"))
    assert saved and "# edited-by-test" in saved[0].read_text(encoding="utf-8")


def test_maven_consumer_pins_project_tag_and_does_not_run_the_offer(tmp_path):
    boot, *_rest = _modules()
    server = _ShaftServer(boot, extra={"ce-addons/shaft-engine-users/post-install.json": json.dumps(OFFER).encode()})
    origin = server.start()
    project = tmp_path / "maven"
    project.mkdir()
    (project / "pom.xml").write_text(_pom(OLD), encoding="utf-8")
    agents, claude = _seed_host_skills(project)
    try:
        completed = _run(project, [], _env(tmp_path, origin))
        _assert_ran(completed)
        assert OFFER_LINE in completed.stderr
        assert not (project / "agentic-offer-ran").exists()
        assert _distribution(project) == "portable"
        installed = set(_addons(project)["installed"])
        assert "shaft-engine-users" in installed
        assert "shaft-core-developers" not in installed
        receipt = json.loads(
            (project / ".chaos-engine" / "addons" / "shaft-engine-users" / "receipt.json").read_text(encoding="utf-8")
        )
        assert receipt["tag"] == OLD
        offer = project / ".chaos-engine" / "addons" / "shaft-engine-users" / "post-install.json"
        assert json.loads(offer.read_text(encoding="utf-8"))["schemaVersion"] == 1
        skill = (project / ".chaos-engine" / "addons" / "shaft-engine-users" / "shaft-cli" / "SKILL.md").read_text(encoding="utf-8")
        assert OLD in skill
        _assert_host_skills(agents, claude)
        assert not any(hit.startswith(f"/repos/{REPO}/releases/latest") for hit in server.hits)
        _doctor(project)
        receipt["tag"] = NEW
        (project / ".chaos-engine" / "addons" / "shaft-engine-users" / "receipt.json").write_text(
            json.dumps(receipt) + "\n", encoding="utf-8"
        )
        warned = _cli(project, "doctor")
        assert warned.returncode == 0, warned.stdout[-2000:]
        text = warned.stdout + warned.stderr
        assert f"[warning] SHAFT project version {OLD} differs from installed skills {NEW}" in text
        assert f"fix-next: rerun the install one-liner or pass --shaft-skills-version {OLD}" in text
    finally:
        server.close()


def test_gradle_consumer_pins_the_coordinate_and_stays_portable(tmp_path):
    boot, *_rest = _modules()
    server = _ShaftServer(boot)
    origin = server.start()
    project = tmp_path / "gradle"
    project.mkdir()
    (project / "build.gradle.kts").write_text(
        f'dependencies {{ implementation("io.github.shafthq:shaft-engine:{OLD}") }}\n',
        encoding="utf-8",
    )
    agents, claude = _seed_host_skills(project)
    try:
        completed = _run(project, [], _env(tmp_path, origin))
        _assert_ran(completed)
        assert _distribution(project) == "portable"
        installed = set(_addons(project)["installed"])
        assert installed == {"shaft-engine-users"} or "shaft-engine-users" in installed and "shaft-core-developers" not in installed
        receipt = json.loads(
            (project / ".chaos-engine" / "addons" / "shaft-engine-users" / "receipt.json").read_text(encoding="utf-8")
        )
        assert receipt["tag"] == OLD
        assert not (project / ".chaos-engine" / "addons" / "shaft-core-developers").exists()
        _assert_host_skills(agents, claude)
        _doctor(project)
    finally:
        server.close()


def test_snapshot_uses_latest_once_then_reuses_that_tag(tmp_path):
    boot, *_rest = _modules()
    server = _ShaftServer(boot, extra={"ce-addons/shaft-engine-users/post-install.json": json.dumps(OFFER).encode()})
    origin = server.start()
    project = tmp_path / "snapshot"
    project.mkdir()
    (project / "pom.xml").write_text(_pom("10.4.20261112-SNAPSHOT"), encoding="utf-8")
    env = _env(tmp_path, origin)
    try:
        first = _run(project, [], env)
        _assert_ran(first)
        assert "not a release tag; using 10.4.20261112" in (first.stdout + first.stderr)
        receipt = json.loads(
            (project / ".chaos-engine" / "addons" / "shaft-engine-users" / "receipt.json").read_text(encoding="utf-8")
        )
        assert receipt["tag"] == NEW
        latest = sum(1 for hit in server.hits if hit.startswith(f"/repos/{REPO}/releases/latest"))
        assert latest >= 1
        second = _run(project, [], env)
        _assert_ran(second)
        again = sum(1 for hit in server.hits if hit.startswith(f"/repos/{REPO}/releases/latest"))
        assert again == latest
        receipt = json.loads(
            (project / ".chaos-engine" / "addons" / "shaft-engine-users" / "receipt.json").read_text(encoding="utf-8")
        )
        assert receipt["tag"] == NEW
        assert not (project / "agentic-offer-ran").exists()
    finally:
        server.close()


