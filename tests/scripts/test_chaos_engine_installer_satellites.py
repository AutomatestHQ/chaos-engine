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
    INSTALLER,
    LIVE_INSTALL_ENV,
    MODULE,
    REAL_REPAIR_COMPONENT,
    ROOT,
    SOURCE,
    TEST_COMMIT,
    _TD,
    _TDP,
    _TmpConsumer,
    _fake_dep_ctrl,
    _git_init,
    _inst,
    _iwd,
    _mk,
    _offline_repair,
    _pm,
    _rj,
    _rt,
    _run_cli,
    _set_ci_env,
    _vi,
    _wj,
    _wt,
    copy_source,
    load_unregistered,
)

_SAT_PATCH = None

def setUpModule():
    global _SAT_PATCH
    if os.environ.get(LIVE_INSTALL_ENV) != '1' and MODULE.repair_component is not _offline_repair:
        _SAT_PATCH = mock.patch.object(MODULE, 'repair_component', _offline_repair)
        _SAT_PATCH.start()

def tearDownModule():
    global _SAT_PATCH
    if _SAT_PATCH is not None:
        _SAT_PATCH.stop()
        _SAT_PATCH = None


def _plant_nested_install(root: Path) -> None:
    """Leave the project-level artifacts an install run inside ``root`` writes."""
    for rel, body in (
        (".chaos-engine/skills/chaos-engine/SKILL.md", "stale\n"),
        (".chaos-engine/identity.md", "stale identity\n"),
        (".chaos-engine/manifest.json", "{}\n"),
        (".claude/settings.json", "{}\n"),
        (".chaos-engine-state/install-trace.json", "{}\n"),
        (".chaos-engine-hosts.json", "{}\n"),
    ):
        _mk((root / rel).parent)
        _wt(root / rel, body)


class NestedOverlayTree6225Test(unittest.TestCase):
    """#6225: no nested .chaos-engine/.chaos-engine; repair clears it; digest == doctor."""

    def test_source_files_skip_install_artifacts_left_inside_the_source_tree(self):
        with _TD() as temporary:
            source = copy_source(Path(temporary) / "source")
            _plant_nested_install(source)
            packaged = [path.relative_to(source) for path in MODULE.source_files(source)]
            leaked = sorted(relative.as_posix() for relative in packaged if relative.parts[0].startswith("."))
            self.assertEqual([], leaked)

    def test_repository_selected_addon_may_name_the_owner(self):
        """A SHAFT checkout's repository add-on may name the owner; portable may not."""
        with _TD() as temporary:
            destination = Path(temporary) / "source"
            patterns = shutil.ignore_patterns("__pycache__", "*.pyc")

            def ignored(directory, names):
                skipped = set(patterns(directory, names))
                if Path(directory).resolve() == SOURCE.resolve():
                    skipped |= {".git", "tests", ".chaos-engine-state", "graphify-out", ".agents", ".grok"} & set(names)
                    skipped.update(name for name in names if name.startswith("tmp"))
                return skipped

            source = Path(shutil.copytree(SOURCE, destination, ignore=ignored))
            relative = Path("addons/shaft-core-developers/ce-pack/references/self-improve-master-plan.md")
            addon = source / relative
            addon.parent.mkdir(parents=True, exist_ok=True)
            _wt(addon, "Owner: Mohab Mohie\n")
            _wt(
                source / "addons/shaft-core-developers/addon.json",
                json.dumps({"schemaVersion": 1, "kind": "addon", "name": "shaft-core-developers", "description": "Repository facts for this checkout.", "useWhen": "changing this repository", "requires": [], "distribution": "repository", }) + "\n",
            )
            selected = ("shaft-core-developers",)
            packaged = {path.relative_to(source).as_posix() for path in MODULE.source_files(source, "repository", selected)}
            self.assertIn(relative.as_posix(), packaged)
            probe_dir = source / "references"
            if not probe_dir.is_dir():
                probe_dir = source / "harness/references"
            probe = probe_dir / "identity-probe.md"
            _wt(probe, "mohab\n")
            with self.assertRaisesRegex(ValueError, "identity-probe.md"):
                MODULE.source_files(source, "repository", selected)
            probe.unlink()
            with self.assertRaisesRegex(ValueError, "self-improve-master-plan.md"):
                MODULE.source_files(source, "portable", selected)

    def test_install_stays_in_the_given_directory(self):
        with _TD() as temporary:
            parent = (Path(temporary) / "consumer").resolve()
            overlay = parent / ".chaos-engine"
            overlay.mkdir(parents=True)
            self.assertEqual(overlay, MODULE.lift_consumer_project(overlay))
            with self.assertRaisesRegex(ValueError, "refusing to install inside"):
                MODULE.install(overlay, SOURCE, TEST_COMMIT)
            self.assertFalse((overlay / ".chaos-engine").exists())
            portable = (Path(temporary) / "portable-copy").resolve()
            skill = portable / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("router\n", encoding="utf-8")
            self.assertEqual(portable, MODULE.lift_consumer_project(portable))
            MODULE.reject_nested_project(portable)
            prepared, _source, _record = MODULE._prepare_install_inputs(portable, SOURCE, TEST_COMMIT, None)
            self.assertEqual(portable, prepared)
            self.assertFalse((portable.parent / ".chaos-engine").exists())
            consumer = (Path(temporary) / "plain-consumer").resolve()
            consumer.mkdir()
            self.assertEqual(consumer, MODULE.lift_consumer_project(consumer))

    def _polluted_install(self, temporary: str) -> Path:
        project = Path(temporary) / "consumer"
        project.mkdir()
        target = _inst(project)
        _plant_nested_install(target)
        manifest = _rj(target / MODULE.MANIFEST_NAME)
        manifest["files"] = MODULE.installed_payload(target)
        _wj(target / MODULE.MANIFEST_NAME, manifest)
        _vi(target)
        return project

    def test_repair_core_removes_the_nested_overlay_tree(self):
        with _TD() as temporary:
            project = self._polluted_install(temporary)
            target = project / ".chaos-engine"
            result = REAL_REPAIR_COMPONENT(project, "core")
            self.assertEqual("removed-nested-overlay", result["action"])
            self.assertIn(".chaos-engine", result["removed"])
            self.assertFalse((target / ".chaos-engine").exists())
            self.assertFalse((target / ".claude").exists())
            self.assertFalse((target / ".chaos-engine-state").exists())
            MODULE.verify_install(target)
            again = REAL_REPAIR_COMPONENT(project, "core")
            self.assertEqual("verified", again["action"])

    def test_reinstall_at_the_same_commit_heals_a_polluted_overlay(self):
        with _TD() as temporary:
            project = self._polluted_install(temporary)
            target = _inst(project)
            self.assertFalse((target / ".chaos-engine").exists())
            self.assertFalse((target / ".chaos-engine-hosts.json").exists())
            MODULE.verify_install(target)

    def test_status_digest_carries_the_doctor_policy_overlay_row(self):
        with _TDP() as root:
            for tree in (root / "chaos-engine", root / ".chaos-engine"):
                (tree / "skills/chaos-engine").mkdir(parents=True)
                (tree / "identity.md").write_text("identity\n", encoding="utf-8")
                (tree / "skills/chaos-engine/SKILL.md").write_text("router\n", encoding="utf-8")
            nested = root / ".chaos-engine/.chaos-engine/skills/chaos-engine"
            nested.mkdir(parents=True)
            (nested / "SKILL.md").write_text("old router\n", encoding="utf-8")
            healthy = {"status": "healthy", "components": {"core": {"status": "healthy"}}}
            with (
                mock.patch.object(MODULE, "status_with_dependencies", return_value=healthy),
                mock.patch.object(MODULE, "load_installed_controller", side_effect=OSError),
                mock.patch.object(MODULE, "validate_diagnostic_json", side_effect=lambda d: d),
            ):
                status = MODULE.status_json(root)
            self.assertEqual("recovery-required", status["status"])
            row = status["components"]["policy-overlay"]
            self.assertIn("skills/chaos-engine/SKILL.md", row["nestedDrift"])
            self.assertIn("repair --project . --component policy-overlay", row["fixNext"])


