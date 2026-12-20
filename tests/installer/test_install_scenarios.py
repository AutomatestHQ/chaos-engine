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
from _install_scenarios_support import OFFER, OFFER_LINE, _assert_ran, _env, _isolate_home_env, _load_installed_install, _offer_module, _path_without_agent_clis, _run, _runtime_provision_argv, _skill_project  # noqa: E402,F401


def test_skip_tools_doctor_json_does_not_launch_venv(tmp_path, monkeypatch, capsys):
    """doctor --json on a skip-tools install stays healthy and does not provision (#77)."""
    project = tmp_path / "plain"
    project.mkdir()
    (project / "package.json").write_text("{}\n", encoding="utf-8")
    completed = _run(project, ["--hosts", "grok"], _env(tmp_path, "http://127.0.0.1:1"))
    _assert_ran(completed)
    launched: list[list[str]] = []
    real_run = subprocess.run

    def run(argv, *args, **kwargs):
        parts = [str(part) for part in argv] if isinstance(argv, (list, tuple)) else [str(argv)]
        launched.append(parts)
        if _runtime_provision_argv(parts):
            return subprocess.CompletedProcess(argv, 1, "", "blocked-venv")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("PATH", _path_without_agent_clis())
    monkeypatch.setattr(
        sys,
        "argv",
        [str(project / ".chaos-engine" / "install.py"), "doctor", "--json", "--project", str(project)],
    )
    code = _load_installed_install(project).main()
    captured = capsys.readouterr()
    provisioned = [parts for parts in launched if _runtime_provision_argv(parts)]
    assert provisioned == [], provisioned
    assert code == 0, captured.out[-2500:] + captured.err[-2500:]
    document = json.loads(captured.out)
    assert document["status"] == "healthy"


def test_skip_tools_doctor_is_not_healthy_without_palace_sqlite(tmp_path, monkeypatch, capsys):
    """A palace directory without sqlite_exact.sqlite3 still fails doctor (L84)."""
    project = tmp_path / "plain"
    project.mkdir()
    (project / "package.json").write_text("{}\n", encoding="utf-8")
    completed = _run(project, ["--hosts", "grok"], _env(tmp_path, "http://127.0.0.1:1"))
    _assert_ran(completed)
    (project / ".chaos-engine-state" / "mempalace").mkdir(parents=True)
    launched: list[list[str]] = []
    real_run = subprocess.run

    def run(argv, *args, **kwargs):
        parts = [str(part) for part in argv] if isinstance(argv, (list, tuple)) else [str(argv)]
        launched.append(parts)
        if _runtime_provision_argv(parts):
            return subprocess.CompletedProcess(argv, 1, "", "blocked-venv")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("PATH", _path_without_agent_clis())
    monkeypatch.setattr(
        sys,
        "argv",
        [str(project / ".chaos-engine" / "install.py"), "doctor", "--json", "--project", str(project)],
    )
    install = _load_installed_install(project)
    code = install.main()
    captured = capsys.readouterr()
    provisioned = [parts for parts in launched if _runtime_provision_argv(parts)]
    assert provisioned == [], provisioned
    document = json.loads(captured.out)
    assert document["status"] != "healthy"
    assert code != 0
    mempalace = document["components"]["mempalace"]
    assert mempalace["status"] == "invalid"
    assert install._component_severity(mempalace) != "ok"
    assert install.component_fix_next("mempalace", mempalace)


def test_skip_tools_absent_stores_are_not_repair_warnings(tmp_path, monkeypatch, capsys):
    """Absent memory, mempalace, and graphify stay quiet after an intentional skip."""
    project = tmp_path / "plain"
    project.mkdir()
    (project / "package.json").write_text("{}\n", encoding="utf-8")
    completed = _run(project, ["--hosts", "grok"], _env(tmp_path, "http://127.0.0.1:1"))
    _assert_ran(completed)
    launched: list[list[str]] = []
    real_run = subprocess.run

    def run(argv, *args, **kwargs):
        parts = [str(part) for part in argv] if isinstance(argv, (list, tuple)) else [str(argv)]
        launched.append(parts)
        if _runtime_provision_argv(parts):
            return subprocess.CompletedProcess(argv, 1, "", "blocked-venv")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("PATH", _path_without_agent_clis())
    monkeypatch.setattr(
        sys,
        "argv",
        [str(project / ".chaos-engine" / "install.py"), "doctor", "--json", "--project", str(project)],
    )
    install = _load_installed_install(project)
    code = install.main()
    captured = capsys.readouterr()
    provisioned = [parts for parts in launched if _runtime_provision_argv(parts)]
    assert provisioned == [], provisioned
    assert code == 0, captured.out[-2500:] + captured.err[-2500:]
    document = json.loads(captured.out)
    expected = {
        "memory": "advisory",
        "mempalace": "advisory",
        "graphify": "required-when-indexed",
    }
    for name, impact in expected.items():
        item = document["components"][name]
        assert item["status"] == "absent", name
        assert item["taskImpact"] == impact, name
        assert item["intentionalSkip"] is True, name
        assert install._component_severity(item) == "ok", name
        assert install.component_fix_next(name, item) is None, name


