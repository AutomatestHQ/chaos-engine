"""Wave 2A (#887, #891 S3, #892 W2, #906) regression and boundary tests."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
INSTALLER = ROOT / "installer"
for p in (str(HARNESS), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Wave2ARoleDerivation887Tests(unittest.TestCase):
    def test_expected_roles_derived_from_role_adapter_paths_and_selective_targets(self) -> None:
        install = _load("wave2a_install", INSTALLER / "install.py")
        src_04 = (INSTALLER / "install_parts" / "04.py").read_text(encoding="utf-8")
        attach_fn = src_04.split("def attach_component_status(", 1)[1]
        self.assertNotIn("expected_roles += 6", attach_fn)
        self.assertNotIn("expected_roles += 1", attach_fn)

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            base_paths = (
                ".claude/agents/chaos-engine-orchestrator.md",
                ".claude/agents/chaos-engine-scout.md",
                ".codex/agents/chaos-engine-orchestrator.toml",
                ".grok/agents/chaos-engine-scout.md",
                ".unknown/agents/ignored.md",
            )
            paths, expected = install._derive_role_expectations(proj, set(), base_paths)
            self.assertEqual(4, expected)
            self.assertEqual([], paths)

            paths_claude, expected_claude = install._derive_role_expectations(
                proj, {"claude"}, (*base_paths, ".claude/agents/chaos-engine-extra.md")
            )
            self.assertEqual(3, expected_claude)
            self.assertEqual([], paths_claude)

            paths_grok, expected_grok = install._derive_role_expectations(proj, {"grok"}, base_paths)
            self.assertEqual(1, expected_grok)
            self.assertEqual([], paths_grok)


class Wave2AUpgrade906Tests(unittest.TestCase):
    def test_discover_or_provision_python314_and_uv_provisioning(self) -> None:
        uh = _load("wave2a_uh", HARNESS / "runtime" / "upgrade_helper.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_dir = root / "state"
            data_dir = root / "data"
            state_dir.mkdir()
            (data_dir / "bin").mkdir(parents=True)
            fake_py = data_dir / "python" / "3.14" / "bin" / "python3"
            fake_uv = data_dir / "bin" / "uv"
            fake_uv.write_text("#!/bin/sh\n", encoding="utf-8")
            (state_dir / "hook-python").write_text(r"C:\Microsoft\WindowsApps\python3.exe", encoding="utf-8")

            calls: list[list[str]] = []

            def fake_runner(cmd, **_kwargs):
                calls.append(list(cmd))
                if cmd[:3] == [str(fake_uv), "python", "find"]:
                    return SimpleNamespace(returncode=0 if installed else 1, stdout=f"{fake_py}\n" if installed else "")
                if cmd[:3] == [str(fake_uv), "python", "install"]:
                    fake_py.parent.mkdir(parents=True, exist_ok=True)
                    fake_py.write_text("#!/bin/sh\n", encoding="utf-8")
                    installed.append(True)
                    return SimpleNamespace(returncode=0, stdout="")
                if cmd and cmd[0] == str(fake_py):
                    return SimpleNamespace(returncode=0, stdout="")
                return SimpleNamespace(returncode=1, stdout="")

            installed: list[bool] = []
            env = {
                "CHAOS_ENGINE_STATE_DIR": str(state_dir),
                "CHAOS_ENGINE_USER_DIR": str(data_dir),
                "CHAOS_ENGINE_USER_HOME": str(root / "home"),
                "PATH": "",
            }
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(uh.shutil, "which", return_value=None):
                self.assertIsNone(uh.discover_or_provision_python_314(root, auto_install=False, runner=fake_runner))
                resolved = uh.discover_or_provision_python_314(root, auto_install=True, runner=fake_runner)
                self.assertEqual(str(fake_py), resolved)
                self.assertTrue(any(c[:3] == [str(fake_uv), "python", "install"] for c in calls))
                self.assertEqual(str(fake_py), (state_dir / "hook-python").read_text(encoding="utf-8").strip())

    def test_select_newest_bootstrap_by_embedded_version(self) -> None:
        uh = _load("wave2a_uh_boot", HARNESS / "runtime" / "upgrade_helper.py")
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            overlay = t / "proj" / ".chaos-engine"
            checkout = t / "proj" / "installer"
            user_pay = t / "user-payload"
            for d in (overlay, checkout, user_pay):
                d.mkdir(parents=True)
            (overlay / "bootstrap.py").write_text('_EMBEDDED_VERSION = "1.20261214.1"\n', encoding="utf-8")
            (checkout / "bootstrap.py").write_text('_EMBEDDED_VERSION = "1.20261215.2"\n', encoding="utf-8")
            (user_pay / "bootstrap.py").write_text(("# padding\n" * 9000) + '_EMBEDDED_VERSION = "1.20261215.9"\n', encoding="utf-8")

            chosen = uh.select_newest_bootstrap(overlay, t / "proj", user_payload=user_pay)
            self.assertEqual(user_pay / "bootstrap.py", chosen)
            self.assertTrue(uh.bootstrap_embedded_version(ROOT / "installer" / "bootstrap.py"))
            fallback = uh.select_newest_bootstrap(t / "empty", t / "empty", user_payload=t / "empty")
            self.assertEqual((ROOT / "installer" / "bootstrap.py").resolve(), fallback.resolve())

    def test_self_host_layout_detection_and_launch_precedence(self) -> None:
        install = _load("wave2a_install_906", INSTALLER / "install.py")
        launch = _load("wave2a_launch_906", HARNESS / "hooks" / "launch.py")
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "VERSION").write_text("1.20261215.1\n", encoding="utf-8")
            (repo / "install.py").write_text("# entry\n", encoding="utf-8")
            (repo / "harness" / "hooks").mkdir(parents=True)
            (repo / "harness" / "tool.py").write_text("# tool\n", encoding="utf-8")
            (repo / "harness" / "hooks" / "guard.py").write_text("# live guard\n", encoding="utf-8")
            (repo / ".chaos-engine" / "hooks").mkdir(parents=True)
            (repo / ".chaos-engine" / "hooks" / "guard.py").write_text("# stale overlay\n", encoding="utf-8")

            self.assertEqual(repo.resolve(), install.detect_repo_chaos_engine_source(repo).resolve())
            self.assertEqual(repo.resolve(), install.detect_project_chaos_engine_source(repo).resolve())
            found = launch.locate(repo / "harness")
            self.assertIsNotNone(found)
            self.assertEqual(repo / "harness" / "hooks" / "guard.py", found[1])

    def test_maintain_local_fallback_for_consumer_overlay(self) -> None:
        tool = _load("wave2a_tool_906", HARNESS / "tool.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = root / "consumer"
            proj.mkdir()
            overlay = proj / ".chaos-engine"
            overlay.mkdir()
            (overlay / "manifest.json").write_text(json.dumps({"source": {"kind": "local", "commit": "a" * 40}}), encoding="utf-8")
            (overlay / "bootstrap.py").write_text("# boot\n", encoding="utf-8")
            cmds = tool.maintain_commands(overlay, proj)
            self.assertTrue(len(cmds) == 3)
            self.assertIn("--repository", cmds[0])

    def test_sweep_workspaces_keeps_pinned_migrates_unpinned_and_isolates_errors(self) -> None:
        uh = _load("wave2a_uh_sweep", HARNESS / "runtime" / "upgrade_helper.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pinned = root / "client-pinned"
            keep_glob = root / "keep-me-app"
            unpinned = root / "legacy-app"
            broken = root / "broken-app"
            for r in (pinned, keep_glob, unpinned, broken):
                (r / ".chaos-engine").mkdir(parents=True)
            (pinned / ".chaos-engine.toml").write_text('[install]\nscope = "project"\n', encoding="utf-8")
            (root / "installer").mkdir()
            boot_shim = root / "bootstrap.py"
            boot_shim.write_text('# shim\n', encoding="utf-8")
            real_boot = root / "installer" / "bootstrap.py"
            real_boot.write_text('_EMBEDDED_VERSION = "1.20261215.5"\n# REAL_INSTALLER_BOOT\n', encoding="utf-8")

            seen: list[tuple[Path, list[str], object]] = []

            def fake_runner(cmd, **kwargs):
                if kwargs.get("cwd") is None:
                    return SimpleNamespace(returncode=1, stdout="")
                cwd = Path(kwargs["cwd"])
                seen.append((cwd, list(cmd), kwargs.get("stdin")))
                if cwd == broken:
                    return SimpleNamespace(returncode=1)
                return SimpleNamespace(returncode=0)

            res = uh.sweep_workspaces(
                root,
                migrate_to_user=True,
                keep_projects=("keep-me-*",),
                dry_run=False,
                yes=True,
                runner=fake_runner,
                bootstrap_path=boot_shim,
            )
            self.assertEqual(sorted([str(keep_glob.resolve()), str(pinned.resolve())]), sorted(res["upgraded"]))
            self.assertEqual([str(unpinned.resolve())], res["migrated"])
            self.assertEqual(1, len(res["failed"]))
            self.assertTrue(all(stdin == subprocess.DEVNULL for _cwd, _cmd, stdin in seen))
            self.assertTrue(all("--repository" in cmd and "--branch" in cmd for _cwd, cmd, _stdin in seen))
            # Verify out-of-tree staged bootstrap was used instead of original boot path
            self.assertTrue(all(cmd[1] != str(boot_shim) and cmd[1] != str(real_boot) for _cwd, cmd, _stdin in seen))

            tool = _load("wave2a_tool_scan_err", HARNESS / "tool.py")
            self.assertEqual(2, tool.upgrade(ROOT / "harness", ["--scan-root"]))


class Wave2AChaosBrainAndUserHooksTests(unittest.TestCase):
    def test_first_prompt_user_hooks_non_destructive_and_cached(self) -> None:
        heal = _load("wave2a_heal", HARNESS / "runtime" / "chaosbrain_heal.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = root / "repo"
            state_dir = root / "state"
            user_dir = root / "user"
            payload = user_dir / "payload" / "abc123"
            (payload / "hooks").mkdir(parents=True)
            launcher = payload / "hooks" / "launch.py"
            launcher.write_text("# launcher\n", encoding="utf-8")
            proj.mkdir()
            env = {
                "CHAOS_ENGINE_STATE_DIR": str(state_dir),
                "CHAOS_ENGINE_USER_DIR": str(user_dir),
                "CHAOS_ENGINE_HOOK_LAYER": "user",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertEqual("skipped-non-project", heal.ensure_user_scope_project_hooks(proj)["status"])

                (proj / ".git").mkdir()
                self.assertEqual("skipped", heal.ensure_user_scope_project_hooks(proj, commit="missing-commit")["status"])

                (proj / ".claude").mkdir()
                (proj / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"PreToolUse": [{"custom": True}]}}), encoding="utf-8")
                res1 = heal.ensure_user_scope_project_hooks(proj, payload_root=payload, commit="abc123")
                self.assertEqual("initialized", res1["status"])
                self.assertTrue((proj / ".gemini" / "settings.json").is_file())
                self.assertTrue((proj / ".cursor" / "hooks.json").is_file())
                gemini_text = (proj / ".gemini" / "settings.json").read_text(encoding="utf-8")
                self.assertIn(str(launcher), gemini_text)
                self.assertNotIn(".chaos-engine/hooks/launch.py", gemini_text)
                # User-scope stamps stay outside repo when no .chaos-engine/ exists
                self.assertFalse((proj / ".chaos-engine-state").exists())
                # Existing custom hooks preserved untouched
                claude_doc = json.loads((proj / ".claude" / "settings.json").read_text(encoding="utf-8"))
                self.assertIn("PreToolUse", claude_doc["hooks"])

                res2 = heal.ensure_user_scope_project_hooks(proj, payload_root=payload, commit="abc123")
                self.assertEqual("cached", res2["status"])

    def test_chaosbrain_probe_and_heal_dsl_plus_callback_and_warm_latency(self) -> None:
        heal = _load("wave2a_heal_dsl", HARNESS / "runtime" / "chaosbrain_heal.py")
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            callbacks: list[dict] = []
            res = heal.probe_and_heal_pillars(proj, auto_heal=True, post_pillar_heal=lambda _p, rep: callbacks.append(rep) or "ok")
            self.assertIn("dsl", res["healed"])
            self.assertTrue((proj / ".chaos-engine-user" / "wiki" / "index.md").is_file())
            self.assertEqual(1, len(callbacks))

            t0 = time.perf_counter()
            warm = heal.probe_and_heal_pillars(proj, auto_heal=True)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertLess(elapsed_ms, 50.0)
            self.assertTrue(warm["cached"])
            self.assertIn("pillars", warm)

    def test_build_dsl_option_wired_into_options_and_shell_shims(self) -> None:
        opts = _load("wave2a_opts", HARNESS / "runtime" / "install_options.py")
        self.assertIn("install.build_dsl", opts.BY_KEY)
        sh_text = (ROOT / "install.sh").read_text(encoding="utf-8")
        ps_text = (ROOT / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("--build-dsl", sh_text)
        self.assertIn("--init-dsl", sh_text)
        self.assertIn("$BuildDsl", ps_text)
        self.assertIn("$InitDsl", ps_text)


if __name__ == "__main__":
    unittest.main()