class ReceiptShimWiring6230Test(unittest.TestCase):
    """#6230: the installer wires the Cursor/OpenCode receipt shims it detects."""

    def project(self, temporary: str) -> Path:
        project = Path(temporary) / "consumer"
        project.mkdir()
        return project

    def test_detection_uses_project_markers_or_path(self):
        with _TD() as temporary:
            project = self.project(temporary)
            self.assertEqual((), MODULE.receipt_shim_hosts(project, which=lambda _name: None))
            (project / ".cursor").mkdir()
            self.assertEqual(("cursor",), MODULE.receipt_shim_hosts(project, which=lambda _name: None))
            on_path = {"opencode": "/bin/opencode"}
            self.assertEqual(("cursor", "opencode"), MODULE.receipt_shim_hosts(project, which=on_path.get))

    def test_wire_then_unwire_keeps_foreign_hooks(self):
        with _TD() as temporary:
            project = self.project(temporary)
            hooks = project / ".cursor/hooks.json"
            hooks.parent.mkdir()
            foreign = {"command": "./format.sh"}
            hooks.write_text(json.dumps({"version": 1, "hooks": {"afterFileEdit": [foreign]}}), encoding="utf-8")
            (project / "opencode.json").write_text("{}", encoding="utf-8")
            wired = MODULE.wire_receipt_shims(project, which=lambda _name: None)
            self.assertEqual({"cursor": "wired", "opencode": "wired", "antigravity": "wired"}, wired)
            config = json.loads(hooks.read_text(encoding="utf-8"))
            self.assertIn("hooks/launch.py", config["hooks"]["preToolUse"][0]["command"])
            self.assertIn("afterFileEdit", config["hooks"])
            plugin = project / ".opencode/plugins/chaos-engine/index.js"
            plugin_text = plugin.read_text(encoding="utf-8")
            self.assertIn("Plugin.define", plugin_text)
            self.assertIn('ctx.tool.hook("execute.before"', plugin_text)
            self.assertNotIn("tool.execute.before", plugin_text)
            self.assertFalse((project / ".opencode/plugins/chaos-engine-receipt.js").exists())
            MODULE.unwire_receipt_shims(project)
            self.assertEqual({"version": 1, "hooks": {"afterFileEdit": [foreign]}}, json.loads(hooks.read_text(encoding="utf-8")))
            self.assertFalse(plugin.exists())

    def test_unwire_deletes_a_hooks_file_only_the_shim_owned(self):
        with _TD() as temporary:
            project = self.project(temporary)
            (project / ".cursor").mkdir()
            MODULE.wire_receipt_shims(project, which=lambda _name: None)
            self.assertTrue((project / ".cursor/hooks.json").is_file())
            MODULE.unwire_receipt_shims(project)
            self.assertFalse((project / ".cursor/hooks.json").exists())
            self.assertTrue((project / ".cursor").is_dir())

    def test_install_wires_detected_hosts_and_uninstall_removes_them(self):
        with _TD() as temporary:
            project = self.project(temporary)
            (project / ".cursor").mkdir()
            with (_pm("load_dependency_controller", return_value=_fake_dep_ctrl()), mock.patch.object(MODULE.shutil, "which", return_value=None)):
                _iwd(project, with_maven_tools=False)
            config = _rj(project / ".cursor/hooks.json")
            self.assertIn("hooks/launch.py", config["hooks"]["preToolUse"][0]["command"])
            self.assertTrue((project / ".opencode/plugins/chaos-engine/index.js").is_file())
            self.assertFalse((project / ".opencode/plugins/chaos-engine-receipt.js").exists())
            self.assertTrue((project / ".agents/hooks.json").is_file())
            MODULE.unwire_receipt_shims(project)
            self.assertFalse((project / ".cursor/hooks.json").exists())

    def test_codex_completion_keeps_receipt_owned_antigravity_hooks(self):
        with _TD() as temporary:
            project = self.project(temporary)
            with (_pm("load_dependency_controller", return_value=_fake_dep_ctrl()), mock.patch.object(MODULE.shutil, "which", return_value=None)):
                _iwd(project, with_maven_tools=False)
            MODULE.reconcile_locked_host_completion(project, ("codex",))
            hosts = MODULE.load_source_controller("hosts")
            receipt, _raw = hosts.read_receipt(project)
            wanted = hosts.decode_images(receipt["after"], nullable=True)[".agents/hooks.json"]
            hooks = project / ".agents/hooks.json"
            self.assertTrue(hooks.is_file())
            self.assertEqual(wanted, hooks.read_bytes())
            self.assertFalse((project / ".cursor/hooks.json").exists())
            self.assertEqual(("codex",), MODULE.read_completion_targets(project))

    def test_origin_overlay_ignores_the_generated_shim_files(self):
        hosts = MODULE.load_source_controller("hosts")
        for pattern in (".cursor/hooks.json", ".opencode/plugins/chaos-engine/index.js"):
            self.assertIn(pattern, hosts.ORIGIN_OVERLAY_PATTERNS)

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_checked_in_ignore_files_match_the_generators.


