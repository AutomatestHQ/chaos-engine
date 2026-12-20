"""Installer tests split from test_chaos_engine_installer.py (balanced CI shards)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest
import unittest.mock as mock
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # noqa: E402
from tests.scripts.test_chaos_engine_installer import (
    C1,
    C2,
    C3,
    ChaosEngineDependenciesRunner,
    ChaosEngineInstallerBase,
    INSTALLER,
    MODULE,
    SOURCE,
    TEST_COMMIT,
    _CE,
    _DEP_J,
    _HST_J,
    _MAN_J,
    _PAL,
    _RT_DIR,
    _SK,
    _TD,
    _TDP,
    _TmpConsumer,
    _acct_py_install,
    _changed_hosts_src,
    _consumer,
    _cross_rb_setup,
    _cs,
    _dep_provision,
    _dep_spec,
    _dwd,
    _harness_tree,
    _hosts,
    _inst,
    _iwd,
    _iwd_noop,
    _lic,
    _load_dep,
    _mk,
    _noop,
    _patch_hosts,
    _pm,
    _rb,
    _rj,
    _rt,
    _st,
    _st_c,
    _swd,
    _uwd,
    _vi,
    _wj,
    _wt,
    copy_source,
    create_chroma_state,
    evals_experiments_root,
    install_doc,
    legacy_dependency_controller_fixture,
    manifest_path,
    module_source,
    sha256,
    tree_digest,
)


class ChaosEngineInstallerMiddleTest(ChaosEngineInstallerBase):
    def test_doctor_uses_receipt_python_for_account_mcps_and_hooks(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            account_python = root / "account/bin/python3"
            _acct_py_install(project, account_python)

            hosts = _hosts(project)
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}) as retrieval_probe, mock.patch.object(
                hosts, "mcp_runtime_status", return_value={"status": "recovery-required", "detail": "mempalace-mcp-initialize", },
            ) as mcp_probe, mock.patch.object(hosts, "hook_runtime_healthy", return_value=True) as hook_probe, _patch_hosts(hosts):
                result = _dwd(project)

            self._eq("recovery-required", result["status"])
            self._eq("mempalace-mcp-initialize", result["components"]["mcps"]["detail"])
            self._eq(str(account_python.resolve()), str(mcp_probe.call_args.args[1]))
            self._eq(str(account_python.resolve()), str(hook_probe.call_args.args[1]))
            self._eq(str(account_python.resolve()), str(retrieval_probe.call_args.args[1]["python3"]))

    def test_doctor_names_missing_managed_python_on_hooks_and_mcps(self):
        """#5680 / #5667: never emit bare dual recovery-required without detail."""
        with _TmpConsumer() as project:
            _iwd_noop(project)
            hosts = _hosts(project)
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), _pm("resolve_managed_python", return_value=None), _pm("heal_managed_python", return_value=None), _patch_hosts(hosts):
                result = _dwd(project)

            self._eq("recovery-required", result["status"])
            for name in ("hooks", "mcps"):
                item = result["components"][name]
                self._eq("recovery-required", item["status"], name)
                self._eq("managed-python-missing", item.get("detail"), name)
                self._eq("CE_MANAGED_PYTHON_MISSING", item.get("code"), name)
                fix = item.get("fixNext") or MODULE.component_fix_next(name, item)
                self.assertIsInstance(fix, str, name)
                self._ok(fix.strip(), name)
                self._in("repair", fix.casefold())

    def test_resolve_managed_python_falls_back_to_account_when_scripts_missing(self):
        """Generation path alone must not skip account python when Scripts\\python.exe is gone."""
        with _TDP() as root:
            generation = root / "generation"
            (generation / "uv-tools/mempalace/Scripts").mkdir(parents=True)
            account_python = root / "account/python.exe"
            account_python.parent.mkdir(parents=True)
            _wt(account_python, "fixture")
            resolved = MODULE.resolve_managed_python(str(generation), {"python3": str(account_python)}, windows=True)
            self._eq(account_python.resolve(), resolved)

    def test_resolve_managed_python_prefers_existing_scripts_python_exe(self):
        with _TDP() as root:
            generation = root / "generation"
            scripts = generation / "uv-tools/mempalace/Scripts"
            scripts.mkdir(parents=True)
            interpreter = scripts / "python.exe"
            _wt(interpreter, "fixture")
            resolved = MODULE.resolve_managed_python(str(generation), {"python3": str(root / "other/python.exe")}, windows=True)
            self._eq(interpreter.resolve(), resolved)

    def test_doctor_uses_account_python_when_generation_interpreter_missing(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            account_python = root / "account/bin/python3"
            generation = root / "generation"
            (generation / "uv-tools/mempalace/bin").mkdir(parents=True)
            _acct_py_install(project, account_python)

            hosts = _hosts(project)
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), mock.patch.object(
                hosts, "mcp_runtime_status", return_value={"status": "healthy"},
            ) as mcp_probe, mock.patch.object(hosts, "hook_runtime_healthy", return_value=True) as hook_probe, _pm(
                "resolve_managed_python", wraps=MODULE.resolve_managed_python,
            ), _patch_hosts(hosts), _pm(
                "status_with_dependencies",
                return_value={
                    "status": "healthy",
                    "commit": TEST_COMMIT,
                    "distribution": "repository",
                    "policySha256": "a" * 64,
                    "kernel": {"status": "healthy"},
                    "hosts": {"status": "healthy"},
                    "dependencies": {"status": "healthy", "path": str(generation), },
                    "components": {"hooks": {"status": "healthy", "taskImpact": "required"}, "mcps": {"status": "healthy", "taskImpact": "required"}, "memory": {"status": "healthy", "taskImpact": "required"}, },
                },
            ):
                # Re-read account commands from receipt written during install.
                result = _dwd(project)

            self._ne("managed-python-missing", (result.get("components") or {}).get("hooks", {}).get("detail"))
            self._eq(str(account_python.resolve()), str(mcp_probe.call_args.args[1]))
            self._eq(str(account_python.resolve()), str(hook_probe.call_args.args[1]))

    def test_doctor_keeps_memory_origin_main_desync_as_compatible_legacy_mcps(self):
        """#5630 remains: Memory HEAD desync alone must not fail verify via mcps."""
        with _TD() as temporary:
            project = _consumer(temporary)
            account_python = Path(temporary) / "account/bin/python3"
            _acct_py_install(project, account_python)

            hosts = _hosts(project)
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), mock.patch.object(
                hosts,
                "mcp_runtime_status",
                return_value={"status": "compatible-legacy", "detail": "memory-origin-main-desync", "code": "CE_MEMORY_ORIGIN_MAIN_DESYNC", "fixNext": "git fetch origin main && git merge --ff-only origin/main", },
            ), mock.patch.object(hosts, "hook_runtime_healthy", return_value=True), _patch_hosts(hosts):
                result = _dwd(project)

            self._eq("compatible-legacy", result["components"]["mcps"]["status"])
            self._eq("CE_MEMORY_ORIGIN_MAIN_DESYNC", result["components"]["mcps"].get("code"))
            self._ne("recovery-required", result["components"]["mcps"]["status"])
            self._ne("recovery-required", result["components"]["hooks"].get("status"))

    def test_doctor_heal_restores_managed_python_before_naming_failure(self):
        """Prefer one deterministic heal when the interpreter is missing (#5680)."""
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            healed = Path(temporary) / "healed/python"
            healed.parent.mkdir(parents=True)
            _wt(healed, "fixture")
            hosts = _hosts(project)
            resolve_calls = {"n": 0}

            def resolve_side_effect(*_args, **_kwargs):
                resolve_calls["n"] += 1
                return None if resolve_calls["n"] == 1 else healed.resolve()

            # #6197: doctor's official self-heal otherwise runs a live
            # `uv tool install` through repair_component; this test is about
            # the managed-Python heal only.
            with _pm("repair_component", return_value={"status": "repaired"}), mock.patch.object(
                hosts, "retrieval_runtime_status", return_value={"status": "healthy"}
            ), mock.patch.object(hosts, "mcp_runtime_status", return_value={"status": "healthy"}) as mcp_probe, mock.patch.object(
                hosts, "hook_runtime_healthy", return_value=True
            ) as hook_probe, _pm("resolve_managed_python", side_effect=resolve_side_effect), _pm("heal_managed_python", return_value=healed.resolve()) as heal, _patch_hosts(hosts):
                result = _dwd(project)

            heal.assert_called_once()
            self._ne("managed-python-missing", result["components"]["hooks"].get("detail"))
            self._eq(str(healed.resolve()), str(mcp_probe.call_args.args[1]))
            self._eq(str(healed.resolve()), str(hook_probe.call_args.args[1]))

    def test_status_maps_legacy_mempalace_classifier_without_launching(self):
        with _TD() as temporary:
            project = Path(temporary).resolve() / "consumer"
            project.mkdir()
            original_load = _lic()
            controllers = []

            def load_with_initializer(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock()
                    controllers.append(controller)
                return controller

            with _pm("load_installed_controller", side_effect=load_with_initializer):
                _iwd_noop(project)
            palace = project / _PAL
            _mk(palace)
            create_chroma_state(palace / "chroma.sqlite3")
            (palace / "00000000-0000-0000-0000-000000000001").mkdir()
            controller = controllers[-1]
            controller.mempalace_runtime_status = mock.Mock(return_value={"status": "migration-required", "detail": "Legacy Chroma state requires migration", })
            with _patch_hosts(controller):
                passive = _swd(project)

            self._eq("recovery-required", passive["status"])
            self._eq("migration-required", passive["components"]["mempalace"]["status"])
            controller.mempalace_runtime_status.assert_called_once_with(project)

    def test_detect_distribution_stays_portable_without_matching_pom(self):
        with _TmpConsumer() as project:
            self._eq("portable", MODULE.detect_distribution(project, SOURCE))
            _wt(
                project / "pom.xml",
                """<project>
                  <modelVersion>4.0.0</modelVersion>
                  <groupId>example</groupId>
                  <artifactId>demo</artifactId>
                  <version>1.0.0</version>
                  <dependencies>
                    <dependency>
                      <groupId>org.junit.jupiter</groupId>
                      <artifactId>junit-jupiter</artifactId>
                      <version>5.11.0</version>
                    </dependency>
                  </dependencies>
                </project>
                """,
            )
            self._eq("portable", MODULE.detect_distribution(project, SOURCE))

    def test_portable_installer_avoids_flagged_host_and_xml_parsers(self):
        installer = module_source(INSTALLER)
        self._ni("xml.etree", installer)
        self._ni("ElementTree", installer)
        self._ni("Write-Host", _rt(SOURCE / "install.ps1"))

    def test_one_liner_keeps_uv_managed_python_after_bootstrap_exits(self):
        # Wrappers exec the interpreter that installed them, so it must outlive the temp work dir.
        shell = _rt(SOURCE / "install.sh")
        powershell = _rt(SOURCE / "install.ps1")
        self._ni('UV_PYTHON_INSTALL_DIR="$work', shell)
        self._in('UV_PYTHON_INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/chaos-engine/python"', shell)
        self._ni('UV_PYTHON_INSTALL_DIR = Join-Path $work', powershell)
        self._in('Join-Path $env:LOCALAPPDATA "chaos-engine\\python"', powershell)

    def test_portable_installer_source_does_not_name_the_repository_profile(self):
        self._ni("shaft", module_source(INSTALLER).casefold())

    def test_distributionless_legacy_manifest_upgrades_in_place(self):
        with _TmpConsumer() as project:
            _inst(project)
            manifest_file = project / _MAN_J
            manifest = _rj(manifest_file)
            manifest.pop("distribution")
            _wj(manifest_file, manifest)

            self._eq("legacy", _st(project)["distribution"])
            _inst(project, C2)
            upgraded = _st(project)
            self._eq("portable", upgraded["distribution"])
            self._eq(C2, upgraded["commit"])

    def test_repository_distribution_migrates_to_portable_7564(self):
        """#7564 riskiest assumption: retired repository rematerializes as portable.

        Red on main (distribution differs). Preserves hostToken; second run is idempotent.
        """
        with _TmpConsumer() as project:
            _inst(project)
            manifest_file = project / _MAN_J
            manifest = _rj(manifest_file)
            host_token = manifest["hostToken"]
            manifest["distribution"] = {"id": "repository", "policySha256": "0" * 64}
            _wt(manifest_file, json.dumps(manifest, indent=2, sort_keys=True) + "\n")

            self._ok(MODULE.migrates_to_default_distribution("repository", MODULE.DEFAULT_DISTRIBUTION, SOURCE))
            MODULE.install(project, SOURCE, C2, distribution=MODULE.DEFAULT_DISTRIBUTION)
            upgraded = _rj(manifest_file)
            self._eq("portable", upgraded["distribution"]["id"])
            self._eq(host_token, upgraded["hostToken"])
            self._eq(C2, upgraded["source"]["commit"])

            MODULE.install(project, SOURCE, C2, distribution=MODULE.DEFAULT_DISTRIBUTION)
            again = _rj(manifest_file)
            self._eq("portable", again["distribution"]["id"])
            self._eq(host_token, again["hostToken"])

    def test_unknown_retired_distribution_migrates_to_portable_7564(self):
        """Ids absent from the source catalog migrate like repository (#7564)."""
        with _TmpConsumer() as project:
            _inst(project)
            manifest_file = project / _MAN_J
            manifest = _rj(manifest_file)
            host_token = manifest["hostToken"]
            manifest["distribution"] = {"id": "pre-ce10-gone", "policySha256": "0" * 64}
            _wt(manifest_file, json.dumps(manifest, indent=2, sort_keys=True) + "\n")

            MODULE.install(project, SOURCE, C3, distribution=MODULE.DEFAULT_DISTRIBUTION)
            upgraded = _rj(manifest_file)
            self._eq("portable", upgraded["distribution"]["id"])
            self._eq(host_token, upgraded["hostToken"])

    def test_distribution_rejects_a_missing_profile_before_mutation(self):
        with _TDP() as root:
            source = _cs(root)
            project = root / "consumer"
            project.mkdir()
            catalog_path = manifest_path(source, "distributions.json")
            catalog = _rj(catalog_path)
            catalog["distributions"]["portable"]["profile"] = "missing"
            _wj(catalog_path, catalog)

            with self._rr(ValueError, "profile is incomplete"):
                MODULE.install(project, source, TEST_COMMIT)
            self._no((project / _CE).exists())

    def test_distribution_rejects_profile_traversal_before_mutation(self):
        with _TDP() as root:
            source = _cs(root)
            outside = root / "outside"
            outside.mkdir()
            for name in ("entrypoint.md", "profile.json"):
                _wt(outside / name, "{}")
            project = root / "consumer"
            project.mkdir()
            catalog_path = manifest_path(source, "distributions.json")
            catalog = _rj(catalog_path)
            catalog["distributions"]["portable"]["profile"] = "../../outside"
            _wj(catalog_path, catalog)

            with self._rr(ValueError, "policy is invalid"):
                MODULE.install(project, source, TEST_COMMIT)
            self._no((project / _CE).exists())

    def test_new_commit_can_harden_policy_without_changing_distribution(self):
        with _TDP() as root:
            source = _cs(root)
            project = root / "consumer"
            project.mkdir()
            MODULE.install(project, source, TEST_COMMIT)
            catalog_path = manifest_path(source, "distributions.json")
            catalog = _rj(catalog_path)
            catalog["distributions"]["portable"]["forbiddenTokens"].append("never-present-marker")
            _wj(catalog_path, catalog)

            MODULE.install(project, source, C2)

            manifest = _vi(project / _CE)
            self._eq("portable", manifest["distribution"]["id"])
            self._eq(C2, manifest["source"]["commit"])

    def test_full_status_reports_distribution_identity(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            self._eq("portable", _swd(project)["distribution"])

    def test_full_status_is_not_healthy_when_runtime_is_absent(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            result = _swd(project)

            self._eq("recovery-required", result["status"])
            self._eq("absent", result["dependencies"]["status"])
            self._in("components", result)
            self._eq("absent", result["components"]["tools"]["status"])

    def test_project_lock_closes_descriptor_when_stream_creation_fails(self):
        with _TDP() as project:
            with mock.patch.object(MODULE.os, "fdopen", side_effect=OSError("stream failed")):
                with mock.patch.object(MODULE.os, "close", wraps=MODULE.os.close) as close:
                    with self._rr(OSError, "stream failed"):
                        with MODULE.project_lock(project):
                            self.fail("lock unexpectedly acquired")
            close.assert_called_once()

    def test_clean_install_is_complete_and_manifest_bound(self):
        with _TD() as temporary:
            project = Path(temporary) / "consumer project"
            project.mkdir()

            completed = subprocess.run(  # nosec B603 - fixed interpreter and repository installer.
                [sys.executable, str(INSTALLER), "install", "--project", str(project), "--source", str(SOURCE), "--commit", TEST_COMMIT, "--skip-tools", ],
                capture_output=True, text=True, check=False,
            )

            self._eq(0, completed.returncode, completed.stderr)
            install_root = project / _CE
            manifest = _rj(install_root / "manifest.json")
            self._eq(1, manifest["schemaVersion"])
            self._eq(TEST_COMMIT, manifest["source"]["commit"])

            expected = {MODULE.payload_relative(SOURCE, path).as_posix(): sha256(path) for path in MODULE.source_files(SOURCE, "portable")}
            self._eq(expected, manifest["files"])
            for relative, digest in manifest["files"].items():
                self._eq(digest, sha256(install_root / relative), relative)

            self._no(any("__pycache__" in Path(relative).parts for relative in manifest["files"]))
            self._no(any(relative.endswith(".pyc") for relative in manifest["files"]))
            self._no((install_root / "__pycache__").exists())

    def test_portable_source_files_omit_origin_only_docs(self):
        relatives = [path.relative_to(SOURCE).as_posix() for path in MODULE.source_files(SOURCE, "portable")]

        self._no(any(relative == "assets/brand" or relative.startswith("assets/brand/") for relative in relatives))
        self._ni("docs/research.md", relatives)
        self._ni("docs/standalone.md", relatives)
        self._no(any(relative == "docs" or relative.startswith("docs/") for relative in relatives))
        self._ni("README.md", relatives)
        self._ok((SOURCE / "README.md").is_file())
        self._ok((SOURCE / "docs/standalone.md").is_file())
        self._ok(any(relative.startswith("schemas/memory-v5/") or relative.startswith("harness/schemas/memory-v5/") for relative in relatives))
        self._ni("INSTALL.md", relatives)
        self._ok(install_doc(SOURCE).is_file())
        self._no(any(relative.startswith("experiments/") for relative in relatives))
        self._ok((evals_experiments_root(SOURCE) / "harness-ab/procedure.md").is_file())
        self._in("LICENSE", relatives)

    def test_stage_loss_fails_before_publish(self):
        with _TmpConsumer() as project:
            real_copy = MODULE.shutil.copy2

            def copy_then_remove(source, destination):
                result = real_copy(source, destination)
                if Path(source).name == "README.md":
                    Path(destination).unlink()
                return result

            with mock.patch.object(MODULE.shutil, "copy2", side_effect=copy_then_remove):
                with self._rr(ValueError, "staged payload"):
                    _inst(project)

            self._no((project / _CE).exists())

    def test_installed_tree_is_rejected_as_a_source(self):
        with _TDP() as root:
            first, second = root / "first", root / "second"
            first.mkdir()
            second.mkdir()
            installed = MODULE.install(first, SOURCE, TEST_COMMIT)

            with self._rr(ValueError, "reserved manifest"):
                MODULE.install(second, installed, TEST_COMMIT)

            self._no((second / _CE).exists())

    def test_default_install_provisions_every_dependency_in_a_project_local_runtime(self):
        with _TD() as temporary:
            project = Path(temporary).resolve() / "consumer"
            project.mkdir()
            calls = []

            def provisioner(runtime, specification):
                calls.append((runtime, specification))
                return {"schemaVersion": 1}

            installed = _iwd(project, provisioner=provisioner)

            self._eq(project / _CE, installed)
            self._eq(project / _RT_DIR, calls[0][0])
            self._eq({"uv", "mempalace", "graphify", "memory"}, set(calls[0][1]["tools"]))
            self._no((installed / "__pycache__").exists())
            self._eq("healthy", _st(project)["status"])
            self._ok((project / _SK).is_file())
            self._ok((project / ".claude/skills/chaos-engine/SKILL.md").is_file())
            self._no((project / ".gemini/skills/chaos-engine/SKILL.md").is_file())
            self._ok((project / ".github/skills/chaos-engine/SKILL.md").is_file())
            self._ni("chaosengine-memory", (project / ".mcp.json").read_text())

    def test_public_install_repairs_a_missing_managed_tool_on_normal_upgrade(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            provision = _dep_provision()
            _iwd(project, provisioner=provision, distribution="repository")
            graphify = Path(dependency_module.executable(project / f"{_RT_DIR}/bin", "graphify"))
            graphify.unlink()

            _iwd(project, provisioner=provision, distribution="repository")

            self._ok(graphify.is_file())
            self._eq("healthy", _swd(project)["dependencies"]["status"])

    def test_absent_core_recovery_removes_owned_links_without_following_targets(self):
        dependency_module = _load_dep()
        specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
        with _TD() as temporary:
            runtime = Path(temporary) / _RT_DIR

            def runner(command, environment):
                del environment
                executable = Path(command[0])
                if command[1:3] == ["tool", "install"] and command[-1].startswith("graphifyy=="):
                    target = runtime / "uv-tools/graphifyy/bin/graphify"
                    _mk(target.parent)
                    _wt(target, "tool\n")
                    link = runtime / "bin/graphify"
                    _mk(link.parent)
                    self.symlink_or_skip(target, link)
                if not executable.exists() and executable.is_relative_to(runtime.parent):
                    _mk(executable.parent)
                    _wt(executable, "tool\n")
                return SimpleNamespace(stdout="tool 1.0\n", stderr="")

            dependency_module.repair(runtime, specification, runner=runner)
            removing = runtime.with_name(f"{runtime.name}.removing")
            runtime.replace(removing)

            MODULE.finalize_dependency_tombstone(removing)

            self._no(removing.exists())

    def test_status_reports_dependency_freshness_without_mutating_it(self):
        with _TmpConsumer() as project:
            old = datetime(2026, 8, 10, tzinfo=timezone.utc)
            _iwd(project, provisioner=_dep_provision(now=old))
            before = tree_digest(project / _RT_DIR)
            result = _swd(project)

            self._eq("stale", result["dependencies"]["freshness"])
            self._eq(before, tree_digest(project / _RT_DIR))

    def test_status_rejects_missing_host_adapter(self):
        # 2026.10.31.4: doctor/status must not short-circuit on host-adapter drift;
        # report recovery-required with CE_HOST_ADAPTER_DRIFT so other rows still appear.
        with _TmpConsumer() as project:
            _iwd_noop(project)
            (project / _SK).unlink()

            status = _swd(project)
            self._eq("recovery-required", status["status"])
            self._eq("recovery-required", status["hosts"]["status"])
            self._eq("CE_HOST_ADAPTER_DRIFT", status["hosts"]["code"])
            self._in("host adapter drift", status["hosts"]["detail"])
            self._eq("CE_HOST_ADAPTER_DRIFT", status["components"]["hosts"]["code"])

    def test_dependency_failure_compensates_only_a_core_published_by_this_call(self):
        with _TmpConsumer() as project:
            def fail(*args):
                del args
                raise RuntimeError("offline")

            with self._rr(RuntimeError, "offline"):
                _iwd(project, provisioner=fail)
            # #564: the core this call published stays so doctor can run.
            self._ok((project / f"{_CE}/install.py").is_file())
            self._eq(TEST_COMMIT, _st_c(project))

            _inst(project, C1)
            _inst(project)
            with self._rr(RuntimeError, "offline"):
                _iwd(project, provisioner=fail)
            self._eq(TEST_COMMIT, _st_c(project))

    def test_first_project_provision_failure_keeps_install_py_for_doctor(self):
        # #564: first project bootstrap must keep `.chaos-engine/install.py`.
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            def provision(runtime, specification):
                dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
                raise RuntimeError("provision failed")

            with self._rr(RuntimeError, "provision failed"):
                _iwd(project, provisioner=provision)

            self._ok((project / _CE / "install.py").is_file())
            self._no((project / _RT_DIR).exists())
            self._in("status", _dwd(project))

    def test_nullable_legacy_receipt_preflight_blocks_before_core_or_account_setup(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            hosts = _hosts(project)
            receipt, _ = hosts.read_receipt(project)
            legacy_path = ".grok/hooks/lifecycle.json"
            receipt["before"][legacy_path] = None
            receipt["after"][legacy_path] = None
            (project / legacy_path).unlink()
            _wt(project / legacy_path, "unexpected\n")
            (project / _HST_J).write_bytes(hosts.receipt_bytes(receipt, project))

            account_setup = mock.Mock()
            controller = SimpleNamespace(install_account_dependencies=account_setup)
            with _pm("load_dependency_controller", return_value=controller):
                with _pm("install") as core_install:
                    with self._rr(ValueError, "host adapter drift"):
                        _iwd(project, C2)

            core_install.assert_not_called()
            account_setup.assert_not_called()
            self._no((project / "graphify-out").exists())
            self._no((project / ".agents/skills/graphify").exists())

    def test_receipt_preflight_allows_a_legacy_core_binding_mismatch(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            hosts = _hosts(project)
            receipt, _ = hosts.read_receipt(project)
            receipt["coreCommit"] = "7" * 40
            (project / _HST_J).write_bytes(hosts.receipt_bytes(receipt, project))
            specification = _dep_spec()
            account_setup = mock.Mock(return_value={"commands": {name: str(Path(sys.executable).resolve()) for name in ("python3", "node", "memory-mcp", "mempalace-mcp")}})
            controller = SimpleNamespace(load_specification=lambda _path: specification, install_account_dependencies=account_setup)
            with _pm("load_dependency_controller", return_value=controller):
                with _pm("install", wraps=MODULE.install) as core_install:
                    _iwd(project, C2)

            core_install.assert_called_once()
            account_setup.assert_called_once_with(project.resolve(), specification)
            repaired, _ = hosts.read_receipt(project)
            self._eq(C2, repaired["coreCommit"])

    def test_receipt_preflight_rejects_tampering_before_core_or_account_setup(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            receipt_path = project / _HST_J
            receipt_path.write_bytes(receipt_path.read_bytes().replace(b"installed", b"tampered", 1))

            account_setup = mock.Mock()
            controller = SimpleNamespace(install_account_dependencies=account_setup)
            with _pm("load_dependency_controller", return_value=controller):
                with _pm("install") as core_install:
                    with self._rr(ValueError, "integrity drift"):
                        _iwd(project, C2)

            core_install.assert_not_called()
            account_setup.assert_not_called()

    def test_post_setup_host_failure_restores_exact_project_setup_outputs(self):
        with _TmpConsumer() as project:
            specification = _dep_spec()
            for rel, body in (
                (".agents/skills/graphify/user.txt", "keep graphify\n"),
                ("graphify-out/user.txt", "keep graph\n"),
                (".memory/config.json", "keep memory\n"),
                (f"{_PAL}/user.txt", "keep palace\n"),
            ):
                _mk((project / rel).parent)
                _wt(project / rel, body)
            _wt(project / "mempalace.yaml", "wing: keep\n")

            def install_account_dependencies(target, _specification):
                _wt(target / _DEP_J, "new receipt\n")
                for rel, body in (
                    (".agents/skills/graphify/SKILL.md", "generated\n"),
                    ("graphify-out/graph.json", "{}\n"),
                    (".memory/config.json", "{}\n"),
                ):
                    _mk((target / rel).parent)
                    _wt(target / rel, body)
                _mk(target / _PAL)
                (target / _PAL / "sqlite_exact.sqlite3").write_bytes(b"SQLite format 3\\x00")
                _wt(target / "mempalace.yaml", "wing: generated\n")
                return {"commands": {}}

            controller = SimpleNamespace(load_specification=lambda _path: specification, install_account_dependencies=install_account_dependencies)
            original_load = _lic()
            fail_once = True

            def load_with_post_setup_failure(installed_root, name):
                nonlocal fail_once
                loaded = original_load(installed_root, name)
                if name == "hosts" and fail_once:
                    fail_once = False
                    def fail_after_foreign_graphify_update(*_args, **_kwargs):
                        _wt(project / "graphify-out/concurrent.json", '{"user":true}\n')
                        raise RuntimeError("host install failed")

                    loaded.install = mock.Mock(side_effect=fail_after_foreign_graphify_update)
                return loaded

            with _pm("load_dependency_controller", return_value=controller):
                with _pm("load_installed_controller", side_effect=load_with_post_setup_failure):
                    with self._rr(RuntimeError, "host install failed"):
                        _iwd(project)

            for relative in (_DEP_J, ".agents/skills/graphify/SKILL.md", "graphify-out/graph.json"):
                self._no((project / relative).exists(), relative)
            self._eq("keep graphify\n", _rt(project / ".agents/skills/graphify/user.txt"))
            self._eq("keep graph\n", _rt(project / "graphify-out/user.txt"))
            self._eq('{"user":true}\n', _rt(project / "graphify-out/concurrent.json"))
            self._eq("{}\n", _rt(project / ".memory/config.json"))
            self._eq(b"SQLite format 3\\x00", (project / _PAL / "sqlite_exact.sqlite3").read_bytes())
            # #7465: initialize_account_project_palace merges owned excludes into the
            # LIVE_PERSISTENT yaml; host-failure restore must leave that merge in place.
            yaml_text = _rt(project / "mempalace.yaml")
            self._ok(yaml_text.startswith("wing: generated\n"), yaml_text)
            self._in("exclude_patterns:", yaml_text)
            self._in(".chaos-engine/**", yaml_text)
            # First-install provision/host failure keeps portable core for self-heal (#5629/#5630).
            self._ok((project / _CE).exists())
            self._ok((project / f"{_CE}/install.py").is_file())

    def test_keyboard_interrupt_skips_install_compensation(self):
        with _TmpConsumer() as project:
            def interrupt(*_args, **_kwargs):
                raise KeyboardInterrupt()

            with _pm("uninstall", wraps=MODULE.uninstall) as uninstall:
                with _pm("rollback", wraps=MODULE.rollback) as rollback:
                    with self.assertRaises(KeyboardInterrupt):
                        _iwd(project, provisioner=interrupt)
                    uninstall.assert_not_called()
                    rollback.assert_not_called()
            self._ok((project / _CE).is_dir())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_keyboard_interrupt_skips_uninstall_compensation(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            original_hosts = _lic()
            cancelled = []

            def load_hosts(installed_root, name):
                controller = original_hosts(installed_root, name)
                if name == "hosts":
                    real_cancel = controller.cancel_uninstall

                    def cancel(target):
                        cancelled.append(True)
                        return real_cancel(target)

                    controller.cancel_uninstall = cancel
                return controller

            with _pm("load_installed_controller", side_effect=load_hosts):
                with _pm("uninstall", side_effect=KeyboardInterrupt()):
                    with self.assertRaises(KeyboardInterrupt):
                        _uwd(project)

            self._eq([], cancelled)
            self._ok((project / _CE).is_dir())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_initializer_failure_removes_only_runtime_created_by_install(self):
        with _TmpConsumer() as project:
            original_load = _lic()

            def load_with_failure(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock(side_effect=RuntimeError("initialization failed"))
                return controller

            with _pm("load_installed_controller", side_effect=load_with_failure):
                with self._rr(RuntimeError, "initialization failed"):
                    _iwd(project, provisioner=_dep_provision())

            self._no((project / _RT_DIR).exists())

    def test_initializer_failure_preserves_preexisting_verified_runtime(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            runtime = project / _RT_DIR
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
            before = tree_digest(runtime)
            original_load = _lic()

            def load_with_failure(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock(side_effect=RuntimeError("initialization failed"))
                return controller

            with _pm("load_installed_controller", side_effect=load_with_failure):
                with self._rr(RuntimeError, "initialization failed"):
                    _iwd_noop(project)

            self._eq(before, tree_digest(runtime))

    def test_failed_update_restores_the_previous_host_generation(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            before_receipt = (project / _HST_J).read_bytes()
            before_adapter = (project / _SK).read_bytes()
            changed_source = _changed_hosts_src(Path(temporary))

            with self._rr(RuntimeError, "offline"):
                _iwd(project, C2, changed_source, provisioner=lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline")))

            self._eq(TEST_COMMIT, _st_c(project))
            self._eq(before_receipt, (project / _HST_J).read_bytes())
            self._eq(before_adapter, (project / _SK).read_bytes())

    def test_failed_host_compensation_does_not_skip_core_rollback(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            changed_source = _changed_hosts_src(Path(temporary))

            def fail_after_host_update(*_args, **_kwargs):
                _wt(project / "AGENTS.md", "concurrent edit\n")
                raise RuntimeError("offline")

            with self._rr(ValueError, "host adapter drift"):
                _iwd(project, C2, changed_source, provisioner=fail_after_host_update)

            self._eq(TEST_COMMIT, _st_c(project))

    def test_public_rollback_restores_the_matching_host_generation(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            old_adapter = (project / _SK).read_bytes()
            _iwd_noop(project, C2, _changed_hosts_src(Path(temporary)))

            with legacy_dependency_controller_fixture():
                _rb(project, provisioner=_noop)

            self._eq(TEST_COMMIT, _swd(project)["commit"])
            self._eq(old_adapter, (project / _SK).read_bytes())

    def test_public_rollback_resumes_the_recorded_target_generation_after_core_swap(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _cross_rb_setup(project, Path(temporary), rewrite=True)

            with legacy_dependency_controller_fixture():
                _rb(project, provisioner=_noop)

            self._eq(TEST_COMMIT, _swd(project)["commit"])
            self._no(project.joinpath(MODULE.CROSS_ROLLBACK_JOURNAL_NAME).exists())

    def test_status_reports_recovery_during_cross_resource_rollback(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _cross_rb_setup(project, Path(temporary))

            result = _swd(project)

            self._eq("recovery-required", result["status"])
            self._eq("recovery-required", result["hosts"]["status"])

    def test_cross_rollback_journal_scratch_recovers_and_swapped_intent_is_rejected(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            changed_source = copy_source(Path(temporary) / "changed")
            _iwd_noop(project, C2, changed_source)
            journal = MODULE.write_cross_rollback_journal(project, TEST_COMMIT, C2)
            journal.write_bytes(journal.read_bytes()[:17])
            recovered = MODULE.read_cross_rollback_journal(project)
            self._eq(TEST_COMMIT, recovered["desiredCommit"])
            self._ok(journal.exists())

            value = _rj(journal)
            value["desiredCommit"], value["priorCommit"] = value["priorCommit"], value["desiredCommit"]
            body = {key: item for key, item in value.items() if key != "integritySha256"}
            value["integritySha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            _wj(journal, value)

            with self._rr(ValueError, "not authenticated"):
                _rb(project, provisioner=_noop)

    def test_cross_rollback_recovery_never_executes_a_drifted_controller(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            MODULE.write_cross_rollback_journal(project, TEST_COMMIT, C2)
            marker = project / "controller-executed.txt"
            hosts = project / MODULE.INSTALL_DIRECTORY / "runtime/hosts.py"
            _wt(hosts, f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n")

            with self._rr(ValueError, "ownership drift"):
                MODULE.read_cross_rollback_journal(project)

            self._no(marker.exists())

    def test_completed_rollback_with_only_receipt_intent_finishes_cleanup(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _cross_rb_setup(project, Path(temporary))
            _hosts(project).install(project, core_commit=TEST_COMMIT)
            transaction = project / MODULE.CROSS_ROLLBACK_JOURNAL_NAME
            (transaction / "journal.json").unlink()
            transaction.rmdir()

            with legacy_dependency_controller_fixture():
                _rb(project, provisioner=_noop)

            self._eq(TEST_COMMIT, _swd(project)["commit"])

    def test_cross_rollback_journal_does_not_require_hard_links(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            _hosts(project).set_rollback_intent(project, C2, TEST_COMMIT)
            with mock.patch.object(MODULE.os, "link", side_effect=OSError("unsupported")):
                journal = MODULE.write_cross_rollback_journal(project, C2, TEST_COMMIT)

            self._ok(journal.is_file())

    def test_dependency_failure_does_not_delete_a_concurrent_core_update(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            changed_source = copy_source(Path(temporary) / "changed")
            _wt(_harness_tree(changed_source) / "references/roles.md", "changed\n")

            def interleave(runtime, specification):
                del runtime, specification
                MODULE.install(project, changed_source, C2)
                raise RuntimeError("offline")

            with _pm("PROJECT_LOCK_WAIT_SECONDS", 0):
                with self._rr(RuntimeError, "already running"):
                    _iwd(project, provisioner=interleave)

            # The locked concurrent install never published. #564 keeps this call's core.
            self._ok((project / f"{_CE}/install.py").is_file())
            self._eq(TEST_COMMIT, _st_c(project))



if __name__ == "__main__":
    unittest.main()
