"""Verify #477 B/C and #481 REQ-6/7 acceptance criteria via unit tests."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry, runtime_root  # noqa: E402

def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

class TestIssue477BNonHttpUpgradeFailurePrintsCauseUnhealthyAndExitsNonzero(unittest.TestCase):
    def test_477_b_non_http_upgrade_failure_prints_cause_unhealthy_and_exits_nonzero(self):
        bootstrap = _load("ce_bootstrap_477_481", installer_entry(ROOT, "bootstrap.py"))

        td = tempfile.mkdtemp()
        try:
            core = Path(td) / ".chaos-engine"
            core.mkdir(parents=True, exist_ok=True)
            (core / "install.py").write_text("# probe\n", encoding="utf-8")

            doctor_return = {"status": "recovery-required", "commit": "a" * 40, "components": {"hosts": {"status": "recovery-required"}, "kernel": {"status": "healthy"}, }, }

            stderr_capture = io.StringIO()
            stdout_capture = io.StringIO()

            class _Tty(io.StringIO):
                def isatty(self):
                    return True

            clean_env = {k: v for k, v in os.environ.items() if k not in {"CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CI"}}

            with mock.patch.object(bootstrap, "existing_core_doctor", return_value=doctor_return), \
                 mock.patch.object(bootstrap, "resolve_version_pin", return_value=None), \
                 mock.patch.object(bootstrap, "resolve_local_clone", return_value=None), \
                 mock.patch.object(bootstrap, "resolve_latest", return_value=("a" * 40, "main")), \
                 mock.patch.object(bootstrap, "download_source", side_effect=RuntimeError("proxy handshake broke")), \
                 mock.patch.object(sys, "stdout", _Tty()), \
                 mock.patch.object(sys, "stderr", stderr_capture), \
                 mock.patch.object(bootstrap, "_defer_installed_upgrade", return_value=True), \
                 mock.patch.dict(os.environ, clean_env, clear=True):
                with mock.patch.object(sys, "argv", ["bootstrap.py", "--project", td, "--repository", "test/repo"]):
                    result = bootstrap.main()

            stderr_text = stderr_capture.getvalue()
            stdout_text = stdout_capture.getvalue()
            self.assertEqual(1, result)
            combined = stderr_text + stdout_text
            self.assertIn("CE-UPGRADE-FAILED", combined)
            self.assertIn("proxy handshake broke", combined)
            self.assertIn("hosts", combined)
            self.assertIn("repair --project . --component hosts", combined)
            self.assertNotIn("open a host", combined)
            self.assertNotIn("kernel (", combined)
        finally:
            shutil.rmtree(td, ignore_errors=True)

class TestIssue477CClaudeProbeUsesInstalledListAndHandlesTimeoutAndErrors(unittest.TestCase):
    def test_477_c_claude_probe_uses_installed_list_and_handles_timeout_and_errors(self):
        hosts_mod = _load("ce_hosts_477_481", runtime_root(ROOT) / "hosts.py")

        # (a) Empty JSON [] -> call without --available
        runner_calls = []

        def fake_runner_empty(*args, **kwargs):
            runner_calls.append(args)
            completed = subprocess.CompletedProcess(args=args[0] if isinstance(args[0], list) else [args[0]], returncode=0, stdout="[]", stderr="", )
            return completed

        td = tempfile.mkdtemp()
        try:
            core = Path(td) / ".chaos-engine"
            core.mkdir(parents=True, exist_ok=True)
            (core / "install.py").write_text("# probe\n", encoding="utf-8")

            _which_factory = lambda c: "/bin/claude" if c == "claude" else None
            with mock.patch.object(hosts_mod, "activation_contract", return_value=(Path(td), "default-marketplace", "test-plugin-id", "1.0.0")), \
                 mock.patch.object(hosts_mod, "activation_plugins", return_value={"test": {"id": "test-plugin-id"}}):
                status = hosts_mod.detected_plugin_status(Path(td), runner=fake_runner_empty, which=_which_factory)

            # Verify claude was called with plugin list --json (not --available)
            self.assertIn(["/bin/claude", "plugin", "list", "--json"], [list(c[0]) for c in runner_calls])
            self.assertFalse(any("--available" in (c[0] if isinstance(c[0], list) else list(c[0])) for c in runner_calls))
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # (b) Timeout -> unverified + timed out reason
        runner_calls.clear()

        def fake_runner_timeout(*args, **kwargs):
            runner_calls.append(args)
            raise subprocess.TimeoutExpired(["claude"], 30)

        td = tempfile.mkdtemp()
        try:
            core = Path(td) / ".chaos-engine"
            core.mkdir(parents=True, exist_ok=True)
            (core / "install.py").write_text("# probe\n", encoding="utf-8")

            _which_factory = lambda c: "/bin/claude" if c == "claude" else None
            with mock.patch.object(hosts_mod, "activation_contract", return_value=(Path(td), "default-marketplace", "test-plugin-id", "1.0.0")), \
                 mock.patch.object(hosts_mod, "activation_plugins", return_value={"test": {"id": "test-plugin-id"}}):
                status = hosts_mod.detected_plugin_status(Path(td), runner=fake_runner_timeout, which=_which_factory)

            claude_status = status.get("claude", {})
            self.assertEqual(claude_status.get("status"), "unverified")
            self.assertIn("timed out after 30s", claude_status.get("reason", ""))
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # (c) SubprocessError -> unverified
        runner_calls.clear()

        def fake_runner_subprocess_err(*args, **kwargs):
            runner_calls.append(args)
            raise subprocess.SubprocessError("boom")

        td = tempfile.mkdtemp()
        try:
            core = Path(td) / ".chaos-engine"
            core.mkdir(parents=True, exist_ok=True)
            (core / "install.py").write_text("# probe\n", encoding="utf-8")

            _which_factory = lambda c: "/bin/claude" if c == "claude" else None
            with mock.patch.object(hosts_mod, "activation_contract", return_value=(Path(td), "default-marketplace", "test-plugin-id", "1.0.0")), \
                 mock.patch.object(hosts_mod, "activation_plugins", return_value={"test": {"id": "test-plugin-id"}}):
                status = hosts_mod.detected_plugin_status(Path(td), runner=fake_runner_subprocess_err, which=_which_factory)

            claude_status = status.get("claude", {})
            self.assertEqual(claude_status.get("status"), "unverified")
        finally:
            shutil.rmtree(td, ignore_errors=True)

class TestIssue477CDocotorMainMapsTimeoutSubprocessAndGenericErrorToBlockedJson(unittest.TestCase):
    def test_477_c_doctor_main_maps_timeout_subprocess_and_generic_error_to_blocked_json(self):
        install_mod = _load("ce_install_doctor", installer_entry(ROOT, "install.py"))

        for error, expected_code in [
            (subprocess.TimeoutExpired(["claude"], 30), "CE_DOCTOR_PROBE_TIMEOUT"),
            (subprocess.SubprocessError("sub err"), "CE_DOCTOR_SUBPROCESS_ERROR"),
            (RuntimeError("unexpected"), "CE_DIAGNOSTIC_UNAVAILABLE"),
        ]:
            td = tempfile.mkdtemp()
            try:
                stdout_capture = io.StringIO()

                with mock.patch.dict("os.environ", {"CHAOS_ENGINE_USER_DIR": os.path.join(td, ".ce-user")}), \
                     mock.patch.object(install_mod, "_doctor_result", side_effect=error), \
                     mock.patch.object(sys, "argv", ["install.py", "doctor", "--json", "--project", td]), \
                     mock.patch("builtins.print", side_effect=print) as mock_print:
                    # Capture what print outputs
                    captured = []
                    def capture_print(*args, **kwargs):
                        captured.append(" ".join(str(a) for a in args))

                    with mock.patch("builtins.print", side_effect=capture_print):
                        exit_code = install_mod.main()

                self.assertEqual(1, exit_code)
                stdout_text = "\n".join(captured)
                parsed = json.loads(stdout_text)
                self.assertEqual(parsed["status"], "Blocked")
                self.assertEqual(parsed["diagnosticCode"], expected_code)
            finally:
                shutil.rmtree(td, ignore_errors=True)

class TestIssue477C5ComponentFixNextNeverRecommendsOnelinerWhenCoreExists(unittest.TestCase):
    def test_477_c5_component_fix_next_never_recommends_oneliner_when_core_exists(self):
        install_mod = _load("ce_install_fixnext", installer_entry(ROOT, "install.py"))

        td = tempfile.mkdtemp()
        try:
            core = Path(td) / ".chaos-engine"
            core.mkdir(parents=True, exist_ok=True)
            (core / "install.py").write_text("# probe\n", encoding="utf-8")

            test_cases = [
                ("core", "CE_CORE_MISSING"),
                ("hosts", "CE_WIPED_RUNTIME"),
                ("hosts", "CE_HOSTS_RECEIPT_MISSING"),
                ("hosts", "CE_HOST_ADAPTER_DRIFT"),
                ("hooks", "CE_HOOKS_PROBE_FAILED"),
                ("mempalace", "CE_MEMPALACE_UNINITIALIZED"),
            ]

            for name, code in test_cases:
                item = {"status": "recovery-required", "code": code, "taskImpact": "required", }
                result = install_mod.component_fix_next(name, item, project=Path(td))
                self.assertIsNotNone(result)
                self.assertNotIn("install one-liner", result)
        finally:
            shutil.rmtree(td, ignore_errors=True)

class TestIssue481Req6Req7NoAgentInstallSucceedsWithNoAgentNextSteps(unittest.TestCase):
    def test_481_req6_req7_no_agent_install_succeeds_with_no_agent_next_steps(self):
        bootstrap = _load("ce_bootstrap_481", installer_entry(ROOT, "bootstrap.py"))

        td = tempfile.mkdtemp()
        try:
            project = Path(td)

            stderr_capture = io.StringIO()
            stdout_capture = io.StringIO()

            class _Tty(io.StringIO):
                def isatty(self):
                    return True

            clean_env = {k: v for k, v in os.environ.items() if k not in {"CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CI"}}

            with mock.patch.object(bootstrap, "detect_install_hosts", return_value=[]), \
                 mock.patch.object(bootstrap, "resolve_version_pin", return_value=None), \
                 mock.patch.object(bootstrap, "install_latest", return_value={"status": "installed", "root": ".chaos-engine", "commit": "a" * 40}), \
                 mock.patch.dict(os.environ, clean_env, clear=True):

                with mock.patch.object(bootstrap.sys, "stderr", stderr_capture), \
                     mock.patch.object(bootstrap.sys, "stdout", _Tty()), \
                     mock.patch.object(bootstrap.sys, "argv", ["bootstrap.py", "--project", str(project), "--repository", "test/repo"]):
                    exit_code = bootstrap.main()

                stderr_text = stderr_capture.getvalue()
                self.assertEqual(0, exit_code)
                self.assertIn("No supported AI agent was detected", stderr_text)
                self.assertIn("doctor --project .", stderr_text)
        finally:
            shutil.rmtree(td, ignore_errors=True)

if __name__ == "__main__":
    unittest.main()

class TestIssue524WslDetectionAndLongPathsEnabled(unittest.TestCase):
    def test_wsl_mnt_path_triggers_cache_hint(self):
        corners = _load("ce_corners_524", runtime_root(ROOT) / "installer_ux" / "corners.py")
        self.assertTrue(corners.is_wsl_mnt_path("/mnt/c/repo"))
        self.assertTrue(corners.is_wsl_mnt_path("/mnt/z/project"))
        self.assertFalse(corners.is_wsl_mnt_path("/home/user/repo"))
        self.assertFalse(corners.is_wsl_mnt_path("/tmp/repo"))

    def test_long_paths_enabled_message_returns_fix_hint(self):
        corners = _load("ce_corners_524", runtime_root(ROOT) / "installer_ux" / "corners.py")
        msg = corners.long_paths_enabled_message()
        self.assertIn("LongPathsEnabled", msg)
        self.assertIn("fix-next", msg)
        self.assertIn("Value 1", msg)

class TestIssue524FirstRunCardStructure(unittest.TestCase):
    def test_first_run_card_contains_hosts_preview_and_next(self):
        """Verify the first-run card has three parts: hosts, preview, next."""
        shell = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("_ce_first_run_card", shell)
        self.assertIn("Host", shell)
        self.assertIn("Preview", shell)
        self.assertIn("Next", shell)

    def test_failure_includes_code_line(self):
        """Verify the installer prints [CODE] line on failure."""
        shell = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("[CODE]", shell)
        self.assertIn("chaosengine install --hosts", shell)

    def test_install_ps1_long_paths_check_exists(self):
        """Verify install.ps1 contains LongPathsEnabled registry check."""
        ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("LongPathsEnabled", ps1)

_INSTALLER_HOST_FILES = (".claude/settings.json", ".codex/hooks.json", ".grok/hooks/lifecycle.json", )
_HEAL_HANDOFF_ONLY = ("Complete the agent heal using .chaos-engine-state/heal-handoff.md, " "then rerun doctor. Do not rerun the install one-liner.")

def _oversized_instruction(lines: int = 201) -> str:
    return "\n".join("x" for _ in range(lines)) + "\n"

class TestIssue547DoctorDoesNotRecoverOnInstallerBudgetWarnings(unittest.TestCase):
    def test_installer_host_ic08_and_absent_stores_are_not_recovery_required(self):
        install = _load("ce_install_547_advisory", installer_entry(ROOT, "install.py"))
        mode = _load("ce_instruction_mode_547", runtime_root(ROOT) / "instruction_mode.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            for relative in _INSTALLER_HOST_FILES:
                path = project / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(_oversized_instruction(), encoding="utf-8")
            (project / "CLAUDE.md").write_text(_oversized_instruction(), encoding="utf-8")
            owned = {item["path"]: item for item in mode.conflicts(project) if item["id"] == "IC-08" and item["path"] in _INSTALLER_HOST_FILES}
            self.assertEqual(set(_INSTALLER_HOST_FILES), set(owned))
            for item in owned.values():
                self.assertNotEqual("Shorten the file.", item["fix"])
                self.assertNotIn("Shorten the file.", item["fix"])
            claude = next(item for item in mode.conflicts(project) if item["id"] == "IC-08" and item["path"] == "CLAUDE.md")
            self.assertEqual("Shorten the file.", claude["fix"])

            base = {
                "status": "recovery-required",
                "commit": "a" * 40,
                "components": {
                    "plugins": {"status": "healthy", "taskImpact": "required"},
                    "tools": {"status": "healthy", "taskImpact": "required"},
                    "graphify": {"status": "absent", "taskImpact": "required-when-indexed"},
                    "memory": {"status": "absent", "taskImpact": "advisory"},
                    "mempalace": {"status": "absent", "taskImpact": "advisory"},
                },
                "hosts": {"status": "healthy"},
            }
            install.reconcile_doctor_overall_status(base)
            self.assertEqual("healthy", base["status"])
            for name in ("graphify", "memory", "mempalace"):
                self.assertNotEqual("recovery-required", base["components"][name]["status"])
            args = install.parser().parse_args(["doctor", "--project", str(project)])
            with mock.patch.dict("os.environ", {"CHAOS_ENGINE_USER_DIR": str(project / ".ce-user")}), \
                 mock.patch.object(install, "_doctor_result", return_value=base):
                result = install._command_result(args, [])
            self.assertEqual("healthy", result["status"])
            self.assertEqual("warn", result["instructions_merge"]["status"])
            stdout = io.StringIO()
            with mock.patch.object(sys, "stdout", stdout):
                install._emit_result(args, result)
            text = stdout.getvalue()
            self.assertNotIn("ChaosEngine doctor: recovery-required", text)
            self.assertIn("ChaosEngine doctor: healthy", text)
            for relative in _INSTALLER_HOST_FILES:
                self.assertIn(f"IC-08 {relative}:", text)
                self.assertNotIn(f"IC-08 {relative}: Context budget -> Shorten the file.", text)
            self.assertIn("[warning] graphify — absent (required-when-indexed)", text)
            self.assertIn("[warning] memory — absent (advisory)", text)
            self.assertIn("[warning] mempalace — absent (advisory)", text)
            self.assertNotIn("[error] graphify", text)
            self.assertNotIn("[error] memory", text)
            self.assertNotIn("[error] mempalace", text)

    def test_plugins_absent_prints_repair_without_missing_heal_handoff(self):
        install = _load("ce_install_547_plugins", installer_entry(ROOT, "install.py"))
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            self.assertFalse((project / ".chaos-engine-state" / "heal-handoff.md").exists())
            document = {
                "status": "healthy",
                "kind": "doctor",
                "commit": "b" * 40,
                "components": {
                    "plugins": {"status": "absent", "taskImpact": "required", "fixNext": _HEAL_HANDOFF_ONLY, },
                    "tools": {"status": "healthy", "taskImpact": "required"},
                    "graphify": {"status": "absent", "taskImpact": "required-when-indexed"},
                    "memory": {"status": "absent", "taskImpact": "advisory"},
                    "mempalace": {"status": "absent", "taskImpact": "advisory"},
                },
            }
            rendered = install.format_health_report(document)
            self.assertIn("ChaosEngine doctor: recovery-required", rendered)
            self.assertIn("[error] plugins — absent", rendered)
            self.assertIn("repair --project . --component plugins", rendered)
            self.assertNotIn("heal-handoff.md", rendered)
            plugins_fix = install.component_fix_next("plugins", document["components"]["plugins"], project=project)
            self.assertIn("repair --project . --component plugins", plugins_fix)
            self.assertNotIn("heal-handoff.md", plugins_fix)

    def test_tools_absent_stays_error_unless_skip_and_repair_ignores_missing_handoff(self):
        install = _load("ce_install_547_tools", installer_entry(ROOT, "install.py"))
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            absent = {
                "status": "healthy",
                "kind": "doctor",
                "commit": "c" * 40,
                "components": {
                    "plugins": {"status": "healthy", "taskImpact": "required"},
                    "tools": {"status": "absent", "taskImpact": "required", "fixNext": _HEAL_HANDOFF_ONLY, },
                    "memory": {"status": "absent", "taskImpact": "advisory"},
                },
            }
            rendered = install.format_health_report(absent)
            self.assertIn("ChaosEngine doctor: recovery-required", rendered)
            self.assertIn("[error] tools — absent", rendered)
            self.assertIn("repair --project . --component tools", rendered)
            self.assertNotIn("heal-handoff.md", rendered)
            tools_fix = install.component_fix_next("tools", absent["components"]["tools"], project=project)
            self.assertIn("--component tools", tools_fix)
            self.assertNotIn("heal-handoff.md", tools_fix)

            skipped = {
                "status": "recovery-required",
                "commit": "d" * 40,
                "components": {
                    "plugins": {"status": "healthy", "taskImpact": "required"},
                    "tools": {"status": "absent", "taskImpact": "optional", "intentionalSkip": True, },
                    "graphify": {"status": "absent", "taskImpact": "advisory", "intentionalSkip": True},
                    "memory": {"status": "absent", "taskImpact": "advisory", "intentionalSkip": True},
                    "mempalace": {"status": "absent", "taskImpact": "advisory", "intentionalSkip": True},
                },
                "hosts": {"status": "healthy"},
            }
            install.reconcile_doctor_overall_status(skipped)
            self.assertEqual("healthy", skipped["status"])
            self.assertNotIn("ChaosEngine doctor: recovery-required", install.format_health_report(skipped), )

    def test_memory_cli_miss_on_absent_runtime_is_not_recovery_required(self):
        install = _load("ce_install_547_memory", installer_entry(ROOT, "install.py"))
        self.assertTrue(install.memory_cli_miss_is_absent_store("absent", {"status": "recovery-required", "code": "memory-status-exit"}, ))
        self.assertFalse(install.memory_cli_miss_is_absent_store("healthy", {"status": "recovery-required", "code": "memory-status-exit"}, ))
        self.assertFalse(install.memory_cli_miss_is_absent_store("absent", {"status": "recovery-required", "code": "memory-check-invalid-store"}, ))