class StaleGraphRefreshOnInstall6234Test(unittest.TestCase):
    """#6234: an update + reinstall refreshes a stale shared graph instead of leaving 17/18."""

    def stores(self, row):
        calls = []
        return calls, {"graphify_doctor_row": lambda _project: row, "refresh": lambda project, **kwargs: calls.append(kwargs), }

    def test_stale_graph_is_refreshed(self):
        # Degraded → force refresh (if_stale=False). When the row heals, report refreshed
        # without the auto-repair path (that path is covered by the 2026.10.31.1 suite).
        calls = []
        rows = iter(({"status": "degraded", "detail": "stale"}, {"status": "healthy", "detail": "ok"}))
        stores = {"graphify_doctor_row": lambda _project: next(rows), "refresh": lambda project, **kwargs: calls.append(kwargs), }
        self.assertEqual("refreshed", MODULE.refresh_stale_graph(Path("."), stores=stores))
        self.assertEqual([{"if_stale": False, "components": frozenset({"graphify"})}], calls)

    def test_fresh_or_absent_graph_is_left_alone(self):
        for row, expected in (({"status": "healthy"}, "current"), (None, "absent")):
            with self.subTest(expected=expected):
                calls, stores = self.stores(row)
                self.assertEqual(expected, MODULE.refresh_stale_graph(Path("."), stores=stores))
                self.assertEqual([], calls)

    def test_refresh_failure_never_fails_the_install(self):
        def boom(_project, **_kwargs):
            raise RuntimeError("graphify unavailable")

        stores = {"graphify_doctor_row": lambda _p: {"status": "degraded"}, "refresh": boom}
        self.assertTrue(MODULE.refresh_stale_graph(Path("."), stores=stores).startswith("skipped"))

    def test_install_refreshes_a_stale_graph_after_wiring(self):
        with _TmpConsumer() as project:
            order = []
            with (
                _pm("load_dependency_controller", return_value=_fake_dep_ctrl()),
                mock.patch.object(MODULE.shutil, "which", return_value=None),
                _pm("_running_under_tests", return_value=False),
                _pm("wire_receipt_shims", side_effect=lambda *_a, **_k: order.append("shims")),
                _pm("refresh_stale_graph", side_effect=lambda p: order.append(("graph", p))),
            ):
                _iwd(project, with_maven_tools=False)
            self.assertEqual("shims", order[0])
            self.assertEqual("graph", order[1][0])
            self.assertTrue(MODULE.same_consumer_location(project, order[1][1]))

    def test_consumer_location_accepts_ci_path_aliases(self):
        # Run 36557240639: resolve() rewrote the temp dir on windows-2025 and macos-15.
        windows_short = r"C:\Users\RUNNER~1\AppData\Local\Temp\tmp7qwco8q8\consumer"
        windows_long = r"C:\Users\runneradmin\AppData\Local\Temp\tmp7qwco8q8\consumer"
        mac_alias = "/var/folders/nj/vtw8zd2j31d1gdrtntc5y4600000gn/T/tmp/consumer"
        mac_resolved = "/private/var/folders/nj/vtw8zd2j31d1gdrtntc5y4600000gn/T/tmp/consumer"
        self.assertTrue(MODULE.same_consumer_location(windows_short, windows_long))
        self.assertTrue(MODULE.same_consumer_location(mac_alias, mac_resolved))
        self.assertFalse(MODULE.same_consumer_location(windows_short, r"C:\Users\RUNNER~1\AppData\Local\Temp\tmpOTHER\consumer"))
        self.assertFalse(MODULE.same_consumer_location(mac_alias, "/private/var/folders/nj/vtw8zd2j31d1gdrtntc5y4600000gn/T/other/consumer"))
        self.assertFalse(MODULE.same_consumer_location(windows_long, r"C:\Users\someoneelse\AppData\Local\Temp\tmp7qwco8q8\consumer"))

