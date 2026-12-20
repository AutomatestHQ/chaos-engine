"""Issue #627 residuals: SAC shims, policy degrade, uv sentinel, macOS, Linux."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import runtime_root  # noqa: E402

CONTROLLER = runtime_root(ROOT) / "dependencies.py"

def load_controller():
    spec = importlib.util.spec_from_file_location("ce_issue_627_dependencies", CONTROLLER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {CONTROLLER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class ResidualDepsTest(unittest.TestCase):
    def setUp(self):
        self.module = load_controller()

    def test_existing_cmd_shim_wins_under_sac(self):
        module = self.module
        with tempfile.TemporaryDirectory() as temporary:
            scripts = Path(temporary)
            launcher = scripts / "graphify.exe"
            cmd = scripts / "graphify.cmd"
            launcher.write_bytes(b"")
            cmd.write_text("@echo off\r\n", encoding="utf-8")

            def run(argv, **kwargs):
                if argv[0] == str(launcher):
                    error = OSError("blocked")
                    error.winerror = 4551
                    raise error
                return subprocess.CompletedProcess(argv, 0, stdout="graphify 0.1\n", stderr="")

            probed = module.probe_account_dependency("graphify", str(launcher), {"probe": ["graphify", "--version"]}, runner=run)
        self.assertTrue(probed["healthy"])
        self.assertEqual([str(cmd)], probed["launcherFallback"])

    def test_cmd_shim_written_for_optional_store(self):
        module = self.module
        with tempfile.TemporaryDirectory() as temporary:
            launcher = Path(temporary) / "mempalace.exe"
            launcher.write_bytes(b"")
            python = Path(temporary) / "python.exe"
            python.write_bytes(b"")
            shim = module.write_optional_store_cmd_shim(str(launcher), str(python))
            self.assertEqual(str(launcher.with_suffix(".cmd")), shim)
            self.assertIn("-m mempalace", Path(shim).read_text(encoding="utf-8"))

    def test_policy_block_is_degraded_and_nonfatal(self):
        module = self.module
        local = {"mempalace": {"healthy": False, "classification": "code-integrity-blocked", "sacFallbackExhausted": True, }}
        remaining = module.release_optional_store_blocks(local, ["mempalace", "uv"])
        self.assertEqual(["uv"], remaining)
        self.assertEqual("degraded-policy-blocked", local["mempalace"]["classification"])
        self.assertEqual("advisory", local["mempalace"]["taskImpact"])

    def test_only_system_sets_empty_uv_python_install_dir(self):
        module = self.module
        module._ADOPTED_SYSTEM_PYTHON = None
        with mock.patch.dict(os.environ, {"UV_PYTHON_PREFERENCE": "only-system"}, clear=False):
            os.environ.pop("UV_PYTHON_INSTALL_DIR", None)
            with mock.patch.object(module, "windows_app_control_enforced", return_value=False), \
                    mock.patch.object(module, "_resolve_account_python", return_value=(r"C:\Python314\python.exe", "Valid", "only-system")):
                chosen = module._system_python_before_uv_download({"runtimes": {}}, "windows")
            self.assertEqual("", os.environ.get("UV_PYTHON_INSTALL_DIR"))
            self.assertEqual(r"C:\Python314\python.exe", chosen[0])

    def test_darwin_search_path_prefers_homebrew(self):
        module = self.module
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(module.sys, "platform", "darwin"), \
                mock.patch.object(module.Path, "home", return_value=Path(temporary)), \
                mock.patch.dict(os.environ, {"PATH": "/usr/bin"}, clear=False):
            real = Path.is_dir

            def is_dir(self):
                if str(self) in {"/opt/homebrew/bin", "/usr/local/bin"}:
                    return True
                return real(self)

            with mock.patch.object(Path, "is_dir", is_dir):
                search = module._account_search_path().split(os.pathsep)
        self.assertEqual("/opt/homebrew/bin", search[0])
        self.assertIn("/usr/local/bin", search[:3])

    def test_clt_stub_is_not_a_real_python(self):
        module = self.module
        with mock.patch.object(module.sys, "platform", "darwin"), \
                mock.patch.object(Path, "read_bytes", return_value=b"#!/bin/sh\nxcode-select --install\n"):
            self.assertEqual("clt-stub", module.executable_probe_kind("/usr/bin/python3"))
        self.assertEqual("real", module.executable_probe_kind("/usr/local/bin/python3"))

    def test_quarantine_clear_is_best_effort(self):
        module = self.module
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "uv"
            target.write_bytes(b"")
            with mock.patch.object(module.sys, "platform", "darwin"), \
                    mock.patch.object(module.shutil, "which", return_value="/usr/bin/xattr"), \
                    mock.patch.object(module.subprocess, "run", side_effect=OSError("no xattr")) as run:
                module.clear_macos_quarantine(target)
        self.assertEqual(1, run.call_count)
        self.assertIn("com.apple.quarantine", run.call_args.args[0])

    def test_linux_provider_falls_back_past_apt_and_dnf(self):
        module = self.module

        def which(name):
            return "/usr/bin/pacman" if name == "pacman" else None

        self.assertEqual("pacman", module.detected_package_provider("linux", which=which))

    def test_npm_prefix_is_process_env(self):
        module = self.module
        seen = {}

        def runner(command, **kwargs):
            if command[1:] == ["config", "get", "prefix"]:
                return subprocess.CompletedProcess(command, 0, stdout="/usr/local\n", stderr="")
            seen["env"] = kwargs.get("env")
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as raw, \
                mock.patch.object(module.Path, "home", return_value=Path(raw)), \
                mock.patch.object(module.os, "access", return_value=False), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NPM_CONFIG_PREFIX", None)
            prefix = module.require_user_writable_npm_prefix("/usr/bin/npm", Path(raw), runner=runner)
            module._run_account_command(["/usr/bin/npm", "install", "-g", "memory"], Path(raw), runner=runner)
            self.assertEqual(str(prefix), os.environ.get("NPM_CONFIG_PREFIX"))
            self.assertEqual(str(prefix), seen["env"]["NPM_CONFIG_PREFIX"])

if __name__ == "__main__":
    unittest.main()