def test_offer_restores_addon_bytes_and_ci_does_not_run(tmp_path):
    """The consumer offer defaults to No, and accepting it puts the add-on tree back."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_offer_prereq", runtime_root(ROOT) / "prerequisites.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    project = tmp_path / "offer"
    project.mkdir()
    addon = project / ".chaos-engine" / "addons" / "shaft-engine-users"
    addon.mkdir(parents=True)
    (addon / "SKILL.md").write_bytes(b"skill\n")
    (project / "pom.xml").write_text(_pom(OLD), encoding="utf-8")
    calls = []

    def runner(argv, **_kwargs):
        calls.append(argv)
        (addon / "SKILL.md").write_bytes(b"clobbered\n")
        (addon / "extra.txt").write_bytes(b"x\n")
        return type("Done", (), {"returncode": 0})()

    declined = module.framework_steps(
        project, OFFER, install_ok=False, env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=runner, ask=lambda *_args, **_kwargs: False,
    )
    assert declined["agenticInstall"] == "declined"
    assert calls == []
    accepted = module.framework_steps(
        project, OFFER, install_ok=False, env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=runner, ask=lambda *_args, **_kwargs: True,
    )
    assert accepted["agenticInstall"] == "installed"
    assert (addon / "SKILL.md").read_bytes() == b"skill\n"
    assert not (addon / "extra.txt").exists()
    calls.clear()
    reported = module.framework_steps(
        project, OFFER, install_ok=True, env={"CI": "1"}, runner=runner, ask=lambda *_a, **_k: True,
    )
    assert reported["agenticInstall"] == "reported"
    assert calls == []


def test_maven_property_version_offers_and_defaults_to_no(tmp_path, capsys):
    """HRSD pins shaft.version in properties and imports it from the BOM."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_offer_property", runtime_root(ROOT) / "prerequisites.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    project = tmp_path / "prop"
    project.mkdir()
    (project / "pom.xml").write_text(
        textwrap.dedent(
            """\
            <project>
              <properties><shaft.version>10.4.20261108</shaft.version></properties>
              <dependencyManagement>
                <dependencies>
                  <dependency>
                    <groupId>io.github.shafthq</groupId>
                    <artifactId>shaft-bom</artifactId>
                    <version>${shaft.version}</version>
                  </dependency>
                </dependencies>
              </dependencyManagement>
              <dependencies>
                <dependency>
                  <groupId>io.github.shafthq</groupId>
                  <artifactId>shaft-engine</artifactId>
                </dependency>
              </dependencies>
            </project>
            """
        ),
        encoding="utf-8",
    )
    assert module.framework_version(project, "io.github.shafthq", "pom.xml") == "10.4.20261108"
    calls: list[object] = []
    result = module.framework_steps(
        project,
        OFFER,
        install_ok=True,
        env={"CI": "1"},
        runner=lambda argv, **_kwargs: calls.append(argv),
        ask=lambda *_args, **_kwargs: True,
    )
    assert result["version"] == "10.4.20261108"
    assert result["agenticInstall"] == "reported"
    assert calls == []
    assert OFFER_LINE in capsys.readouterr().err


