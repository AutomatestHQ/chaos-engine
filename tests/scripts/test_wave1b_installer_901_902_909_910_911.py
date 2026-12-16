"""Wave 1B (#901, #902, #909 consumer/install, #910, #911) regression tests."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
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

from runtime.repo_layout import installer_entry, runtime_root  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def _git_init_commit(repo: Path) -> None:
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Tester")
    (repo / "README.md").write_text("demo\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")


def _head_sha() -> str:
    return _git(ROOT, "rev-parse", "HEAD").stdout.strip()


def _clean_source_copy(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        capture_output=True,
        check=True,
    ).stdout
    for raw in listed.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8")
        src = ROOT / rel
        if not src.is_file() or src.is_symlink():
            continue
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
    return dest


class _FakeTty(io.StringIO):
    encoding = "utf-8"

    def isatty(self) -> bool:
        return True


class _AccountDepsShim:
    def __init__(self, controller):
        self._controller = controller

    def __getattr__(self, name):
        return getattr(self._controller, name)

    def install_account_dependencies(self, project, _specification, **_kwargs):
        receipt = {
            "schemaVersion": 2,
            "scope": "user",
            "components": {
                name: {"status": "healthy", "action": "reused"}
                for name in ("uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7")
            },
            "commands": {
                name: str(Path(sys.executable).resolve())
                for name in ("python3", "node", "memory-mcp", "mempalace-mcp")
            },
        }
        (Path(project) / ".chaos-engine-dependencies.json").write_text(
            json.dumps(receipt), encoding="utf-8"
        )
        return receipt


class Wave1B911Tests(unittest.TestCase):
    def test_upgrade_preserves_catalog_and_project_local_addons(self) -> None:
        install_mod = _load("w1b_install_911_addons", installer_entry(ROOT, "install.py"))
        commit1 = "1" * 40
        commit2 = "2" * 40
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            project = root / "proj"
            project.mkdir()
            _git_init_commit(project)

            source = _clean_source_copy(root / "ce-source")

            # Create a project-local external add-on staged via CHAOS_ENGINE_ADDON_PATHS
            ext_addons = root / "ext_addons"
            local_pack = ext_addons / "local-custom-pack"
            local_pack.mkdir(parents=True)
            (local_pack / "addon.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "kind": "addon",
                        "name": "local-custom-pack",
                        "version": "1.0.0",
                        "description": "Test project-local custom add-on",
                        "useWhen": "Testing upgrade add-on preservation",
                    }
                ),
                encoding="utf-8",
            )
            (local_pack / "SKILL.md").write_text("# local custom pack\n", encoding="utf-8")

            env = {**os.environ, "CHAOS_ENGINE_ADDON_PATHS": str(ext_addons)}
            with mock.patch.dict(os.environ, env, clear=True):
                planned, addons = install_mod.plan_install(
                    project, source, requested={"design-skills", "local-custom-pack"}
                )
                install_mod.install(
                    project, source, commit1, distribution=planned, addons=addons
                )

            self.assertTrue((project / ".chaos-engine/addons/design-skills/addon.json").is_file())
            self.assertTrue((project / ".chaos-engine/addons/local-custom-pack/addon.json").is_file())
            manifest_before = json.loads(
                (project / ".chaos-engine/manifest.json").read_text(encoding="utf-8")
            )
            self.assertIn("addons/design-skills/addon.json", manifest_before.get("files", {}))
            self.assertIn("addons/local-custom-pack/addon.json", manifest_before.get("files", {}))

            # Now run guided upgrade WITHOUT CHAOS_ENGINE_ADDON_PATHS set (simulates official upgrade)
            clean_env = {k: v for k, v in os.environ.items() if k != "CHAOS_ENGINE_ADDON_PATHS"}
            stderr = io.StringIO()
            args = SimpleNamespace(
                project=project,
                source=source,
                commit=commit2,
                instructions_mode=None,
                scope="project",
                no_input=True,
                dry_run=False,
                allow_dirty=False,
                force_replace_source_tree=False,
                include_local=False,
                config_path=None,
            )
            with mock.patch.dict(os.environ, clean_env, clear=True), contextlib.redirect_stderr(stderr):
                with mock.patch.object(install_mod, "_repair_graphify_extra_after_upgrade"):
                    with mock.patch.object(install_mod, "_rebind_contract_drift"):
                        install_mod._run_guided_upgrade(args)

            self.assertTrue((project / ".chaos-engine/addons/design-skills/addon.json").is_file())
            self.assertTrue((project / ".chaos-engine/addons/local-custom-pack/addon.json").is_file())
            self.assertIn("addon kept: local-custom-pack", stderr.getvalue())
            manifest_after = json.loads(
                (project / ".chaos-engine/manifest.json").read_text(encoding="utf-8")
            )
            self.assertIn("addons/design-skills/addon.json", manifest_after.get("files", {}))
            self.assertIn("addons/local-custom-pack/addon.json", manifest_after.get("files", {}))

    def test_url_source_rejected_for_upgrade_init_and_install(self) -> None:
        install_mod = _load("w1b_install_911_url", installer_entry(ROOT, "install.py"))
        for bad in (
            "https://github.com/ShaftHQ/chaosengine-harness",
            Path("https://github.com/ShaftHQ/chaosengine-harness"),
            "http://example.com/repo",
            "ssh://git@github.com/ShaftHQ/chaosengine-harness.git",
            "git://github.com/ShaftHQ/chaosengine-harness.git",
            "file:///tmp/chaosengine-harness",
            "git@github.com:ShaftHQ/chaosengine-harness.git",
        ):
            with self.assertRaises(ValueError) as ctx:
                install_mod.normalize_install_source(bad)
            msg = str(ctx.exception)
            self.assertIn("local directory path", msg)
            self.assertNotIn("must be disjoint", msg)

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            _git_init_commit(proj)
            sha = _head_sha()
            for cmd_args in (
                ["upgrade", "--project", str(proj), "--source", "https://github.com/ShaftHQ/chaosengine-harness", "--yes"],
                ["upgrade", "--project", str(proj), "--source", "https://github.com/ShaftHQ/chaosengine-harness", "--commit", sha, "--yes"],
                ["init", "--project", str(proj), "--role", "tester", "--tool", "claude", "--yes", "--source", "git@github.com:ShaftHQ/chaosengine-harness.git"],
                ["install", "--project", str(proj), "--source", "https://github.com/ShaftHQ/chaosengine-harness", "--commit", sha, "--skip-tools"],
            ):
                proc = subprocess.run(
                    [sys.executable, str(installer_entry(ROOT, "install.py")), *cmd_args],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                self.assertNotEqual(0, proc.returncode, cmd_args)
                combined = proc.stdout + proc.stderr
                self.assertIn("local directory path", combined)
                self.assertNotIn("must be disjoint", combined)
                self.assertNotIn("pin-required", combined)


class Wave1B910Tests(unittest.TestCase):
    def test_fresh_clone_of_tracked_overlay_passes_verify_and_aborted_still_fails(self) -> None:
        install_mod = _load("w1b_install_910", installer_entry(ROOT, "install.py"))
        sha = _head_sha()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = _clean_source_copy(root / "ce-source")
            repo_a = root / "repoA"
            repo_a.mkdir()
            _git_init_commit(repo_a)

            orig_loader = install_mod.load_dependency_controller
            with mock.patch.object(
                install_mod,
                "load_dependency_controller",
                side_effect=lambda r: _AccountDepsShim(orig_loader(r)),
            ):
                install_mod.install_with_dependencies(repo_a, source, sha)

            _git(repo_a, "add", "-A")
            commit = _git(repo_a, "commit", "-qm", "commit tracked overlay")
            self.assertEqual(0, commit.returncode, commit.stderr)

            repo_b = root / "repoB"
            cloned = _git(root, "clone", "-q", str(repo_a), str(repo_b))
            self.assertEqual(0, cloned.returncode, cloned.stderr)
            self.assertFalse((repo_b / ".chaos-engine-hosts.json").exists())
            self.assertFalse((repo_b / ".chaos-engine-dependencies.json").exists())

            # assert-justified: simplifying debug snippet to direct product check
            target_b = repo_b / ".chaos-engine"
            manifest_b = install_mod.try_verify_install(target_b)
            self.assertIsNotNone(manifest_b)
            self.assertTrue(install_mod._core_tracked_in_git(repo_b))
            self.assertFalse(install_mod._has_provision_journal(repo_b))
            self.assertTrue(install_mod._committed_host_adapters_intact(repo_b, target_b, manifest_b))
            self.assertTrue(install_mod.fresh_tracked_overlay_without_hosts_receipt(repo_b))
            self.assertFalse(install_mod.orphan_core_without_hosts_receipt(repo_b))

            home_iso = root / "home"
            home_iso.mkdir()
            verify_env = {
                **os.environ,
                "HOME": str(home_iso),
                "USERPROFILE": str(home_iso),
                "XDG_DATA_HOME": str(home_iso / ".local" / "share"),
                "XDG_CONFIG_HOME": str(home_iso / ".config"),
                "XDG_STATE_HOME": str(home_iso / ".local" / "state"),
                "CHAOS_ENGINE_USER_HOME": str(home_iso),
            }
            proc = subprocess.run(
                [sys.executable, str(repo_b / ".chaos-engine/install.py"), "verify", "--project", str(repo_b)],
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                env=verify_env,
                timeout=120,
                check=False,
            )
            self.assertEqual(0, proc.returncode, proc.stderr + proc.stdout)
            self.assertIn("verify: ok", proc.stdout)
            self.assertIn("repair --project . --component hosts", proc.stderr)

            # Regression 1: missing/drifted committed host adapter triggers fail-closed needs-repair
            (repo_b / ".claude/settings.json").unlink()
            self.assertFalse(install_mod.fresh_tracked_overlay_without_hosts_receipt(repo_b))
            self.assertTrue(install_mod.orphan_core_without_hosts_receipt(repo_b))
            status = install_mod.missing_hosts_receipt_recovery_status(repo_b)
            self.assertIn("fresh checkout without local host receipt", status["components"]["hosts"]["detail"])
            proc_drift = subprocess.run(
                [sys.executable, str(repo_b / ".chaos-engine/install.py"), "verify", "--project", str(repo_b)],
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                env=verify_env,
                timeout=120,
                check=False,
            )
            self.assertEqual(1, proc_drift.returncode)
            self.assertIn("needs-repair: hosts", proc_drift.stderr)

            # Restore .claude/settings.json, then test journal present -> fails closed with kept core wording
            _git(repo_b, "checkout", "--", ".claude/settings.json")
            self.assertTrue(install_mod.fresh_tracked_overlay_without_hosts_receipt(repo_b))
            journal = repo_b / ".chaos-engine-account-rollback"
            journal.mkdir()
            (journal / "journal.json").write_text("{}", encoding="utf-8")
            self.assertFalse(install_mod.fresh_tracked_overlay_without_hosts_receipt(repo_b))
            self.assertTrue(install_mod.orphan_core_without_hosts_receipt(repo_b))
            status_j = install_mod.missing_hosts_receipt_recovery_status(repo_b)
            self.assertIn("kept core after a provision failure", status_j["components"]["hosts"]["detail"])
            shutil.rmtree(journal)

            # Regression 3: untracked .chaos-engine/ -> fails closed
            _git(repo_b, "rm", "-rq", "--cached", ".chaos-engine")
            self.assertFalse(install_mod.fresh_tracked_overlay_without_hosts_receipt(repo_b))
            self.assertTrue(install_mod.orphan_core_without_hosts_receipt(repo_b))


class Wave1B909Tests(unittest.TestCase):
    def test_consumer_write_exclude_omits_tracked_core_and_cleans_stale_pattern(self) -> None:
        consumer = _load("w1b_consumer_909", runtime_root(ROOT) / "consumer_mode.py")
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _git_init_commit(repo)

            # Untracked core: /.chaos-engine/ SHOULD be in info/exclude
            exclude_path = consumer.exclude_file(repo)
            assert exclude_path is not None
            consumer.write_exclude(repo, ["AGENTS.md"])
            self.assertIn("/.chaos-engine/", exclude_path.read_text(encoding="utf-8"))

            # Now track .chaos-engine/ in git (force past stale exclude)
            core_file = repo / ".chaos-engine/runtime/existing.py"
            core_file.parent.mkdir(parents=True)
            core_file.write_text("# tracked\n", encoding="utf-8")
            add_res = _git(repo, "add", "-f", ".chaos-engine/runtime/existing.py")
            self.assertEqual(0, add_res.returncode, add_res.stderr)
            commit_res = _git(repo, "commit", "-qm", "track core")
            self.assertEqual(0, commit_res.returncode, commit_res.stderr)

            # Refresh exclude block -> /.chaos-engine/ must be removed
            consumer.write_exclude(repo, ["AGENTS.md"])
            exclude_text = exclude_path.read_text(encoding="utf-8")
            self.assertNotIn("/.chaos-engine/", exclude_text)
            self.assertIn("/.chaos-engine-*", exclude_text)

            # Newly added file under .chaos-engine/runtime/ must appear in git status
            new_mod = repo / ".chaos-engine/runtime/new_mod.py"
            new_mod.write_text("# new module\n", encoding="utf-8")
            status = _git(repo, "status", "--porcelain", "--untracked-files=all").stdout
            self.assertIn(".chaos-engine/runtime/new_mod.py", status)


class Wave1B901And902Tests(unittest.TestCase):
    def test_mempalace_file_and_broken_symlink_collisions_set_aside_before_cli(self) -> None:
        deps = _load("w1b_deps_902", runtime_root(ROOT) / "dependencies.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Case 1: non-git project with regular file at .chaos-engine-state/mempalace
            plain = root / "plain"
            plain.mkdir()
            state = plain / ".chaos-engine-state"
            state.mkdir()
            palace_file = state / "mempalace"
            palace_file.write_text("legacy-file-artifact", encoding="utf-8")

            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                cli = deps.mempalace_project_cli("/tools/mempalace", "init", plain)
                prepared = deps.prepare_mempalace_project_target(plain)
            self.assertIn("--palace", cli)
            self.assertTrue(prepared.is_dir())
            self.assertTrue((prepared / "sqlite_exact.sqlite3").is_file())
            backups = list(state.glob("mempalace.pre-dir-backup.*"))
            self.assertEqual(1, len(backups))
            self.assertEqual("legacy-file-artifact", backups[0].read_text(encoding="utf-8"))
            self.assertIn("moved colliding MemPalace path", stderr.getvalue())

            # Case 2: git repo with dangling symlink at .git/chaos-engine/mempalace (#902)
            if os.name != "nt" and hasattr(os, "symlink"):
                git_repo = root / "git_repo"
                git_repo.mkdir()
                _git_init_commit(git_repo)
                ce_git = git_repo / ".git/chaos-engine"
                ce_git.mkdir(parents=True)
                dangling = ce_git / "mempalace"
                os.symlink(root / "nonexistent-share/mempalace", dangling)
                self.assertTrue(os.path.lexists(dangling))
                self.assertFalse(dangling.is_dir())

                stderr_git = io.StringIO()
                with contextlib.redirect_stderr(stderr_git):
                    prepared_git = deps.prepare_mempalace_project_target(git_repo)
                self.assertTrue(prepared_git.is_dir())
                self.assertFalse(os.path.islink(prepared_git))
                self.assertTrue((prepared_git / "sqlite_exact.sqlite3").is_file())
                self.assertEqual(1, len(list(ce_git.glob("mempalace.pre-dir-backup.*"))))

                # Also verify set_aside_mempalace_index handles dangling symlink cleanly
                shutil.rmtree(prepared_git)
                os.symlink(root / "missing-target-2", prepared_git)
                aside = deps.set_aside_mempalace_index(git_repo)
                self.assertIsNotNone(aside)
                self.assertFalse(os.path.lexists(prepared_git))

            # Case 3: unmanaged ancestor is non-dir -> fails fast before mempalace CLI
            blocked = root / "not_a_dir"
            blocked.write_text("file", encoding="utf-8")
            with self.assertRaises(RuntimeError) as ctx:
                deps.mempalace_project_cli("/tools/mempalace", "init", blocked)
            self.assertIn("ancestor is not a directory", str(ctx.exception))

    def test_sanitized_error_preserves_project_and_home_paths(self) -> None:
        boot = _load("w1b_boot_901_redact", installer_entry(ROOT, "bootstrap.py"))
        ce_ui = _load("w1b_ce_ui_901", runtime_root(ROOT) / "ce_ui.py")
        with tempfile.TemporaryDirectory() as td:
            project = Path(td) / "hrsd-automation-tests"
            project.mkdir()
            target = project / ".git/chaos-engine/mempalace"
            err = FileExistsError(17, "File exists", str(target))

            cause = boot.one_line_cause(err, root=project)
            redacted = ce_ui.redact(f"FileExistsError: [Errno 17] File exists: '{target}'", root=project)
            self.assertIn("<project>/.git/chaos-engine/mempalace", cause)
            self.assertIn("<project>/.git/chaos-engine/mempalace", redacted)
            self.assertNotIn("'[path]'", cause)
            self.assertNotIn("'[path]'", redacted)

            home_err = FileExistsError(17, "File exists", "/home/alice/.mempalace/palace")
            home_cause = boot.one_line_cause(home_err, root=project)
            self.assertIn("<home>/.mempalace/palace", home_cause)
            self.assertNotIn("alice", home_cause)
            self.assertNotIn("'[path]'", home_cause)

    def test_rollback_renders_strictly_after_failed_step_and_tmux_dedup_header(self) -> None:
        boot = _load("w1b_boot_901_ui", installer_entry(ROOT, "bootstrap.py"))
        with tempfile.TemporaryDirectory() as td:
            project = Path(td) / "proj"
            project.mkdir()
            _git_init_commit(project)

            # 1. Rollback render order (log mode + reporter operations order)
            stream = io.StringIO()
            env = {"TERM": "xterm-256color", "COLUMNS": "80"}
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
                boot.threading.Thread, "start", lambda self: None
            ):
                rep = boot.InstallReporter(stream=stream, clock=lambda: 1.0, environ=env)
                rep.announce(project, "ShaftHQ/chaosengine-harness", "main")
                rep.start("Check project", remaining=("Install tools",))
                rep.complete("Check project", remaining=("Install tools",))
                rep.start("Install tools", remaining=())
                # Simulate failure before rollback (matching bootstrap_parts/05.py)
                rep.fail("FileExistsError: [Errno 17] File exists: '<project>/.git/chaos-engine/mempalace'")
                fake_rb = SimpleNamespace(restored=2, removed=0)
                fake_backup = SimpleNamespace(backup_dir=project / ".chaos-engine-state/backup-1")
                fake_mod = SimpleNamespace(restore_install_backup=lambda _d: fake_rb)
                boot._run_install_rollback(
                    project,
                    {"backup": fake_backup, "backup_mod": fake_mod},
                    RuntimeError("boom"),
                    reporter=rep,
                )
                rep.close()

            out = stream.getvalue()
            fail_idx = out.index("FAIL  Install tools")
            rb_idx = out.index("DONE  Roll back")
            self.assertLess(fail_idx, rb_idx)
            self.assertEqual(
                ["Check project", "Install tools", "Roll back"],
                rep._operations(),
            )

            # 2. tmux deduplicates Project/Source header and Check project
            tmux_stream = _FakeTty()
            tmux_env = {
                "TERM": "tmux-256color",
                "TMUX": "/tmp/tmux-1000/default,1,0",
                "COLUMNS": "80",
            }
            with mock.patch.dict(os.environ, tmux_env, clear=True), mock.patch.object(
                boot.threading.Thread, "start", lambda self: None
            ):
                tmux_rep = boot.InstallReporter(stream=tmux_stream, clock=lambda: 1.0, environ=tmux_env)
                self.assertFalse(tmux_rep.cursor)
                tmux_rep.announce(project, "ShaftHQ/chaosengine-harness", "main")
                tmux_rep.start("Check project", remaining=("Resolve source",))
                tmux_rep.note_substep("Check project", "project")
                tmux_rep.complete("Check project", remaining=("Resolve source",))
                tmux_rep.start("Resolve source", remaining=())
                tmux_rep.note_commit("a" * 40)
                tmux_rep.complete("Resolve source", remaining=())
                tmux_rep.close()

            tmux_out = tmux_stream.getvalue()
            self.assertEqual(1, tmux_out.count("Project"))
            self.assertEqual(1, tmux_out.count("Source"))
            self.assertEqual(1, tmux_out.count("Commit"))
            self.assertEqual(1, tmux_out.count("Check project"))


if __name__ == "__main__":
    unittest.main()