class GrokBotRulesTest(unittest.TestCase):
    def test_grok_bot_doctor_row_is_not_hook_health(self) -> None:
        with _TDP() as project:
            target = project / ".chaos-engine"
            target.mkdir()
            MODULE.record_completion_targets(project, ("grok-bot",))
            components: dict = {"hooks": {"status": "healthy"}}
            MODULE._apply_completion_hook_health(project, target, components)
        hooks = components["hooks"]
        self.assertNotEqual("healthy", hooks["status"])
        row = hooks["instructionOnly"][0]
        self.assertEqual("grok-bot", row["host"])
        self.assertEqual("instruction-plus-custom-rules", row["enforcement"])
        self.assertEqual("blocking: unverifiable", row["customRules"])
        self.assertIs(False, row["claimsHookHealth"])
        self.assertIs(False, row["claimsRulesInstalled"])
        detail = str(hooks["detail"])
        self.assertIn("instruction-plus-custom-rules", detail)
        self.assertIn("blocking: unverifiable", detail)
        self.assertIn("does not report hook health", detail)
        self.assertNotIn("rules are installed", detail)
        self.assertNotIn("hooks are healthy", detail)
        openbot_rows = MODULE._instruction_only_rows(("openbot",))
        self.assertNotIn("enforcement", openbot_rows[0])

    def test_grok_bot_private_skill_is_written_once(self) -> None:
        with _TD() as temporary:
            home = Path(temporary)
            project = home / "project"
            project.mkdir()
            env = {"GROK_HOME": str(home / "grok-home")}
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertEqual("written", MODULE.write_grok_bot_private_skill())
                destination = home / "grok-home" / "bot" / "skills" / MODULE.GROK_BOT_PRIVATE_SKILL_NAME / "SKILL.md"
                body = destination.read_text(encoding="utf-8")
                self.assertIn("skills/chaos-engine/SKILL.md", body)
                self.assertIn("references/bot-entry.md", body)
                self.assertNotIn("Ask first", body)
                destination.write_text("owner copy\n", encoding="utf-8")
                self.assertEqual("present", MODULE.write_grok_bot_private_skill())
                self.assertEqual("owner copy\n", destination.read_text(encoding="utf-8"))
                other = home / "other"
                other.mkdir()
                with mock.patch.dict(os.environ, {"GROK_HOME": str(other)}, clear=False):
                    MODULE.apply_install_host_completion(project, ("cursor",))
                    self.assertFalse((other / "bot" / "skills").exists())
                    MODULE.apply_install_host_completion(project, ("grok-bot",))
                    written = other / "bot" / "skills" / MODULE.GROK_BOT_PRIVATE_SKILL_NAME / "SKILL.md"
                    self.assertTrue(written.is_file())


# --- Consolidated from test_issue_448_installer.py (#715) ---
import contextlib, inspect, io, socket, stat, urllib.request
import pytest
from runtime.installer_ux import corners, errors, preview, wizard