def test_commented_pom_property_does_not_win(tmp_path):
    """A commented shaft.version or dependency is not the version the offer uses."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_offer_comment", runtime_root(ROOT) / "prerequisites.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    project = tmp_path / "commented"
    project.mkdir()
    (project / "pom.xml").write_text(
        textwrap.dedent(
            """\
            <project>
              <!-- <properties><shaft.version>1.0.20260101</shaft.version></properties> -->
              <properties><shaft.version>10.4.20261108</shaft.version></properties>
              <!--
              <dependency>
                <groupId>io.github.shafthq</groupId>
                <artifactId>shaft-engine</artifactId>
                <version>9.0.20260101</version>
              </dependency>
              -->
              <dependencies>
                <dependency>
                  <groupId>io.github.shafthq</groupId>
                  <artifactId>shaft-bom</artifactId>
                  <version>${shaft.version}</version>
                </dependency>
              </dependencies>
            </project>
            """
        ),
        encoding="utf-8",
    )
    assert module.framework_version(project, "io.github.shafthq", "pom.xml") == "10.4.20261108"


def test_offer_restores_addons_when_the_installer_raises(tmp_path):
    """A timeout or a deleted add-on tree still comes back from the snapshot."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_offer_timeout", runtime_root(ROOT) / "prerequisites.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    project = tmp_path / "timeout"
    project.mkdir()
    addon = project / ".chaos-engine" / "addons" / "shaft-engine-users"
    addon.mkdir(parents=True)
    (addon / "SKILL.md").write_bytes(b"skill\n")
    (project / "pom.xml").write_text(_pom(OLD), encoding="utf-8")

    def runner(argv, **_kwargs):
        skill = addon / "SKILL.md"
        skill.unlink()
        skill.symlink_to("/tmp/not-the-skill")
        shutil.rmtree(project / ".chaos-engine" / "addons")
        raise subprocess.TimeoutExpired(argv, 1)

    with pytest.raises(subprocess.TimeoutExpired):
        module.framework_steps(
            project, OFFER, install_ok=True, env={"CHAOS_ENGINE_PREREQUISITES": "install"},
            runner=runner, ask=lambda *_args, **_kwargs: True,
        )
    assert (addon / "SKILL.md").read_bytes() == b"skill\n"
    assert not (addon / "SKILL.md").is_symlink()


def test_offer_restore_does_not_follow_a_replaced_addons_root(tmp_path):
    """Replacing the add-on root must not write or delete through that link."""
    module = _offer_module()
    project, addon = _skill_project(tmp_path, "symlink-root")
    outside = tmp_path / "outside-root"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_bytes(b"keep\n")

    def runner(argv, **_kwargs):
        root = project / ".chaos-engine" / "addons"
        shutil.rmtree(root)
        root.symlink_to(outside, target_is_directory=True)
        (outside / "planted.txt").write_bytes(b"planted\n")
        return type("Done", (), {"returncode": 0})()

    module.framework_steps(
        project, OFFER, install_ok=True, env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=runner, ask=lambda *_args, **_kwargs: True,
    )
    assert secret.read_bytes() == b"keep\n"
    assert (outside / "planted.txt").read_bytes() == b"planted\n"
    restored = project / ".chaos-engine" / "addons"
    assert not restored.is_symlink()
    assert (restored / "shaft-engine-users" / "SKILL.md").read_bytes() == b"skill\n"


def test_offer_restore_replaces_a_file_and_an_intermediate_link(tmp_path):
    """A file at the add-on root, or a linked parent, is replaced in the project."""
    module = _offer_module()
    project, addon = _skill_project(tmp_path, "file-root")
    outside = tmp_path / "outside-file"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_bytes(b"keep\n")

    def replace_with_file(argv, **_kwargs):
        root = project / ".chaos-engine" / "addons"
        shutil.rmtree(root)
        root.write_bytes(b"not-a-directory")
        return type("Done", (), {"returncode": 0})()

    module.framework_steps(
        project, OFFER, install_ok=True, env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=replace_with_file, ask=lambda *_args, **_kwargs: True,
    )
    assert (project / ".chaos-engine" / "addons" / "shaft-engine-users" / "SKILL.md").read_bytes() == b"skill\n"

    project, addon = _skill_project(tmp_path, "linked-parent")

    def replace_parent(argv, **_kwargs):
        shutil.rmtree(addon)
        addon.symlink_to(outside, target_is_directory=True)
        return type("Done", (), {"returncode": 0})()

    module.framework_steps(
        project, OFFER, install_ok=True, env={"CHAOS_ENGINE_PREREQUISITES": "install"},
        runner=replace_parent, ask=lambda *_args, **_kwargs: True,
    )
    assert secret.read_bytes() == b"keep\n"
    restored = project / ".chaos-engine" / "addons" / "shaft-engine-users" / "SKILL.md"
    assert restored.is_file()
    assert not restored.is_symlink()
    assert restored.read_bytes() == b"skill\n"
    assert not addon.is_symlink()


