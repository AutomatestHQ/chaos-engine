"""Issue 608: doctor banner, optimize load, one-shot repair, self-host drift, failure UX."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry  # noqa: E402


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, installer_entry(ROOT, filename))
    module = importlib.util.module_from_spec(spec)
    if spec.loader is None:
        raise RuntimeError(filename)
    spec.loader.exec_module(module)
    return module


BOOT = _load("ce_boot_608", "bootstrap.py")
INSTALL = _load("ce_install_608", "install.py")


class SolidificationTests(unittest.TestCase):
    def test_recovery_banner_names_blocker_not_full_health(self):
        report = BOOT.format_install_report(
            project=Path("/tmp/proj"),
            doctor_status="recovery-required",
            healthy=20,
            total=20,
            commit="a" * 40,
            clients={},
            repository="ShaftHQ/chaosengine-harness",
            source_label="main",
            elapsed="00:01",
            blockers=[{"name": "mempalace-config", "reason": "config drift", "fixNext": "python3 .chaos-engine/install.py repair --project . --component mempalace", }],
        )
        self.assertNotIn("(20/20)", report)
        self.assertIn("mempalace-config", report)
        self.assertIn("config drift", report)
        self.assertIn("Fix:", report)
        self.assertIn("1 blocking", report)

    def test_optimize_loads_from_overlay_without_runtime_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            runtime = project / ".chaos-engine" / "runtime"
            runtime.mkdir(parents=True)
            (runtime / "setup_optimizer.py").write_text(
                "def heal_upgrade_debris(project, **kwargs):\n"
                "    return {'fixed': []}\n"
                "def convert_host_mcps_to_cli(project, **kwargs):\n"
                "    return {'converted': [{'tool_count': 2}], 'scope': kwargs.get('scope')}\n",
                encoding="utf-8",
            )
            seen = {}

            class Reporter:
                detail = ""

                def start(self, name, remaining=()):
                    seen["start"] = name

                def complete(self, name, remaining=()):
                    seen["complete"] = name

            reporter = Reporter()
            BOOT._run_optimize_existing(project, reporter=reporter, remaining=lambda _name: (), scope="project", phase="mcp")
            self.assertEqual("Optimize", seen["start"])
            self.assertEqual("Optimize", seen["complete"])
            self.assertIn("converted 1 MCP", reporter.detail)

    def test_one_shot_repair_skips_handoff(self):
        calls = {"n": 0}

        def doctor(_project, verify_clients=False):
            calls["n"] += 1
            if calls["n"] == 1:
                return {
                    "status": "recovery-required",
                    "commit": "b" * 40,
                    "components": {"mempalace-config": {"status": "recovery-required", "taskImpact": "required", "detail": "drift", "fixNext": "repair", }},
                    "escalatingChecks": [{"name": "mempalace-config", "status": "recovery-required", "reason": "drift", "fixNext": "repair", }],
                }
            return {"status": "healthy", "commit": "b" * 40, "components": {"core": {"status": "healthy"}}, }

        installer = mock.Mock()
        installer.doctor_with_dependencies.side_effect = doctor
        installer.repair_component.return_value = {"status": "repaired"}
        installer.load_installed_controller.return_value.activate_detected_plugins.return_value = {"clients": {}}
        project = Path(tempfile.mkdtemp())
        reporter = BOOT.InstallReporter(stream=io.StringIO())
        healthy = {"status": "healthy", "commit": "b" * 40, "components": {"core": {"status": "healthy"}}}
        with mock.patch.object(BOOT, "final_install_doctor", return_value=healthy):
            result = BOOT._verify_and_activate(
                project,
                repository="ShaftHQ/chaosengine-harness",
                commit="b" * 40,
                target=project / ".chaos-engine",
                installer=installer,
                reporter=reporter,
                remaining=lambda _name: (),
                confirm=lambda _name: None,
                interactive=False,
                prior_install=False,
                terminal_context=None,
            )
        self.assertEqual("installed", result["status"])
        installer.repair_component.assert_called()

    def test_self_host_commit_drift_is_sync_advisory(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            project.mkdir(exist_ok=True)
            (project / "install.py").write_text("#\n", encoding="utf-8")
            (project / "VERSION").write_text("1.20261206.4\n", encoding="utf-8")
            skill = project / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("#\n", encoding="utf-8")
            overlay = project / ".chaos-engine"
            overlay.mkdir()
            (overlay / "VERSION").write_text("1.20261206.4\n", encoding="utf-8")
            pinned = "a" * 40
            recorded = "b" * 40
            (overlay / "manifest.json").write_text(json.dumps({"source": {"commit": pinned}}), encoding="utf-8")
            (project / ".chaos-engine-hosts.json").write_text(json.dumps({"coreCommit": recorded}), encoding="utf-8")
            components = {"core": {"status": "healthy"}}
            INSTALL._attach_l84_l92_doctor_findings(project, overlay, components)
            self.assertEqual("sync-advisory", components["core"]["status"])

    def test_failure_panel_hides_prompt_unless_copy(self):
        prompt = "Continue ChaosEngine install in this folder.\n" + ("line\n" * 11)
        with mock.patch.dict("os.environ", {"CHAOS_ENGINE_VERBOSE": "", "CHAOS_ENGINE_COPY_PROMPT": ""}, clear=False):
            quiet = BOOT.format_install_failure_panel(
                step_index=7, step_total=7, step_name="Verify installation",
                cause="Doctor recovery-required\n! mempalace-config: drift\nFix: repair",
                cause_on_checklist=False, issue_url="https://github.com/o/r/issues/new?template=chaos-engine-installer.yml",
                repository="o/r", project=Path("/tmp/p"), prompt=prompt,
                unicode=True, color=False, intensity=False, hyperlinks=False, copied=False,
            )
        self.assertNotIn("Continue ChaosEngine install", quiet)
        self.assertIn("agent-prompt.md", quiet)
        self.assertIn("mempalace-config", quiet)
        self.assertIn("Fix: repair", quiet)
        with mock.patch.dict("os.environ", {"CHAOS_ENGINE_COPY_PROMPT": "1"}, clear=False):
            shown = BOOT.format_install_failure_panel(
                step_index=7, step_total=7, step_name="Verify installation",
                cause="Doctor recovery-required", cause_on_checklist=False,
                issue_url="https://github.com/o/r/issues/new?template=x",
                repository="o/r", project=Path("/tmp/p"), prompt=prompt,
                unicode=True, color=False, intensity=False, hyperlinks=False, copied=False,
            )
        self.assertIn("Continue ChaosEngine install", shown)

    def test_deps_fingerprint_skips_uv(self):
        from runtime import dependencies as deps

        with tempfile.TemporaryDirectory() as temporary:
            generation = Path(temporary)
            scripts = generation / "bootstrap" / "bin"
            scripts.mkdir(parents=True)
            (scripts / "uv").write_text("#!/bin/sh\n", encoding="utf-8")
            spec = {"tools": {"uv": "0.5.0"}}
            mark = deps.deps_fingerprint(spec)
            (generation / ".deps-fingerprint").write_text(mark + "\n", encoding="utf-8")
            called = {"n": 0}

            def inner(*_a, **_k):
                called["n"] += 1

            with mock.patch.object(deps, "_provision_generation_runtimes", inner):
                deps.provision_generation_runtimes(generation, generation / "tx", spec)
            self.assertEqual(0, called["n"])
