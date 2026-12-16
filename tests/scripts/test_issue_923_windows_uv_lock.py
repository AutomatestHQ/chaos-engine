"""Issue #923: recover cleanly when Windows uv.exe is locked in use during upgrade."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import runtime_root  # noqa: E402

CONTROLLER = runtime_root(ROOT) / "dependencies.py"
SPECIFICATION = ROOT / "harness" / "manifests" / "dependencies.json"


def load_controller():
    spec = importlib.util.spec_from_file_location("ce_issue_923_dependencies", CONTROLLER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {CONTROLLER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _base_actions(uv_action: str = "upgraded") -> dict[str, dict[str, object]]:
    return {
        "uv": {"action": uv_action, "resolvedVersion": "0.13.16"},
        "python": {"action": "reused", "resolvedVersion": "3.14.7"},
        "node": {"action": "reused", "resolvedVersion": "24.19.0"},
        "java": {"action": "reused", "resolvedVersion": "25.0.5+8"},
    }


def _minimal_spec() -> dict[str, object]:
    return {
        "schemaVersion": 3,
        "runtimes": {},
        "dependencies": {
            "uv": {"minimumVersion": "0.13.15"},
            "python": {"minimumVersion": "3.14.0"},
            "node": {"minimumVersion": "24.0.0"},
            "java": {"minimumVersion": "25.0.0"},
        },
    }


class WindowsUvLockRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.module = load_controller()

    def _run_prereqs(
        self,
        *,
        home: Path,
        runner,
        local: dict[str, dict[str, object]],
        actions: dict[str, dict[str, object]],
        commands: dict[str, str],
        selected_system: str = "windows",
        which=None,
    ):
        prerequisite_actions = {k: str(v["action"]) for k, v in actions.items()}
        reprobed_local = {
            name: {"healthy": True, "status": "healthy", "version": "0.13.16" if name == "uv" else "1.0.0"}
            for name in ("uv", "python", "node", "java")
        }
        which_fn = which or (lambda name, path=None: str(home / ".local" / "bin" / "uv.exe") if name == "uv" else None)
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(self.module, "_user_home", return_value=home))
            stack.enter_context(
                mock.patch.object(
                    self.module,
                    "resolve_account_launcher",
                    side_effect=lambda cmd, **_k: cmd,
                )
            )
            stack.enter_context(
                mock.patch.object(
                    self.module,
                    "discover_account_commands",
                    return_value=(reprobed_local, dict(commands)),
                )
            )
            return self.module._install_non_reused_account_prerequisites(
                home / "proj",
                _minimal_spec(),
                actions,
                commands,
                local,
                prerequisite_actions,
                selected_system,
                runner=runner,
                which=which_fn,
                opener=None,
                provider=None,
            )

    def test_rename_aside_and_retry_succeeds_even_if_stale_unlink_is_locked(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uvx_exe = install_dir / "uvx.exe"
            uv_exe.write_text("old-uv", encoding="utf-8")
            uvx_exe.write_text("old-uvx", encoding="utf-8")
            stale_leftover = install_dir / "uv.exe.ce-stale-999-deadbeef"
            stale_leftover.write_text("old-stale", encoding="utf-8")
            unrelated = install_dir / "other-tool.exe"
            unrelated.write_text("keep-me", encoding="utf-8")

            attempts = {"count": 0}

            def runner(command, **_kwargs):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    return SimpleNamespace(
                        returncode=1,
                        stdout="",
                        stderr=(
                            f"downloading uv 0.13.16 (x86_64-pc-windows-msvc) installing to {install_dir} "
                            f"The process cannot access the file '{uv_exe}' because it is being used by another process."
                        ),
                    )
                self.assertFalse(uv_exe.exists())
                self.assertFalse(uvx_exe.exists())
                uv_exe.write_text("new-uv-0.13.16", encoding="utf-8")
                uvx_exe.write_text("new-uvx-0.13.16", encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")

            real_unlink = Path.unlink

            def unlink_with_locked_backup(path_self: Path, missing_ok: bool = False):
                if ".ce-stale-" in path_self.name and path_self != stale_leftover:
                    raise PermissionError(32, "still mapped")
                return real_unlink(path_self, missing_ok=missing_ok)

            actions = _base_actions("upgraded")
            commands = {"uv": str(uv_exe)}
            local = {"uv": {"healthy": True, "version": "0.13.15"}}
            with mock.patch.object(Path, "unlink", unlink_with_locked_backup):
                self._run_prereqs(
                    home=home,
                    runner=runner,
                    local=local,
                    actions=actions,
                    commands=commands,
                    which=lambda name, path=None: str(uv_exe) if name == "uv" else None,
                )
            self.assertEqual(2, attempts["count"])
            self.assertEqual("new-uv-0.13.16", uv_exe.read_text(encoding="utf-8"))
            self.assertEqual("keep-me", unrelated.read_text(encoding="utf-8"))
            self.assertFalse(stale_leftover.exists())

    def test_partial_rename_aside_rolls_back_all_moved_binaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uvx_exe = install_dir / "uvx.exe"
            uv_exe.write_text("old-uv", encoding="utf-8")
            uvx_exe.write_text("old-uvx", encoding="utf-8")

            real_replace = Path.replace

            def replace_fail_on_uvx(path_self: Path, target: Path):
                if path_self == uvx_exe:
                    raise PermissionError(32, "uvx locked")
                return real_replace(path_self, target)

            with mock.patch.object(Path, "replace", replace_fail_on_uvx):
                renamed = self.module._rename_aside_windows_uv_binaries(install_dir)
            self.assertEqual([], renamed)
            self.assertEqual("old-uv", uv_exe.read_text(encoding="utf-8"))
            self.assertEqual("old-uvx", uvx_exe.read_text(encoding="utf-8"))
            self.assertEqual([], list(install_dir.glob("*.ce-stale-*")))

    def test_symlinks_are_untouched_by_rename_aside_and_stale_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            install_dir = Path(tmp)
            target = install_dir / "real-target.exe"
            target.write_text("target", encoding="utf-8")
            uv_link = install_dir / "uv.exe"
            stale_link = install_dir / "uv.exe.ce-stale-123"
            try:
                uv_link.symlink_to(target)
                stale_link.symlink_to(target)
            except OSError:
                self.skipTest("symlinks unavailable on this filesystem")
            self.module._cleanup_stale_windows_uv_backups(install_dir)
            self.assertTrue(stale_link.is_symlink())
            self.assertEqual([], self.module._rename_aside_windows_uv_binaries(install_dir))
            self.assertTrue(uv_link.is_symlink())

    def test_rename_aside_restores_original_binaries_if_retry_fails_with_non_lock_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uvx_exe = install_dir / "uvx.exe"
            uv_exe.write_text("old-uv", encoding="utf-8")
            uvx_exe.write_text("old-uvx", encoding="utf-8")

            attempts = {"count": 0}

            def runner(command, **_kwargs):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    return SimpleNamespace(
                        returncode=1,
                        stdout="",
                        stderr=f"The process cannot access the file '{uv_exe}' because it is being used by another process.",
                    )
                return SimpleNamespace(returncode=1, stdout="", stderr="404 Not Found")

            actions = _base_actions("upgraded")
            commands = {"uv": str(uv_exe)}
            local = {"uv": {"healthy": True, "version": "0.13.15"}}
            with self.assertRaisesRegex(self.module._AccountCommandError, "404 Not Found"):
                self._run_prereqs(home=home, runner=runner, local=local, actions=actions, commands=commands)
            self.assertEqual("old-uv", uv_exe.read_text(encoding="utf-8"))
            self.assertEqual("old-uvx", uvx_exe.read_text(encoding="utf-8"))

    def test_rename_aside_restores_original_binaries_if_retry_times_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uv_exe.write_text("old-uv", encoding="utf-8")

            attempts = {"count": 0}

            def runner(command, **_kwargs):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    return SimpleNamespace(
                        returncode=1,
                        stdout="",
                        stderr=f"The process cannot access the file '{uv_exe}' because it is being used by another process.",
                    )
                raise subprocess.TimeoutExpired(command, 900)

            actions = _base_actions("upgraded")
            commands = {"uv": str(uv_exe)}
            local = {"uv": {"healthy": True, "version": "0.13.15"}}
            with self.assertRaises(subprocess.TimeoutExpired):
                self._run_prereqs(home=home, runner=runner, local=local, actions=actions, commands=commands)
            self.assertEqual("old-uv", uv_exe.read_text(encoding="utf-8"))

    def test_retry_hits_second_lock_then_falls_back_to_reusing_healthy_uv(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uv_exe.write_text("old-uv", encoding="utf-8")

            attempts = {"count": 0}

            def runner(command, **_kwargs):
                attempts["count"] += 1
                return SimpleNamespace(
                    returncode=1,
                    stdout="",
                    stderr=f"The process cannot access the file '{uv_exe}' because it is being used by another process.",
                )

            actions = _base_actions("upgraded")
            commands = {"uv": str(uv_exe)}
            local = {"uv": {"healthy": True, "version": "0.13.15"}}
            stderr_buf = io.StringIO()
            with mock.patch.object(sys, "stderr", stderr_buf):
                _local_out, bound_commands = self._run_prereqs(
                    home=home, runner=runner, local=local, actions=actions, commands=commands
                )
            self.assertEqual(2, attempts["count"])
            self.assertEqual("reused", actions["uv"]["action"])
            self.assertEqual("executable-in-use", actions["uv"]["upgradeDeferredReason"])
            self.assertEqual(str(uv_exe), bound_commands["uv"])
            self.assertEqual("old-uv", uv_exe.read_text(encoding="utf-8"))
            self.assertIn("reusing healthy uv 0.13.15", stderr_buf.getvalue())

    def test_raw_winerror_32_oserror_triggers_healthy_reuse_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uv_exe.write_text("old-uv", encoding="utf-8")

            def runner(command, **_kwargs):
                err = OSError(32, "sharing violation")
                err.winerror = 32  # type: ignore[attr-defined]
                raise err

            actions = _base_actions("upgraded")
            commands = {"uv": str(uv_exe)}
            local = {"uv": {"healthy": True, "version": "0.13.15"}}
            _local_out, bound_commands = self._run_prereqs(
                home=home, runner=runner, local=local, actions=actions, commands=commands
            )
            self.assertEqual("reused", actions["uv"]["action"])
            self.assertEqual(str(uv_exe), bound_commands["uv"])

    def test_fails_with_actionable_redacted_fix_next_when_unhealthy_uv_is_locked(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uv_exe.write_text("broken-uv", encoding="utf-8")

            def runner(command, **_kwargs):
                return SimpleNamespace(
                    returncode=1,
                    stdout="",
                    stderr=f"The process cannot access the file '{uv_exe}' because it is being used by another process.",
                )

            actions = _base_actions("repaired")
            commands = {"uv": str(uv_exe)}
            local = {"uv": {"healthy": False, "version": None}}
            with self.assertRaises(self.module._AccountCommandError) as ctx:
                self._run_prereqs(home=home, runner=runner, local=local, actions=actions, commands=commands)
            message = str(ctx.exception)
            self.assertIn("fix-next: close terminals, IDEs, or background uv/MCP processes", message)
            self.assertIn("<home>/.local/bin/uv.exe", message)
            self.assertNotIn(str(home), message)
            self.assertNotIn(str(home), ctx.exception.stderr)

    def test_non_lock_error_on_first_attempt_raises_without_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uv_exe.write_text("old-uv", encoding="utf-8")

            attempts = {"count": 0}

            def runner(command, **_kwargs):
                attempts["count"] += 1
                return SimpleNamespace(returncode=1, stdout="", stderr="DNS resolution failed")

            actions = _base_actions("upgraded")
            commands = {"uv": str(uv_exe)}
            local = {"uv": {"healthy": True, "version": "0.13.15"}}
            with self.assertRaisesRegex(self.module._AccountCommandError, "DNS resolution failed"):
                self._run_prereqs(home=home, runner=runner, local=local, actions=actions, commands=commands)
            self.assertEqual(1, attempts["count"])
            self.assertEqual("upgraded", actions["uv"]["action"])

    def test_posix_error_does_not_trigger_windows_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)

            def runner(command, **_kwargs):
                return SimpleNamespace(
                    returncode=1,
                    stdout="",
                    stderr="The process cannot access the file because it is being used by another process.",
                )

            actions = _base_actions("upgraded")
            commands = {"uv": str(home / ".local" / "bin" / "uv")}
            local = {"uv": {"healthy": True, "version": "0.13.15"}}
            with self.assertRaises(self.module._AccountCommandError):
                self._run_prereqs(
                    home=home,
                    runner=runner,
                    local=local,
                    actions=actions,
                    commands=commands,
                    selected_system="linux",
                )

    def test_install_account_dependencies_succeeds_when_windows_uv_locked_and_healthy(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            project = home / "repo"
            project.mkdir()
            install_dir = home / ".local" / "bin"
            install_dir.mkdir(parents=True)
            uv_exe = install_dir / "uv.exe"
            uv_exe.write_text("old-uv", encoding="utf-8")

            specification = json.loads(SPECIFICATION.read_text(encoding="utf-8"))
            healthy_local = {
                name: {
                    "healthy": True,
                    "status": "healthy",
                    "version": "0.13.15" if name == "uv" else "1.0.0",
                    "detail": "passed",
                }
                for name in specification["dependencies"]
            }
            healthy_commands = {
                "uv": str(uv_exe),
                "uvx": str(install_dir / "uvx.exe"),
                "python3": str(home / "python.exe"),
                "node": str(home / "node.exe"),
                "npm": str(home / "npm.cmd"),
                "npx": str(home / "npx.cmd"),
                "java": str(home / "java.exe"),
                "mempalace": str(home / "mempalace.exe"),
                "mempalace-mcp": str(home / "mempalace-mcp.exe"),
                "graphify": str(home / "graphify.exe"),
                "memory": str(home / "memory.cmd"),
                "ctx7": str(home / "ctx7.cmd"),
                "gh": str(home / "gh.exe"),
            }
            actions = {
                name: {
                    "provider": "test",
                    "source": "test",
                    "installedVersion": "0.13.15" if name == "uv" else "1.0.0",
                    "resolvedVersion": "0.13.16" if name == "uv" else "1.0.0",
                    "latestVersionVerified": True,
                    "action": "upgraded" if name == "uv" else "reused",
                    "probe": "passed",
                }
                for name in specification["dependencies"]
                if name not in {"maven-tools-mcp", "chrome-devtools-mcp"}
            }

            def runner(command, **_kwargs):
                if any("uv-installer.ps1" in str(part) for part in command):
                    return SimpleNamespace(
                        returncode=1,
                        stdout="",
                        stderr=f"The process cannot access the file '{uv_exe}' because it is being used by another process.",
                    )
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(self.module, "_user_home", return_value=home))
                stack.enter_context(mock.patch.object(self.module, "resolve_account_launcher", side_effect=lambda cmd, **_k: cmd))
                stack.enter_context(mock.patch.object(self.module, "discover_account_commands", return_value=(healthy_local, dict(healthy_commands))))
                stack.enter_context(mock.patch.object(self.module, "resolve_account_actions", return_value=actions))
                stack.enter_context(mock.patch.object(self.module, "_rename_aside_windows_uv_binaries", return_value=[]))
                stack.enter_context(mock.patch.object(self.module, "_run_account_mempalace_setup", return_value=None))
                stack.enter_context(mock.patch.object(self.module, "_resolve_account_python", return_value=(None, None, None)))
                receipt = self.module.install_account_dependencies(
                    project,
                    specification,
                    runner=runner,
                    system="win32",
                    allow_root=True,
                )
            self.assertEqual("reused", receipt["components"]["uv"]["action"])
            self.assertEqual("executable-in-use", receipt["components"]["uv"]["upgradeDeferredReason"])
            self.assertEqual(str(uv_exe.resolve()), receipt["commands"]["uv"])


if __name__ == "__main__":
    unittest.main()