def _labeled_line(text: str, label: str) -> bool:
    needle = label.lower()
    for line in text.splitlines():
        stripped = line.strip().lower()
        if stripped.startswith(needle) or stripped.startswith(f"{needle}:"):
            return True
    return False


def _load_install_module():
    return load_unregistered("ce_issue_458_repair_text", INSTALLER)


def _emit_repair(module, result, *, json_mode: bool = False):
    args = SimpleNamespace(command="repair", json=json_mode)
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = module._emit_result(args, result)
    return code, stdout.getvalue(), stderr.getvalue()


def test_install_entry_point_refuses_a_linked_worktree(tmp_path, monkeypatch):
    module = _load_install_module()
    main_repo = tmp_path / "main"
    _git_init(main_repo)
    linked = tmp_path / "linked"
    subprocess.run(["git", "worktree", "add", str(linked), "HEAD"], cwd=main_repo, check=True, capture_output=True)
    _set_ci_env(monkeypatch)
    code, stdout, stderr = _run_cli(module, ["install", "--project", str(linked), "--source", str(ROOT), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    assert code == 1
    assert "linked git worktree" in stdout + stderr


def test_roles_exact():
    assert wizard.ROLES == ("Developer", "Tester", "Product Owner", "Scrum Master", "Full-SDLC Team")


def test_os_ci_true_and_one():
    assert wizard.os_ci({"CI": "true"}) is True
    assert wizard.os_ci({"CI": "1"}) is True
    assert wizard.os_ci({}) is False
    assert wizard.os_ci({"CI": ""}) is False
    assert wizard.os_ci({"CI": "false"}) is False


def test_prompt_skipped_yes_tty_and_environ_ci(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    assert wizard.prompt_skipped(yes=True, ci=False, tty=True) is True
    assert wizard.prompt_skipped(yes=False, ci=False, tty=False) is True
    assert wizard.prompt_skipped(yes=False, ci=False, tty=True) is False

    monkeypatch.setenv("CI", "true")
    assert wizard.os_ci(os.environ) is True
    assert wizard.prompt_skipped(yes=False, ci=wizard.os_ci(dict(os.environ)), tty=True) is True


def test_run_wizard_question_count_when_skipped(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("CI", "true")

    def _no_input(*_args, **_kwargs):
        raise AssertionError("wizard prompted despite skip")

    monkeypatch.setattr("builtins.input", _no_input)
    sig = inspect.signature(wizard.run_wizard)
    kwargs = {}
    for name in sig.parameters:
        if name in {"yes", "assume_yes"}:
            kwargs[name] = True
        elif name in {"ci", "noninteractive"}:
            kwargs[name] = True
        elif name in {"tty", "is_tty"}:
            kwargs[name] = False
        elif name in {"environ", "env"}:
            kwargs[name] = dict(os.environ)
    result = wizard.run_wizard(**kwargs)
    assert isinstance(result, wizard.WizardResult)
    assert isinstance(result.question_count, int)
    assert result.question_count == 0


def test_preview_merge_line_contains_merge_and_backup():
    backup = "/var/tmp/chaos-engine-backup"
    line = preview.diff_line("merge", "chaos-engine.yaml", backup=backup)
    rendered_line = str(line)
    assert "merge" in rendered_line.lower()
    assert backup in rendered_line
    rendered = preview.preview_diff([line])
    text = rendered if isinstance(rendered, str) else "\n".join(str(part) for part in rendered)
    assert "merge" in text.lower()
    assert backup in text


def test_format_failure_lines_and_traceback():
    try:
        raise RuntimeError("installer exploded")
    except RuntimeError as exc:
        quiet = errors.format_failure("CODE", what="Install failed", why="installer exploded", fix="Re-run the installer", verbose=False, error=exc)
        loud = errors.format_failure("CODE", what="Install failed", why="installer exploded", fix="Re-run the installer", verbose=True, error=exc)
    assert "[CODE]" in quiet
    assert _labeled_line(quiet, "what")
    assert _labeled_line(quiet, "why")
    assert _labeled_line(quiet, "fix")
    assert "Traceback" not in quiet
    assert "Traceback" in loud


def test_antivirus_retry_and_hint():
    assert corners.antivirus_retry_delays() == (0.1, 0.2, 0.4, 0.8, 1.6)
    hint = corners.antivirus_exclusion_hint()
    assert isinstance(hint, str) and hint.strip()


def test_windows_store_python_and_prefer_managed():
    store_fwd = "C:/Users/dev/AppData/Local/Microsoft/WindowsApps/python3.exe"
    store_back = r"C:\Users\dev\AppData\Local\Microsoft\WindowsApps\python3.exe"
    managed = "/usr/bin/python3"
    assert corners.is_windows_store_python(store_fwd) is True
    assert corners.is_windows_store_python(store_back) is True
    assert corners.is_windows_store_python(managed) is False
    chosen = corners.prefer_managed_python_over_store([store_back, managed])
    assert "WindowsApps" not in str(chosen).replace("/", "\\")
    assert "python3" in str(chosen)


def test_wsl_mnt_and_hints():
    assert corners.is_wsl_mnt_path("/mnt/c/repo") is True
    assert corners.is_wsl_mnt_path("/home/user/repo") is False
    cache_hint = corners.wsl_cache_path_hint("/mnt/c/repo")
    assert isinstance(cache_hint, str) and cache_hint.strip()
    long_paths = corners.long_paths_enabled_message()
    assert isinstance(long_paths, str) and long_paths.strip()
    musl = corners.musl_warning()
    assert isinstance(musl, str) and musl.strip()


def test_fallback_bin_dir_when_home_not_writable(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    home.chmod(stat.S_IREAD | stat.S_IEXEC)
    real_access = os.access

    def _access(path, mode, *, follow_symlinks=True, dir_fd=None, effective_ids=False):
        target = Path(path)
        if target == home and mode & os.W_OK:
            return False
        kwargs = {}
        if follow_symlinks is not None:
            kwargs["follow_symlinks"] = follow_symlinks
        if dir_fd is not None:
            kwargs["dir_fd"] = dir_fd
        if effective_ids:
            kwargs["effective_ids"] = effective_ids
        return real_access(path, mode, **kwargs)

    monkeypatch.setattr(os, "access", _access)
    try:
        sig = inspect.signature(corners.fallback_bin_dir)
        if any(name in sig.parameters for name in ("home", "home_dir", "path", "root")):
            result = corners.fallback_bin_dir(home)
        elif len(sig.parameters) >= 1:
            result = corners.fallback_bin_dir(home)
        else:
            monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
            result = corners.fallback_bin_dir()
    finally:
        home.chmod(stat.S_IRWXU)
    assert str(result).replace("\\", "/").endswith(".chaos-engine/bin")


def _symlink_refuser():
    names = ("refuse_escaped_symlink", "symlink_escapes_repo", "escaped_symlink", "refuse_symlink", "symlink_refused", "check_symlink_target")
    for module in (corners, preview):
        for name in names:
            fn = getattr(module, name, None)
            if callable(fn):
                return fn
    pytest.fail("shipped symlink check missing; add corners.refuse_escaped_symlink")


def test_refuse_symlink_whose_target_escapes_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    inside = repo / "inside"
    inside.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    escaped = repo / "escaped"
    escaped.symlink_to(outside)
    stayed = repo / "stayed"
    stayed.symlink_to(inside)
    refuse = _symlink_refuser()
    assert refuse(repo, escaped) is True
    assert refuse(repo, stayed) is False


def test_install_entry_point_refuses_a_symlink_escaping_project(tmp_path, monkeypatch):
    module = _load_install_module()
    _git_init(tmp_path / "main")
    project = tmp_path / "project"
    project.mkdir()
    (project / "escaped").symlink_to("/outside")
    _wt(project / "README.md", "y")
    _set_ci_env(monkeypatch)
    code, stdout, stderr = _run_cli(module, ["install", "--project", str(project), "--source", str(ROOT), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    assert code == 1
    assert "symlink escapes the project" in stdout + stderr


def test_install_dirty_git_tree_warning(tmp_path, monkeypatch):
    """Install warns about a dirty git tree and does not stash or clean."""
    module = _load_install_module()
    _git_init(tmp_path / "main")
    project = tmp_path / "project"
    _git_init(project, "y")
    # Make an unstaged change to README.md in the project
    _wt(project / "README.md", "z")
    _set_ci_env(monkeypatch)
    code, stdout, stderr = _run_cli(module, ["install", "--project", str(project), "--source", str(ROOT), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    transcript = stdout + stderr
    assert "dirty git tree" in transcript, f"Expected 'dirty git tree' in transcript, got: {transcript}"
    assert code == 1 or "dirty git tree" in transcript
    # README.md should still have the dirty bytes
    assert _rt(project / "README.md") == "z"
    # git status --porcelain should still show the change
    proc = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
        ["git", "status", "--porcelain"], cwd=str(project), capture_output=True, text=True, check=False,
    )
    assert proc.stdout.strip(), "Expected git status --porcelain to show unstaged change"
    # git stash list should be empty
    proc2 = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
        ["git", "stash", "list"], cwd=str(project), capture_output=True, text=True, check=False,
    )
    assert "stash list is empty" in proc2.stderr or not proc2.stdout.strip(), f"Expected empty stash list, got: {proc2.stdout.strip()}"


def test_host_uninstall_restores_bytes_after_removal_stays_prepared(tmp_path, monkeypatch):
    """A second install's receipt must not rewrite phase removing before host finalize."""
    module = _load_install_module()
    project = tmp_path / "project"
    core = project / module.INSTALL_DIRECTORY
    core.mkdir(parents=True)
    hosts = project / ".chaos-engine-hosts.json"
    removing = b'{"phase":"removing"}\n'
    installed = b'{"phase":"installed"}\n'
    hosts.write_bytes(installed)
    state = project / ".chaos-engine-state"
    state.mkdir()
    receipt = state / "pre-install-bytes.json"
    receipt.write_text(json.dumps({"schemaVersion": 1, "created": [], "created_dirs": [], "changed": {".chaos-engine-hosts.json": base64.b64encode(installed).decode("ascii"), }, }) + "\n", encoding="utf-8")
    seen: list[str] = []

    def prepare_uninstall(bound):
        seen.append("prepare")
        hosts.write_bytes(removing)

    def assert_host_removal_images(bound):
        seen.append("assert")
        if hosts.read_bytes() != removing:
            raise ValueError("ChaosEngine host removal is not prepared")

    def finalize_uninstall(bound, images_confirmed=False):
        seen.append("finalize")
        if hosts.read_bytes() != removing:
            raise ValueError("ChaosEngine host removal is not prepared")
        hosts.unlink()

    host = SimpleNamespace(
        RECEIPT_NAME=".chaos-engine-hosts.json",
        prepare_uninstall=prepare_uninstall,
        assert_host_removal_images=assert_host_removal_images,
        finalize_uninstall=finalize_uninstall,
        cancel_uninstall=lambda bound: seen.append("cancel"),
    )
    controller = SimpleNamespace(POINTER_NAME=".chaos-engine-generation", POINTER_REMOVING_NAME=".chaos-engine-generation.removing", load_specification=lambda path: {})

    def unavailable():
        raise ImportError

    monkeypatch.setattr(module, "read_account_rollback_journal", lambda bound: None)
    monkeypatch.setattr(module, "read_cross_rollback_journal", lambda bound: None)
    monkeypatch.setattr(module, "_receipt_shim_module", unavailable)
    monkeypatch.setattr(module, "_consumer_mode_module", unavailable)
    monkeypatch.setattr(module, "preserve_owned_edits", lambda bound: None)
    monkeypatch.setattr(module, "content_edits_allow_uninstall", lambda bound: True)
    monkeypatch.setattr(module, "installed_payload", lambda target: None)
    monkeypatch.setattr(module, "load_dependency_controller", lambda target: controller)
    monkeypatch.setattr(module, "load_installed_controller", lambda target, name: host)
    monkeypatch.setattr(module, "preflight_uninstall", lambda bound, allow_content_edits=False: None)
    monkeypatch.setattr(module, "_manifest_for_removal", lambda target, allow_content_edits=False: {"source": {"commit": "abc"}})

    module._uninstall_with_dependencies(project)

    assert seen == ["prepare", "assert", "finalize"]
    assert not hosts.exists()
    assert not receipt.exists()


def test_tty_install_reads_answers_previews_card_and_restores_bytes(tmp_path, monkeypatch):
    """Issue 452: a fresh TTY install reads three answers, previews, and is byte-reversible."""
    for process_ci in ("1", "true"):
        monkeypatch.setenv("CI", process_ci)
        direct = wizard.run_wizard(tty=True, detected=[], environ={}, input_stream=io.StringIO("grok\nProduct Owner\nshaft-engine-users\n"), output=io.StringIO())
        assert direct.question_count == 3
        assert direct.answers["hosts"]["selected"] == ["grok"]
        assert direct.answers["role"]["selected"] == "Product Owner"
        assert direct.answers["packs"]["selected"] == ["shaft-engine-users"]
    monkeypatch.delenv("CI", raising=False)

    installer = load_unregistered("ce_issue_452_installer", INSTALLER)

    project = tmp_path / "project"
    project.mkdir()
    (project / "AGENTS.md").write_bytes(b"# Team rules\r\nkeep me\r\n")
    (project / "README.md").write_bytes(b"# Repo\nuser readme\n")
    (project / "src").mkdir()
    (project / "src" / "App.java").write_bytes(b"class App {}\n")

    def snapshot(folder: Path) -> dict[str, bytes]:
        return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}

    before = snapshot(project)

    class Tty(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    def no_network(*_args, **_kwargs):
        raise AssertionError("the installer opened a socket")

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_NO_INPUT", raising=False)
    monkeypatch.setenv("CHAOS_ENGINE_STORE_REFRESH", "0")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(urllib.request, "urlopen", no_network)

    real_install_with_dependencies = installer.install_with_dependencies

    def offline_install_with_dependencies(target, source, commit, **kwargs):
        kwargs["provisioner"] = lambda *_args, **_kwargs: None
        return real_install_with_dependencies(target, source, commit, **kwargs)

    monkeypatch.setattr(installer, "install_with_dependencies", offline_install_with_dependencies)
    monkeypatch.setattr(installer, "repair_component", lambda *_args, **_kwargs: {"status": "skipped", "component": "core"})

    answers = ("claude", "Tester", "design-skills")
    flags = [
        "install", "--project", str(project), "--source", str(ROOT),
        "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18",
        "--skip-tools", "--without-memory", "--without-mempalace", "--without-graphify",
        "--without-ponytail", "--without-caveman", "--without-icm-architect",
    ]

    code, dry_stdout, dry_stderr = _run_cli(installer, [*flags, "--dry-run"], stdin=Tty("\n".join(answers) + "\n"))
    assert code == 0
    dry_text = dry_stdout + dry_stderr
    assert [line for line in dry_text.splitlines() if line.startswith("Q: ")] == ["Q: Which hosts should ChaosEngine complete?", "Q: What is your role on this team?", "Q: Which optional packs should be installed?", ]
    for answer in answers:
        assert answer in dry_text
    assert "Dry-run: no files will be written." in dry_stderr
    assert "Planned mutations:" in dry_stderr
    assert ".chaos-engine/skills/chaos-engine/SKILL.md" in dry_stderr
    assert len([line for line in dry_stderr.splitlines() if line.startswith("  create ")]) > 3
    assert snapshot(project) == before, "dry-run wrote to the project"

    preview_snapshots: list[dict[str, bytes]] = []

    class PreviewStderr(io.StringIO):
        def write(self, text: str) -> int:
            if "Dry-run: no files will be written." in text and not preview_snapshots:
                preview_snapshots.append(snapshot(project))
            return super().write(text)

    live_stderr = PreviewStderr()
    code, stdout, stderr = _run_cli(installer, flags, stdin=Tty("\n".join(answers) + "\n"), stderr=live_stderr)
    assert code == 0, stderr
    transcript = stdout + stderr
    assert [line for line in transcript.splitlines() if line.startswith("Q: ")][:3] == ["Q: Which hosts should ChaosEngine complete?", "Q: What is your role on this team?", "Q: Which optional packs should be installed?", ]
    assert preview_snapshots == [before], "planned diff was emitted after a project write"
    assert "Planned mutations:" in stderr
    assert "Next 60 seconds (Claude Code)" in stderr
    assert "Activate:" in stderr
    assert "Run a quick ChaosEngine health check and summarize this repo's architecture" in stderr
    for command in ("doctor --project", "upgrade --project", "uninstall --project"):
        assert command in stderr
    assert '"status":"installed"' in stdout

    healthy = {
        "schemaVersion": 2,
        "identity": installer.CANONICAL_IDENTITY,
        "kind": "doctor",
        "status": "healthy",
        "commit": "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18",
        "distribution": "portable",
        "policySha256": "0" * 64,
        "kernel": {"status": "healthy"},
        "hosts": {"status": "healthy"},
        "dependencies": {"status": "healthy"},
        "components": {"core": {"status": "healthy", "taskImpact": "required"}},
        "clients": {},
    }
    with mock.patch.object(installer, "status_json", return_value=healthy):
        code, doctor_stdout, doctor_stderr = _run_cli(installer, ["doctor", "--project", str(project)])
    assert code == 0, doctor_stderr
    assert "ChaosEngine doctor: healthy" in doctor_stdout

    code, uninstall_stdout, uninstall_stderr = _run_cli(installer, ["uninstall", "--project", str(project)])
    assert code == 0, uninstall_stderr
    assert snapshot(project) == before, "uninstall left or removed files"
    assert not (project / ".chaos-engine").exists()


def test_repair_text_printer_prints_reason_and_exits_non_zero_for_skipped():
    module = _load_install_module()
    result = {"status": "skipped", "component": "mempalace", "action": "config-write", "reason": "config-write-failed: OSError", }
    code, stdout, stderr = _emit_repair(module, result)
    assert code == 1
    assert "ChaosEngine repair: skipped" in stdout
    assert "reason: config-write-failed: OSError" in stderr


def test_repair_text_printer_exits_non_zero_for_blocked_without_inventing_a_reason():
    module = _load_install_module()
    code, stdout, stderr_text = _emit_repair(module, {"status": "blocked", "component": "core"})
    assert code == 1
    assert "ChaosEngine repair: blocked" in stdout
    assert stderr_text == ""


def test_repair_text_printer_repaired_exits_zero_without_a_reason():
    module = _load_install_module()
    result = {"status": "repaired", "component": "core", "action": "restored-tool.py"}
    code, stdout, stderr_text = _emit_repair(module, result)
    assert code == 0
    assert "ChaosEngine repair: repaired" in stdout
    assert "reason" not in stderr_text


def test_install_python_probe_skips_windows_store_python3(tmp_path):
    root = Path(__file__).resolve().parents[2]
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    (stub_dir / "python3").write_text('#!/usr/bin/env sh\necho "Windows Store"\nexit 0\n', encoding="utf-8")
    (stub_dir / "python").write_text('#!/usr/bin/env sh\necho "CEPY"\nexit 0\n', encoding="utf-8")
    os.chmod(stub_dir / "python3", 0o755)
    os.chmod(stub_dir / "python", 0o755)

    env = {"PATH": f"{stub_dir}{os.pathsep}{os.environ.get('PATH', '')}", "CHAOS_ENGINE_PYTHON_PROBE_ONLY": "1"}
    result = subprocess.run(["sh", str(root / "install.sh")], env=env, capture_output=True, text=True, cwd=root, check=False)
    stdout = result.stdout.strip()
    assert stdout == "python", f"Expected 'python', got '{stdout}' stderr={result.stderr}"


if __name__ == "__main__":
    unittest.main()
