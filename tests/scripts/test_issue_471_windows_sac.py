"""Issue #471: Windows Smart App Control installer contract (R1-R8)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
import unittest.mock as mock
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry, manifest_path, runtime_root  # noqa: E402
CONTROLLER = runtime_root(ROOT) / "dependencies.py"
BOOTSTRAP = installer_entry(ROOT, "bootstrap.py")
SPECIFICATION = manifest_path(ROOT, "dependencies.json")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_controller():
    return _load(CONTROLLER, "ce_issue_471_dependencies")


def load_bootstrap():
    return _load(BOOTSTRAP, "ce_issue_471_bootstrap")


def healthy(name: str = "1.0") -> dict[str, object]:
    return {"healthy": True, "status": "healthy", "version": name, "detail": "passed"}


def app_control_error(module):
    component = {
        "status": "broken",
        "detail": "exit-4551",
        "exitCode": 4551,
        "executable": r"C:\\Users\\operator\\AppData\\Roaming\\uv\\tools\\graphifyy\\Scripts\\graphify.exe",
        "classification": "code-integrity-blocked",
        "stderrTail": "Application Control policy has blocked this file",
        "argv": ["graphify.exe", "--version"],
    }
    return module.DependencyVerificationError(
        "dependency verification failed: graphify: broken "
        "(exit-4551, App Control block) at C:\\graphify.exe",
        unhealthy=("graphify",),
        components={"graphify": component},
        code="CE-OS-APP-CONTROL-BLOCKED",
        fix_next="install signed python.org CPython 3.14",
    )


class ProbeEvidenceTest(unittest.TestCase):
    """R1: probe failures keep bounded, redacted evidence."""

    def setUp(self):
        self.module = load_controller()
        self.specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))
        self.contract = self.specification["dependencies"]["graphify"]

    def test_failed_probe_records_exit_argv_executable_and_redacted_tail(self):
        secret = "ghp_" + "Z" * 20
        stdout = f"home {Path.home()} token={secret}"
        stderr = "Application Control policy has blocked this file"
        calls = []

        def runner(command, **kwargs):
            calls.append((list(command), kwargs))
            return SimpleNamespace(returncode=4551, stdout=stdout, stderr=stderr)

        result = self.module.probe_account_dependency("graphify", "/opt/tools/graphify", self.contract, runner=runner)
        self.assertFalse(result["healthy"])
        self.assertEqual(4551, result["exitCode"])
        self.assertEqual("/opt/tools/graphify", result["executable"])
        self.assertEqual(["/opt/tools/graphify", "--version"], result["argv"])
        self.assertEqual("code-integrity-blocked", result["classification"])
        self.assertEqual("CE-OS-APP-CONTROL-BLOCKED", result["code"])
        self.assertIn("stderrTail", result)
        self.assertNotIn(str(Path.home()), result["stderrTail"])
        self.assertNotIn(secret, result["stderrTail"])
        self.assertEqual(30.0, calls[0][1]["timeout"])

    def test_oserror_keeps_none_exit_code_winerror_and_classification(self):
        def runner(*_args, **_kwargs):
            error = OSError(22, "blocked")
            error.winerror = 4551
            raise error

        result = self.module.probe_account_dependency("graphify", "/opt/tools/graphify", self.contract, runner=runner)
        self.assertIsNone(result["exitCode"])
        self.assertEqual(4551, result["winError"])
        self.assertEqual("code-integrity-blocked", result["classification"])
        self.assertEqual("CE-OS-APP-CONTROL-BLOCKED", result["code"])

    def test_stderr_tail_is_bounded_to_at_least_two_kilobytes(self):
        def runner(*_args, **_kwargs):
            return SimpleNamespace(returncode=1, stdout="", stderr=("x" * 5000) + "TAIL-MARKER")

        result = self.module.probe_account_dependency("graphify", "/opt/tools/graphify", self.contract, runner=runner)
        tail = result["stderrTail"]
        self.assertGreaterEqual(len(tail), 2048)
        self.assertLessEqual(len(tail), 4096)
        self.assertTrue(tail.endswith("TAIL-MARKER"))


class DependencyVerificationErrorTest(unittest.TestCase):
    """R2: typed failure names every unhealthy component and its evidence."""

    def test_install_raises_typed_error_with_components_and_prefix(self):
        module = load_controller()
        specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))
        names = ("uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7")
        local = {name: healthy() for name in names}
        local["graphify"] = {
            "healthy": False,
            "status": "broken",
            "version": None,
            "detail": "exit-4551",
            "exitCode": 4551,
            "executable": "C:\\tools\\graphify.exe",
            "classification": "code-integrity-blocked",
            "stderrTail": "Application Control policy has blocked",
            "argv": ["C:\\tools\\graphify.exe", "--version"],
        }
        commands = {"uv": "/tools/uv", "npm": "/tools/npm"}
        actions = {name: {"action": "reused"} for name in names}
        with _TD() as temporary:
            project = Path(temporary)
            with mock.patch.object(
                module,
                "discover_account_commands",
                side_effect=lambda *_a, **_k: ({name: dict(record) for name, record in local.items()}, dict(commands)),
            ), mock.patch.object(module, "resolve_account_actions", return_value=actions), \
                    mock.patch.object(module, "_resolve_account_python", return_value=(None, None, "")), \
                    mock.patch.object(module, "account_tool_plan", return_value={}), \
                    mock.patch.object(module, "_run_account_mempalace_setup"):
                with self.assertRaises(module.DependencyVerificationError) as raised:
                    module.install_account_dependencies(project, specification, runner=lambda *_a, **_k: None, allow_root=True)
        error = raised.exception
        self.assertEqual(("graphify",), error.unhealthy)
        self.assertEqual("CE-OS-APP-CONTROL-BLOCKED", error.code)
        self.assertEqual(4551, error.components["graphify"]["exitCode"])
        self.assertEqual("C:\\tools\\graphify.exe", error.components["graphify"]["executable"])
        self.assertIn("dependency verification failed:", str(error))
        self.assertIn("graphify: broken", str(error))
        self.assertIn("exit-4551", str(error))
        self.assertIn("App Control block", str(error))
        self.assertIn("C:\\tools\\graphify.exe", str(error))

    def test_issue_fields_never_fall_back_to_not_reported(self):
        module = load_controller()
        bootstrap = load_bootstrap()
        error = app_control_error(module)
        fields = bootstrap.installer_issue_fields("CE-OS-APP-CONTROL-BLOCKED", error, None, None, "status", "doctor")
        self.assertEqual("graphify", fields["unhealthy"])
        self.assertIn("exitCode=4551", fields["doctor_details"])
        self.assertIn("graphify.exe", fields["doctor_details"])
        self.assertIn("code-integrity-blocked", fields["doctor_details"])


class AppControlClassificationTest(unittest.TestCase):
    """R3: classify OS code-integrity blocks and stop the repair loop."""

    def setUp(self):
        self.module = load_controller()

    def test_exit_codes_and_messages_classify(self):
        cases = (
            (4551, ""),
            (1260, ""),
            (1, "Application Control policy has blocked this file"),
            (1, "os error 4551"),
            (1, "ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION"),
            (1, "ERROR_ACCESS_DISABLED_BY_POLICY"),
            (1, "failed to spawn Python child process"),
        )
        for exit_code, text in cases:
            with self.subTest(exit_code=exit_code, text=text):
                self.assertEqual("code-integrity-blocked", self.module.classify_probe_failure(exit_code, text))
        self.assertIsNone(self.module.classify_probe_failure(1, "ordinary failure"))
        self.assertIsNone(self.module.classify_probe_failure(0, ""))

    def test_winerror_and_injected_error_message_classify(self):
        error = OSError("blocked")
        error.winerror = 1260
        self.assertEqual("code-integrity-blocked", self.module.classify_probe_failure(None, "", error=error))
        class Boom(Exception):
            def __str__(self):
                return "os error 4551"
        self.assertEqual("code-integrity-blocked", self.module.classify_probe_failure(None, "", error=Boom()))

    def test_windows_app_control_registry_probe_is_safe(self):
        self.assertFalse(self.module.windows_app_control_enforced(platform_name="linux"))
        self.assertTrue(self.module.windows_app_control_enforced(platform_name="win32", reg_reader=lambda _path, _value: 1))
        self.assertFalse(self.module.windows_app_control_enforced(platform_name="win32", reg_reader=lambda _path, _value: 0))
        self.assertTrue(self.module.windows_app_control_enforced(platform_name="windows", reg_reader=lambda _root, _path, _value: "1"))

        def missing(*_args):
            raise FileNotFoundError("no key")

        self.assertFalse(self.module.windows_app_control_enforced(platform_name="win32", reg_reader=missing))

    def test_bootstrap_classification_and_fix_next(self):
        bootstrap = load_bootstrap()
        error = app_control_error(load_controller())
        self.assertEqual("CE-OS-APP-CONTROL-BLOCKED", bootstrap.classify_install_error(error))
        fix = bootstrap.next_fix_hint("CE-OS-APP-CONTROL-BLOCKED", error, "py -3 .chaos-engine/install.py")
        self.assertIn("signed python.org CPython 3.14", fix)
        self.assertIn("UV_PYTHON_PREFERENCE=only-system", fix)
        self.assertNotIn("repair --component", fix)

    def test_agent_prompt_stops_repair_loop_for_app_control(self):
        bootstrap = load_bootstrap()
        prompt = bootstrap.heal_handoff_prompt("py -3 .chaos-engine/install.py doctor --project . --json", "https://github.com/owner/repo/issues/99", app_control_blocked=True)
        self.assertIn("Smart App Control", prompt)
        self.assertIn("signed python.org CPython 3.14", prompt)
        self.assertIn("UV_PYTHON_PREFERENCE=only-system", prompt)
        self.assertNotIn("repair --component", prompt)
        normal = bootstrap.heal_handoff_prompt("py -3 .chaos-engine/install.py doctor --project . --json", "https://github.com/owner/repo/issues/99")
        self.assertIn("--component <name>", normal)

    def test_evidence_reaches_install_trace_doctor_and_failure_report(self):
        module = load_controller()
        bootstrap = load_bootstrap()
        error = app_control_error(module)
        result = bootstrap.failed_install_result(error)
        self.assertEqual(result["error"], "CE-OS-APP-CONTROL-BLOCKED")
        self.assertEqual(["graphify"], result["unhealthy"])
        self.assertEqual(4551, result["components"]["graphify"]["exitCode"])
        with _TD() as temporary:
            project = Path(temporary)
            bootstrap.write_install_trace(project, result, [])
            trace = json.loads((project / ".chaos-engine-state" / "install-trace.json").read_text(encoding="utf-8"))
            self.assertEqual(4551, trace["result"]["components"]["graphify"]["exitCode"])
            bootstrap.write_failure_artifacts(project, None, error)
            doctor = json.loads((project / ".chaos-engine-state" / "doctor-failure.json").read_text(encoding="utf-8"))
            self.assertEqual("code-integrity-blocked", doctor["components"]["graphify"]["classification"])
            with mock.patch.object(bootstrap.sys, "stderr", new_callable=lambda: __import__("io").StringIO()):
                bootstrap.emit_install_failure("CE-OS-APP-CONTROL-BLOCKED", error, "owner/repo", project=project)
            report = (project / ".chaos-engine-state" / "failure-report.txt").read_text(encoding="utf-8")
            self.assertIn("exitCode=4551", report)
            self.assertIn("App Control block", report)


class SignedInterpreterTest(unittest.TestCase):
    """R4/R5: prefer a signed system interpreter and honour the preference."""

    def setUp(self):
        self.module = load_controller()
        self.specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))

    def _script(self, directory: Path, version: str) -> tuple[Path, list[str]]:
        helper = directory / f"python_{version.replace('.', '_')}.py"
        helper.write_text(f"print({version!r})\nprint({str(helper)!r})\n", encoding="utf-8")
        return helper, [sys.executable, str(helper)]

    def test_find_signed_system_python_checks_version_and_signature(self):
        module = self.module
        with _TD() as temporary:
            root = Path(temporary)
            good, good_argv = self._script(root, "3.14.7")
            self.assertEqual(str(good), module.find_signed_system_python("3.14", candidates=[good_argv], signature_checker=lambda _path: {"Status": "Valid"}), )
            self.assertIsNone(module.find_signed_system_python("3.14", candidates=[good_argv], signature_checker=lambda _path: "NotSigned"))
            _wrong, wrong_argv = self._script(root, "3.12.9")
            self.assertIsNone(module.find_signed_system_python("3.14", candidates=[wrong_argv], signature_checker=lambda _path: "Valid"))
        self.assertIsNone(module.find_signed_system_python("3.14", candidates=[]))

    def test_sac_without_signed_python_fails_fast_with_code(self):
        module = self.module
        with mock.patch.object(module, "windows_app_control_enforced", return_value=True), \
                mock.patch.object(module, "find_signed_system_python", return_value=None):
            with self.assertRaises(module.DependencyVerificationError) as raised:
                module._resolve_account_python(self.specification, system="windows")
        self.assertEqual("CE-OS-APP-CONTROL-BLOCKED", raised.exception.code)
        self.assertEqual(("python",), raised.exception.unhealthy)
        self.assertIn("signed python.org CPython", str(raised.exception))

    def test_signed_python_is_used_for_uv_tool_install(self):
        module = self.module
        with mock.patch.object(module, "windows_app_control_enforced", return_value=True), \
                mock.patch.object(module, "find_signed_system_python", return_value=r"C:\Python314\python.exe") as signed:
            executable, status, preference = module._resolve_account_python(self.specification, system="windows")
        signed.assert_called_once_with("3.14")
        self.assertEqual(r"C:\Python314\python.exe", executable)
        self.assertEqual("Valid", status)
        self.assertEqual("system", preference)
        plan = module.account_tool_plan(
            Path("."),
            self.specification,
            actions={"mempalace": "installed", "graphify": "installed"},
            executables={"uv": "/tools/uv", "npm": "/tools/npm"},
            resolved_versions={"python": "3.14.7"},
            python_executable=executable,
            python_preference=preference,
        )
        for name in ("mempalace", "graphify"):
            command = plan[name][0]
            self.assertEqual(executable, command[command.index("--python") + 1])
            self.assertEqual("system", command[command.index("--python-preference") + 1])
            self.assertNotIn("--managed-python", command)

    def test_account_receipt_records_python_choice(self):
        module = self.module
        with _TD() as temporary:
            receipt = module.write_account_receipt(Path(temporary), {"python": healthy("3.14.7")}, {"python3": "/opt/python3"}, python_executable="/opt/python3", python_signature_status="Valid")
        self.assertEqual("/opt/python3", receipt["pythonExecutable"])
        self.assertEqual("Valid", receipt["pythonSignatureStatus"])

    def test_only_system_preference_resolves_a_system_path(self):
        module = self.module
        with mock.patch.dict(os.environ, {"UV_PYTHON_PREFERENCE": "only-system"}), \
                mock.patch.object(module, "windows_app_control_enforced", return_value=False), \
                mock.patch.object(module, "_find_system_python_path", return_value="/usr/bin/python3.14"):
            executable, status, preference = module._resolve_account_python(self.specification, system="linux")
        self.assertEqual("/usr/bin/python3.14", executable)
        self.assertEqual("not-applicable", status)
        self.assertEqual("system", preference)

    def test_repair_graphify_reuses_the_interpreter_choice(self):
        module = self.module
        specification = self.specification
        probed = [{"healthy": True, "extraImport": False, "detail": "extra-import-failed"}, {"healthy": True, "extraImport": True, "detail": "passed"}, ]
        with _TD() as temporary:
            project = Path(temporary)
            with mock.patch.object(module, "probe_account_dependency", side_effect=probed), \
                    mock.patch.object(module, "_locate_repair_command", side_effect=lambda _p, name, _w, _s: {"graphify": "/tools/graphify", "uv": "/tools/uv", "npm": "/tools/npm", }.get(name)), \
                    mock.patch.object(module, "_graphify_tool_python", return_value=None), \
                    mock.patch.object(module, "_resolve_account_python", return_value=("/system/python", "Valid", "system")) as resolve, \
                    mock.patch.object(module, "account_tool_plan", return_value={}) as plan:
                status = module.repair_graphify_extra_if_present(project, specification, runner=lambda *_a, **_k: None)
        self.assertEqual("repaired", status)
        resolve.assert_called_once_with(specification)
        self.assertEqual("/system/python", plan.call_args.kwargs["python_executable"])
        self.assertEqual("system", plan.call_args.kwargs["python_preference"])


class OptOutTest(unittest.TestCase):
    """R6: opt-outs bypass provisioning and verification."""

    def test_disabled_tools_are_not_planned_verified_or_setup(self):
        module = load_controller()
        specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))
        names = ("uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7")
        local = {name: healthy() for name in names}
        local["graphify"] = {"healthy": False, "status": "broken", "detail": "exit-4551"}
        local["mempalace"] = {"healthy": False, "status": "broken", "detail": "exit-4551"}
        commands = {"uv": "/tools/uv", "npm": "/tools/npm", "graphify": "/tools/graphify"}
        actions = {name: {"action": "reused"} for name in names}
        with _TD() as temporary:
            project = Path(temporary) / "project with spaces"
            project.mkdir()
            with mock.patch.object(
                module,
                "discover_account_commands",
                side_effect=lambda *_a, **_k: ({name: dict(record) for name, record in local.items()}, dict(commands)),
            ), mock.patch.object(module, "resolve_account_actions", return_value=actions), \
                    mock.patch.object(module, "_resolve_account_python", return_value=(None, None, "")), \
                    mock.patch.object(module, "account_tool_plan", return_value={}) as plan, \
                    mock.patch.object(module, "_run_account_mempalace_setup") as setup, \
                    mock.patch.object(module, "write_account_receipt", return_value={"ok": True}) as receipt:
                result = module.install_account_dependencies(project, specification, runner=lambda *_a, **_k: None, allow_root=True, disabled_components=("graphify", "mempalace"))
        self.assertEqual({"ok": True}, result)
        planned_actions = plan.call_args.kwargs["actions"]
        self.assertNotIn("graphify", planned_actions)
        self.assertNotIn("mempalace", planned_actions)
        setup.assert_called_once()
        setup_commands = setup.call_args.args[1]
        self.assertNotIn("mempalace", setup_commands)
        self.assertNotIn("graphify", setup_commands)
        receipt_components = receipt.call_args.args[1]
        self.assertNotIn("graphify", receipt_components)
        self.assertNotIn("mempalace", receipt_components)

    def test_mempalace_only_disabled_still_runs_graphify_setup(self):
        module = load_controller()
        specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))
        names = ("uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7")
        local = {name: healthy() for name in names}
        commands = {"uv": "/tools/uv", "npm": "/tools/npm", "mempalace": "/tools/mempalace", "mempalace-mcp": "/tools/mempalace-mcp", "graphify": "/tools/graphify", "memory": "/tools/memory", "memory-mcp": "/tools/memory-mcp", }
        actions = {name: {"action": "reused"} for name in names}
        seen_plans = []

        def fake_plan(project, cmds):
            seen_plans.append(dict(cmds))
            return [["/tools/graphify", "extract", ".", "--code-only"]] if "graphify" in cmds else []

        with _TD() as temporary:
            project = Path(temporary)
            with mock.patch.object(
                module,
                "discover_account_commands",
                side_effect=lambda *_a, **_k: ({name: dict(record) for name, record in local.items()}, dict(commands)),
            ), mock.patch.object(module, "resolve_account_actions", return_value=actions), \
                    mock.patch.object(module, "_resolve_account_python", return_value=(None, None, "")), \
                    mock.patch.object(module, "account_tool_plan", return_value={}), \
                    mock.patch.object(module, "project_setup_plan", side_effect=fake_plan), \
                    mock.patch.object(module, "_run_project_setup_command") as run_cmd, \
                    mock.patch.object(module, "write_account_receipt", return_value={"ok": True}):
                module.install_account_dependencies(project, specification, runner=lambda *_a, **_k: None, allow_root=True, disabled_components=("mempalace",))
        self.assertEqual(1, len(seen_plans))
        self.assertNotIn("mempalace", seen_plans[0])
        self.assertIn("graphify", seen_plans[0])
        self.assertIn("memory", seen_plans[0])
        run_cmd.assert_called_once()
        self.assertEqual(["/tools/graphify", "extract", ".", "--code-only"], run_cmd.call_args.args[0])

    def test_account_tool_plan_skips_disabled_tools(self):
        module = load_controller()
        specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))
        plan = module.account_tool_plan(
            Path("."),
            specification,
            actions={"mempalace": "installed", "graphify": "installed", "memory": "installed", "context7": "installed", },
            executables={"uv": "/tools/uv", "npm": "/tools/npm"},
            resolved_versions={"python": "3.11.9"},
            disabled_components=("graphify", "mempalace"),
        )
        self.assertEqual([], plan["graphify"])
        self.assertEqual([], plan["mempalace"])
        self.assertTrue(plan["memory"])
        self.assertTrue(plan["context7"])

    def test_disabled_components_skip_missing_verification(self):
        module = load_controller()
        specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))
        names = ("uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7")
        local = {name: healthy() for name in names}
        local["graphify"] = {"healthy": False, "status": "broken"}
        commands = {"uv": "/tools/uv", "npm": "/tools/npm"}
        actions = {name: {"action": "reused"} for name in names}
        with _TD() as temporary:
            project = Path(temporary)
            with mock.patch.object(
                module,
                "discover_account_commands",
                side_effect=lambda *_a, **_k: ({name: dict(record) for name, record in local.items()}, dict(commands)),
            ), mock.patch.object(module, "resolve_account_actions", return_value=actions), \
                    mock.patch.object(module, "_resolve_account_python", return_value=(None, None, "")), \
                    mock.patch.object(module, "account_tool_plan", return_value={}), \
                    mock.patch.object(module, "_run_account_mempalace_setup"), \
                    mock.patch.object(module, "write_account_receipt", return_value={"ok": True}):
                module.install_account_dependencies(project, specification, runner=lambda *_a, **_k: None, allow_root=True, disabled_components=("graphify",))


class CiAndDocsTest(unittest.TestCase):
    """R7: CI runs the regression and the manual SAC VM check is documented."""

    def test_windows_workflow_runs_the_new_regression(self):
        workflow = (ROOT / ".github/workflows/install-windows.yml").read_text(encoding="utf-8")
        self.assertIn("tests/scripts/test_issue_471_windows_sac.py", workflow)

    def test_troubleshooting_documents_manual_sac_vm_check(self):
        guide = (ROOT / "docs/guides/troubleshooting.md").read_text(encoding="utf-8")
        self.assertIn("Smart App Control", guide)
        self.assertIn("windows-latest", guide)
        self.assertIn("manual", guide.casefold())
        self.assertIn("CE-OS-APP-CONTROL-BLOCKED", guide)


class ProbeTimeoutTest(unittest.TestCase):
    """R8: bounded configurable timeout with a single retry."""

    def setUp(self):
        self.module = load_controller()
        self.specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))
        self.contract = self.specification["dependencies"]["graphify"]

    def test_timeout_env_and_kwarg_are_bounded(self):
        seen = []

        def runner(_command, **kwargs):
            seen.append(kwargs["timeout"])
            return SimpleNamespace(returncode=0, stdout="graphify 1.0", stderr="")

        with mock.patch.object(self.module, "_probe_graphify_extra_import", return_value=None):
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS": "1.5"}):
                self.module.probe_account_dependency("graphify", "/opt/graphify", self.contract, runner=runner)
            self.assertEqual(1.5, seen[-1])
            for invalid in ("0", "-4", "not-a-number", "nan", "inf"):
                with self.subTest(invalid=invalid), mock.patch.dict(os.environ, {"CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS": invalid}):
                    self.module.probe_account_dependency("graphify", "/opt/graphify", self.contract, runner=runner)
                    self.assertEqual(30.0, seen[-1])
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_PROBE_TIMEOUT_SECONDS": "99"}):
                self.module.probe_account_dependency("graphify", "/opt/graphify", self.contract, runner=runner, timeout=2)
            self.assertEqual(2.0, seen[-1])

    def test_timeout_retries_once_and_records_recovery(self):
        calls = []

        def runner(*_args, **_kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise subprocess.TimeoutExpired(["graphify", "--version"], 30)
            return SimpleNamespace(returncode=0, stdout="graphify 1.0.0", stderr="")

        with mock.patch.object(self.module, "_probe_graphify_extra_import", return_value=None):
            result = self.module.probe_account_dependency("graphify", "/opt/graphify", self.contract, runner=runner)
        self.assertEqual(2, len(calls))
        self.assertTrue(result["healthy"])
        self.assertTrue(result["retriedOnTimeout"])

    def test_two_timeouts_report_timeout_not_exit_code(self):
        calls = []

        def runner(*_args, **_kwargs):
            calls.append(1)
            raise subprocess.TimeoutExpired(["graphify", "--version"], 30)

        result = self.module.probe_account_dependency("graphify", "/opt/graphify", self.contract, runner=runner)
        self.assertEqual(2, len(calls))
        self.assertFalse(result["healthy"])
        self.assertEqual("timeout", result["detail"])
        self.assertIsNone(result["exitCode"])
        self.assertTrue(result["retriedOnTimeout"])


    def test_r4_signed_python_accepts_path_objects_and_windows_backslashes(self):
        deps = load_controller()
        path_obj = Path("C:/Program Files/Python314/python.exe")
        self.assertEqual([str(path_obj)], deps._python_candidate_argv(path_obj))
        win_str = r"C:\Program Files\Python314\python.exe"
        self.assertEqual([win_str], deps._python_candidate_argv(win_str))

    def test_r1_probe_redacts_home_paths_and_tokens_in_evidence(self):
        deps = load_controller()
        fake_tok = "ghp_" + "A" * 36
        fake_jwt = "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxIn0." + "sig12345"
        raw = f"C:\\Users\\alice\\AppData\\Roaming\\uv\\tools\\graphifyy\\Scripts\\graphify.exe token={fake_tok} {fake_jwt} https://bob:pass123@example.internal/repo"
        redacted = deps._redact_probe_text(raw)
        self.assertNotIn("alice", redacted)
        self.assertNotIn(fake_tok, redacted)
        self.assertNotIn(fake_jwt, redacted)
        self.assertNotIn("pass123", redacted)
        self.assertIn("<home>", redacted)
        self.assertIn("<redacted>", redacted)

    def test_r7_hosts_allow_missing_mempalace_mcp_only_when_mempalace_disabled(self):
        hosts = _load(runtime_root(ROOT) / "hosts.py", "hosts_471_r7")
        with _TD() as tmp:
            project = Path(tmp)
            commands = {"memory-mcp": "/opt/bin/memory-mcp"}
            # Default (mempalace enabled): missing mempalace-mcp still fails closed.
            with self.assertRaisesRegex(ValueError, "account MCP executable receipt is incomplete"):
                hosts.json_content(None, account_commands=commands, with_mcp=False, project=project)
            with self.assertRaisesRegex(ValueError, "account MCP executable receipt is incomplete"):
                hosts.codex_content(None, account_commands=commands, with_mcp=False, project=project)
            # Opted out via bundle-options.json: missing mempalace-mcp succeeds.
            state = project / ".chaos-engine-state"
            state.mkdir(parents=True)
            (state / "bundle-options.json").write_text(json.dumps({"enabled": {"mempalace": False}}), encoding="utf-8")
            self.assertIsInstance(hosts.json_content(None, account_commands=commands, with_mcp=False, project=project), bytes)
            self.assertIsInstance(hosts.codex_content(None, account_commands=commands, with_mcp=False, project=project), bytes)
            # Missing memory-mcp STILL fails closed even with mempalace disabled.
            with self.assertRaisesRegex(ValueError, "account MCP executable receipt is incomplete"):
                hosts.json_content(None, account_commands={}, with_mcp=False, project=project)

    def test_r7_hosts_and_repair_omit_disabled_mempalace_and_failing_py_launcher(self):
        deps = load_controller()
        # Finding 4: failing launcher argv `[py.exe, "-3.14"]` must never match "3.14"
        with _TD() as tmp:
            project = Path(tmp)
            fake_py = project / "py.exe"
            fake_py.write_text("", encoding="utf-8")
            self.assertIsNone(deps.find_signed_system_python("3.14", candidates=[[str(fake_py), "-3.14"]], signature_checker=lambda _p: {"Status": "Valid"}))
            # Finding 3: owned_servers(with_mcp=True) and codex_content(with_mcp=True) omit mempalace when disabled
            hosts = _load(runtime_root(ROOT) / "hosts.py", "hosts_471_r7_omit")
            state = project / ".chaos-engine-state"
            state.mkdir(parents=True)
            (state / "bundle-options.json").write_text(json.dumps({"enabled": {"mempalace": False}}), encoding="utf-8")
            commands = {"memory-mcp": "/opt/bin/memory-mcp"}
            servers = hosts.owned_servers(account_commands=commands, with_mcp=True, project=project)
            self.assertIn("chaosengine-memory", servers)
            self.assertNotIn("chaosengine-mempalace", servers)
            codex = hosts.codex_content(None, account_commands=commands, with_mcp=True, project=project).decode("utf-8")
            self.assertIn("chaosengine-memory", codex)
            self.assertNotIn("chaosengine-mempalace", codex)
            # Finding 3: _repair_dependency_component forwards disabled_components from bundle-options.json
            inst = _load(installer_entry(ROOT, "install.py"), "install_471_r7_repair")
            target = project / ".chaos-engine"
            target.mkdir()
            (target / "dependencies.json").write_text("{}", encoding="utf-8")
            (project / ".chaos-engine-dependencies.json").write_text("{}", encoding="utf-8")
            captured = {}
            def fake_install_account(proj, spec, *, runner=None, disabled_components=()):
                captured["disabled"] = disabled_components
            fake_ctrl = SimpleNamespace(load_specification=lambda _p: {}, install_account_dependencies=fake_install_account, dependencies_doctor_status=lambda _p, _s: {"status": "healthy"})
            with mock.patch.object(inst, "load_dependency_controller", return_value=fake_ctrl), \
                    mock.patch.object(inst, "load_specification", create=True, return_value={}):
                res = inst._repair_dependency_component(project, "memory", target, hosts, lambda *_a, **_k: None, "deadbeef", None, None)
            self.assertEqual("repaired", res["status"])
            self.assertEqual(("mempalace",), captured.get("disabled"))

    def test_r1_evidence_and_graphify_extra_redact_home_paths(self):
        deps = load_controller()
        raw_exec = r"C:\Users\alice\AppData\Roaming\uv\tools\graphifyy\Scripts\graphify.exe"
        ev = deps._dependency_component_evidence({"status": "broken", "executable": raw_exec, "argv": [raw_exec, "--version"]})
        self.assertNotIn("alice", ev["executable"])
        self.assertNotIn("alice", ev["argv"][0])
        with _TD() as tmp:
            project = Path(tmp)
            blocked_probe = {
                "healthy": False,
                "status": "broken",
                "detail": "exit-4551",
                "exitCode": 4551,
                "executable": deps._redact_probe_text(raw_exec),
                "classification": "code-integrity-blocked",
                "stderrTail": "",
                "argv": [deps._redact_probe_text(raw_exec), "--version"],
            }
            with mock.patch.object(deps, "_locate_repair_command", return_value=raw_exec), \
                    mock.patch.object(deps, "probe_account_dependency", return_value=blocked_probe):
                with self.assertRaises(deps.DependencyVerificationError) as ctx:
                    deps.repair_graphify_extra_if_present(project, self.specification)
            self.assertNotIn("alice", str(ctx.exception))


class Issue612SacAndPsModulePathTest(unittest.TestCase):
    """Consolidated #612: PowerShell 7 PSModulePath false SAC block & unsigned uv launchers."""

    def setUp(self):
        self.module = load_controller()

    def test_powershell_strips_psmodulepath_and_pwsh_fallback(self):
        m = self.module
        seen = {}
        def run_ps(argv, **kwargs):
            seen["argv"], seen["env"] = argv, kwargs.get("env")
            return subprocess.CompletedProcess(argv, 0, stdout="Valid\n", stderr="")
        with mock.patch.object(m.shutil, "which", side_effect=lambda n: "powershell.exe" if n == "powershell" else None), \
                mock.patch.object(m.subprocess, "run", side_effect=run_ps), \
                mock.patch.dict(os.environ, {"PSModulePath": r"C:\Program Files\PowerShell\7\Modules"}):
            self.assertEqual("Valid", m._authenticode_signature_status(r"C:\Python314\python.exe"))
        self.assertEqual("powershell.exe", seen["argv"][0])
        self.assertFalse(any(k.casefold() == "psmodulepath" for k in seen["env"]))

        calls = []
        def run_fb(argv, **kwargs):
            calls.append((argv[0], kwargs.get("env")))
            if argv[0] == "pwsh.exe":
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="boom")
            return subprocess.CompletedProcess(argv, 0, stdout="Valid\n", stderr="")
        with mock.patch.object(m.shutil, "which", side_effect=lambda n: "pwsh.exe" if n == "pwsh" else ("powershell.exe" if n in {"powershell", "powershell.exe"} else None)), \
                mock.patch.object(m.subprocess, "run", side_effect=run_fb), \
                mock.patch.dict(os.environ, {"PSModulePath": r"C:\ps7"}):
            status, error = m._probe_authenticode_signature(r"C:\Python314\python.exe")
        self.assertEqual(("Valid", None), (status, error))
        self.assertEqual(["pwsh.exe", "powershell.exe"], [c[0] for c in calls])
        self.assertIsNone(calls[0][1])
        self.assertFalse(any(k.casefold() == "psmodulepath" for k in calls[1][1]))

    def test_probe_failure_is_not_unsigned_and_blocks_system_fallback(self):
        m = self.module
        fallback = r"C:\Windows\py.exe"
        def run_err(argv, **_kw):
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Microsoft.PowerShell.Security could not be loaded")
        with mock.patch.object(m.os, "name", "nt"), \
                mock.patch.object(m.shutil, "which", side_effect=lambda n: "pwsh.exe" if n == "pwsh" else None), \
                mock.patch.object(m.subprocess, "run", side_effect=run_err), \
                mock.patch.object(m, "_probe_python_candidate", return_value=(r"C:\Python314\python.exe", "3.14.10")), \
                mock.patch.object(m, "_signed_python_candidates", return_value=[r"C:\Python314\python.exe"]):
            self.assertIsNone(m.find_signed_system_python("3.14"))
            self.assertIn("Microsoft.PowerShell.Security", m._SIGNED_PYTHON_PROBE_ERROR or "")
            for sys_py in (None, fallback):
                with mock.patch.object(m, "windows_app_control_enforced", return_value=True), \
                        mock.patch.object(m, "_find_system_python_path", return_value=sys_py):
                    with self.assertRaises(m.DependencyVerificationError) as raised:
                        m._resolve_account_python({"runtimes": {}}, system="windows")
                self.assertNotEqual("CE-OS-APP-CONTROL-BLOCKED", raised.exception.code)
                self.assertIn("signature check failed to run", str(raised.exception))
                self.assertNotIn("no signed system CPython", str(raised.exception))
                if sys_py:
                    self.assertEqual("signature-probe-failed", raised.exception.components["python"]["classification"])
                    self.assertNotEqual(fallback, raised.exception.components["python"].get("executable"))
                    self.assertNotEqual(m._ADOPTED_SYSTEM_PYTHON, (fallback, "probe-failed", "system"))

    def test_signed_314_only_unsigned_launcher_fallback_and_optional_store_612(self):
        # assert-justified: #707 removes 3.11-3.13 fallback and requires signed Python 3.14+
        m = self.module
        with mock.patch.object(m.os, "name", "nt"), \
                mock.patch.object(m, "_signed_python_candidates", side_effect=lambda s: [rf"C:\Python{s.replace('.', '')}\python.exe"]), \
                mock.patch.object(m, "_probe_authenticode_signature", return_value=("Valid", None)):
            with mock.patch.object(m, "_probe_python_candidate", side_effect=lambda a: (a[0], "3.12.8") if "312" in a[0] else (None, None)):
                self.assertIsNone(m.find_signed_system_python("3.14"))
            with mock.patch.object(m, "_probe_python_candidate", side_effect=lambda a: (a[0], "3.14.2") if "314" in a[0] else (None, None)):
                self.assertEqual(r"C:\Python314\python.exe", m.find_signed_system_python("3.14"))
        with _TD() as tmp:
            scripts = Path(tmp) / "graphifyy" / "Scripts"
            scripts.mkdir(parents=True)
            launcher, python = scripts / "graphify.exe", scripts / "python.exe"
            launcher.write_bytes(b"")
            python.write_bytes(b"")
            calls = []
            def run_mod(argv, **_kw):
                calls.append(list(argv))
                if argv[0] == str(launcher):
                    err = OSError("blocked")
                    err.winerror = 4551
                    raise err
                return subprocess.CompletedProcess(argv, 0, stdout="graphify 0.1\n", stderr="")
            probed = m.probe_account_dependency("graphify", str(launcher), {"probe": ["graphify", "--version"]}, runner=run_mod)
        self.assertTrue(probed["healthy"])
        self.assertEqual([str(python), "-m", "graphify"], probed["launcherFallback"])
        self.assertTrue(any("-m" in c for c in calls))
        local = {"graphify": {"healthy": False, "classification": "code-integrity-blocked", "detail": "exit-4551", "sacFallbackExhausted": True}}
        self.assertEqual(["python"], m.release_optional_store_blocks(local, ["graphify", "python"]))
        self.assertEqual(("degraded", "advisory"), (local["graphify"]["status"], local["graphify"]["taskImpact"]))
        self.assertIn("--without-graphify", local["graphify"]["fixNext"])
        self.assertIn("-WithoutGraphify", local["graphify"]["fixNext"])


if __name__ == "__main__":
    unittest.main()
