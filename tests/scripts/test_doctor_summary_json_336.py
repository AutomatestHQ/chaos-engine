"""Issue #336: --agent-summary's hard rows must also fail doctor --json.

The summary already printed `doctor: fail` for several live rows while --json
and both exit codes stayed healthy. These tests keep the two views in step.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, installer_entry, runtime_root  # noqa: E402
ensure_import_path(ROOT)
INSTALLER = installer_entry(ROOT, "install.py")
POLICY = "ab" * 32


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class DoctorSummaryJsonAgreementTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.install = load("ce_doctor_summary_json_336", INSTALLER)

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.project = Path(self._temporary.name) / "adopter"
        self.project.mkdir()
        for args in (("init", "-q"), ("config", "user.email", "336@example.invalid"), ("config", "user.name", "Doctor 336"), ):
            subprocess.run(["git", "-C", str(self.project), *args], check=True, capture_output=True, text=True, )
        self.hooks = self.project / "chaos-engine-hooks"
        self.hooks.mkdir()

    def tearDown(self):
        self._temporary.cleanup()

    def _wire_hooks(self) -> None:
        subprocess.run(["git", "-C", str(self.project), "config", "core.hooksPath", str(self.hooks)], check=True, capture_output=True, text=True, )

    def _views(self):
        healthy = {
            "schemaVersion": 2,
            "identity": self.install.CANONICAL_IDENTITY,
            "kind": "doctor",
            "status": "healthy",
            "commit": "a" * 40,
            "policySha256": POLICY,
            "components": {"core": {"status": "healthy", "taskImpact": "required"}},
            "hosts": {"status": "healthy"},
        }
        with (
            mock.patch.object(self.install, "doctor_with_dependencies", return_value=healthy),
            mock.patch.object(self.install, "validate_diagnostic_json", side_effect=lambda document: document),
            mock.patch.object(self.install, "installed_project", return_value=self.project),
        ):
            document = self.install.status_json(self.project, active_probes=True)
            summary = self.install.format_agent_summary(document)
            doctor_code = self.install.doctor_exit_code(document)
            summary_code = self.install.agent_summary_exit_code(document)
        return document, summary, doctor_code, summary_code

    def test_differing_guard_fails_json_and_both_exit_codes(self):
        self._wire_hooks()
        (self.hooks / "secret_guard.py").write_text("# differs from the canonical guard\n", encoding="utf-8")
        document, summary, doctor_code, summary_code = self._views()
        self.assertTrue(summary.startswith("doctor: fail"), summary)
        self.assertNotEqual("healthy", str(document.get("status")))
        row = document["components"]["secret-guard"]
        self.assertEqual("recovery-required", row["status"])
        self.assertEqual("required", row["taskImpact"])
        self.assertNotIn("token", row)
        self.assertEqual(1, doctor_code)
        self.assertEqual(1, summary_code)

    def test_diagnostic_value_keeps_status_rows_and_drops_credential_scalars(self):
        rendered = self.install._diagnostic_value(
            {
                "token": "raw-credential",
                "authorization": {"password": "raw-credential", "user": "kept-name"},
                "tokens": ["raw-credential"],
                "secret-guard": {"status": "recovery-required", "taskImpact": "required", "detail": "drift", "token": "raw-credential", },
            },
            self.project,
        )
        self.assertNotIn("token", rendered)
        self.assertNotIn("authorization", rendered)
        self.assertNotIn("tokens", rendered)
        self.assertEqual("recovery-required", rendered["secret-guard"]["status"])
        self.assertEqual("drift", rendered["secret-guard"]["detail"])
        self.assertNotIn("token", rendered["secret-guard"])

    def test_passing_rows_keep_json_healthy_and_summary_pass(self):
        document, summary, doctor_code, summary_code = self._views()
        self.assertTrue(summary.startswith("doctor: pass"), summary)
        self.assertEqual("healthy", str(document.get("status")))
        self.assertEqual(0, doctor_code)
        self.assertEqual(0, summary_code)

    def test_advisory_rows_never_flip_the_verdict(self):
        document, summary, doctor_code, _ = self._views()
        self.assertTrue(any(line.startswith("backup-remote:") for line in summary.splitlines()))
        self.assertTrue(any(line.startswith("backups-watch:") for line in summary.splitlines()))
        self.assertTrue(summary.startswith("doctor: pass"), summary)
        self.assertEqual("healthy", str(document.get("status")))
        self.assertEqual(0, doctor_code)

    def test_chaosengine_cli_advisory_absent_vs_broken_import(self):
        prereq = load("ce_prereq_836", runtime_root(ROOT) / "prerequisites.py")
        # Absent on overlay-only systems: returns None cleanly
        self.assertIsNone(prereq.chaosengine_cli_advisory(which=lambda _cmd: None))
        # Broken CLI on PATH: sync-advisory with CE_CLI_IMPORT_ERROR, never escalates overall doctor
        broken = mock.MagicMock(returncode=1, stdout="", stderr="ModuleNotFoundError: No module named 'chaosengine_harness'")
        advisory = prereq.chaosengine_cli_advisory(which=lambda _cmd: "/usr/local/bin/chaosengine-harness", runner=lambda *_a, **_kw: broken)
        self.assertIsNotNone(advisory)
        self.assertEqual("sync-advisory", advisory["status"])
        self.assertEqual("advisory", advisory["taskImpact"])
        self.assertEqual("CE_CLI_IMPORT_ERROR", advisory["code"])
        self.assertFalse(self.install.component_escalates_overall(advisory))
        healthy_cli = mock.MagicMock(returncode=0, stdout="usage: chaosengine-harness", stderr="")
        self.assertIsNone(prereq.chaosengine_cli_advisory(which=lambda _cmd: "/usr/local/bin/chaosengine-harness", runner=lambda *_a, **_kw: healthy_cli))


if __name__ == "__main__":
    unittest.main()
