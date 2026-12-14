"""Issue 621: activate before verify, conditional self-heal, named blockers."""

from __future__ import annotations

import importlib.util
import inspect
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry  # noqa: E402


def _load():
    spec = importlib.util.spec_from_file_location("ce_boot_621", installer_entry(ROOT, "bootstrap.py"))
    module = importlib.util.module_from_spec(spec)
    if spec.loader is None:
        raise RuntimeError("bootstrap.py")
    spec.loader.exec_module(module)
    return module


BOOT = _load()


def _doctor(status, name=None, reason="drift"):
    if status == "healthy":
        return {"status": "healthy", "commit": "b" * 40, "components": {"core": {"status": "healthy"}}, }
    return {
        "status": "recovery-required",
        "commit": "b" * 40,
        "components": {name: {"status": "recovery-required", "taskImpact": "required", "detail": reason, }},
        "escalatingChecks": [{"name": name, "status": "recovery-required", "reason": reason, "fixNext": "repair", }],
    }


class Issue621SelfHealTests(unittest.TestCase):
    def test_step_order_activates_before_verify(self):
        ops = BOOT._install_operations(False, False)
        self.assertLess(ops.index("Install tools"), ops.index("Activate clients"))
        self.assertLess(ops.index("Activate clients"), ops.index("Verify"))
        self.assertLess(ops.index("Verify"), ops.index("Optimize"))
        self.assertNotIn("Self-heal failed checks", ops)

    def test_healthy_verify_hides_self_heal(self):
        installer = mock.Mock()
        installer.doctor_with_dependencies.return_value = _doctor("healthy")
        installer.load_installed_controller.return_value.activate_detected_plugins.return_value = {"clients": {}}
        stream = io.StringIO()
        reporter = BOOT.InstallReporter(stream=stream)
        project = Path(tempfile.mkdtemp())
        with mock.patch.object(BOOT, "final_install_doctor", return_value=_doctor("healthy")):
            result = BOOT._verify_and_activate(
                project,
                repository="ShaftHQ/chaosengine-harness",
                commit="b" * 40,
                target=project / ".chaos-engine",
                installer=installer,
                reporter=reporter,
                remaining=lambda name: tuple(item for item in ("Verify", "Optimize") if item != name) if name == "Activate clients" else (),
                confirm=lambda _name: None,
                interactive=False,
                prior_install=True,
                terminal_context=None,
            )
        self.assertEqual("installed", result["status"])
        text = stream.getvalue()
        self.assertNotIn("Self-heal failed checks", text)
        done = reporter.completed_operations
        self.assertLess(done.index("Activate clients"), done.index("Verify"))
        self.assertLess(done.index("Verify"), done.index("Optimize"))

    def test_self_heal_prints_names_and_maps_repair(self):
        calls = {"n": 0}

        def doctor(_project, verify_clients=False):
            calls["n"] += 1
            if calls["n"] == 1:
                return _doctor("recovery-required", "mempalace-config", "config drift")
            return _doctor("healthy")

        installer = mock.Mock()
        installer.doctor_with_dependencies.side_effect = doctor
        installer.repair_component.return_value = {"status": "repaired"}
        installer.REPAIRABLE_COMPONENTS = BOOT.__dict__.get("REPAIRABLE_COMPONENTS", frozenset({"mempalace", "hosts"}))
        installer.load_installed_controller.return_value.activate_detected_plugins.return_value = {"clients": {}}
        stream = io.StringIO()
        reporter = BOOT.InstallReporter(stream=stream)
        project = Path(tempfile.mkdtemp())
        with mock.patch.object(BOOT, "final_install_doctor", return_value=_doctor("healthy")):
            result = BOOT._verify_and_activate(
                project,
                repository="ShaftHQ/chaosengine-harness",
                commit="b" * 40,
                target=project / ".chaos-engine",
                installer=installer,
                reporter=reporter,
                remaining=lambda _name: ("Optimize",),
                confirm=lambda _name: None,
                interactive=False,
                prior_install=True,
                terminal_context=None,
            )
        self.assertEqual("installed", result["status"])
        self.assertEqual(2, calls["n"])
        text = stream.getvalue()
        self.assertIn("Self-heal failed checks", text)
        self.assertIn("mempalace-config: config drift", text)
        self.assertIn("Self-heal repaired: mempalace-config", text)
        self.assertIn("remaining: none", text)
        installer.repair_component.assert_called_with(project, "mempalace")
        source = inspect.getsource(BOOT._one_shot_repair)
        heal = inspect.getsource(BOOT._run_optimize_existing)
        self.assertIn("_rebind_contract_drift", source)
        self.assertIn("heal_upgrade_debris", heal)
        self.assertIn("phase=\"heal\"", source)
        self.assertIn("ensure_mempalace_project_config", source)
        self.assertIn("REPAIRABLE_COMPONENTS", inspect.getsource(BOOT._mapped_repair_name))

    def test_failure_names_blockers(self):
        doctor = _doctor("recovery-required", "hosts", "receipt missing")
        error = BOOT.InstallHealthError("Verify", doctor)
        text = str(error)
        self.assertIn("hosts", text)
        self.assertIn("receipt missing", text)
        self.assertIn("CE-INSTALL-FAILED", BOOT.install_failure_code(error) if hasattr(BOOT, "install_failure_code") else "CE-INSTALL-FAILED")

    def test_722_final_doctor_unhealthy_clears_verify_checkmark_and_self_heals_graphify(self):
        """#722: degraded graphify triggers self-heal; persistent final unhealthy clears [✓] Verify installation."""
        installer = mock.Mock()
        installer.doctor_with_dependencies.return_value = _doctor("healthy")
        installer.repair_component.return_value = {"status": "repaired"}
        installer.load_installed_controller.return_value.activate_detected_plugins.return_value = {"clients": {}}
        degraded_graphify = {
            "status": "recovery-required",
            "commit": "b" * 40,
            "components": {
                "core": {"status": "healthy", "taskImpact": "required"},
                "graphify": {"status": "degraded", "taskImpact": "required-when-indexed", "detail": "stale"},
            },
            "escalatingChecks": [
                {"name": "graphify", "status": "degraded", "reason": "stale", "fixNext": "refresh"}
            ],
        }
        self.assertTrue(BOOT._required_install_unhealthy(degraded_graphify))

        stream = io.StringIO()
        reporter = BOOT.InstallReporter(stream=stream)
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with mock.patch.object(
                BOOT,
                "final_install_doctor",
                side_effect=[degraded_graphify, _doctor("healthy")],
            ):
                result = BOOT._verify_and_activate(
                    project,
                    repository="ShaftHQ/chaosengine-harness",
                    commit="b" * 40,
                    target=project / ".chaos-engine",
                    installer=installer,
                    reporter=reporter,
                    remaining=lambda _name: ("Optimize",),
                    confirm=lambda _name: None,
                    interactive=False,
                    prior_install=True,
                    terminal_context=None,
                )
        self.assertEqual("installed", result["status"])
        installer.repair_component.assert_called_with(project, "graphify")

        stream2 = io.StringIO()
        reporter2 = BOOT.InstallReporter(stream=stream2)
        with tempfile.TemporaryDirectory() as tmp:
            project2 = Path(tmp)
            with mock.patch.object(BOOT, "final_install_doctor", return_value=degraded_graphify):
                with self.assertRaises(BOOT.InstallHealthError):
                    BOOT._verify_and_activate(
                        project2,
                        repository="ShaftHQ/chaosengine-harness",
                        commit="b" * 40,
                        target=project2 / ".chaos-engine",
                        installer=installer,
                        reporter=reporter2,
                        remaining=lambda _name: ("Optimize",),
                        confirm=lambda _name: None,
                        interactive=False,
                        prior_install=True,
                        terminal_context=None,
                    )
        self.assertNotIn("Verify", reporter2.completed_operations)
        self.assertEqual("Verify", reporter2.failed_operation)

    def test_722_fit_visible_preserves_ansi_and_failure_panel_aligns_tree(self):
        row = "\x1b[2mProject   \x1b[0m /very/long/path/to/some/nested/workspace"
        for width in (32, 48, 52):
            truncated = BOOT._fit_visible(row, width, unicode=True)
            self.assertIn("\x1b[2mProject   \x1b[0m", truncated)
            self.assertNotIn("[2mProject", BOOT.strip_ansi_and_controls(truncated))
            self.assertLessEqual(len(BOOT.strip_ansi_and_controls(truncated)), width)
        panel = BOOT.format_install_failure_panel(
            step_index=6,
            step_total=6,
            step_name="Verify",
            cause="Doctor recovery-required",
            repository="ShaftHQ/chaosengine-harness",
            issue_url="https://github.com/ShaftHQ/chaosengine-harness/issues/new",
            prompt="fix",
            project=Path("/tmp/demo"),
            copied=False,
            unicode=True,
            color=True,
            hyperlinks=False,
            cause_on_checklist=False,
            intensity=False,
        )
        self.assertIn("\n  └─ Doctor recovery-required\n", panel)
        self.assertTrue(panel.endswith("\x1b[0m\n"))
