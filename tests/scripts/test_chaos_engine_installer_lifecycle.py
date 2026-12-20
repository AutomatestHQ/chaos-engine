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
    C2,
    C3,
    ChaosEngineDependenciesRunner,
    ChaosEngineInstallerBase,
    MODULE,
    SOURCE,
    TEST_COMMIT,
    _BK,
    _CE,
    _HST_J,
    _RT_DIR,
    _SK,
    _TD,
    _TDP,
    _TX,
    _TmpConsumer,
    _consumer,
    _cs,
    _dep_provision,
    _harness_tree,
    _hosts,
    _inst,
    _iwd,
    _iwd_noop,
    _load_dep,
    _pm,
    _rb,
    _rj,
    _rt,
    _st,
    _st_c,
    _un,
    _uwd,
    _vi,
    _wt,
    copy_source,
    manifest_path,
    tree_digest,
)


class ChaosEngineInstallerLifecycleTest(ChaosEngineInstallerBase):
    def test_default_uninstall_removes_an_owned_dependency_runtime(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            _uwd(project)

            self._no((project / _CE).exists())
            self._no((project / _RT_DIR).exists())

    def test_default_uninstall_restores_host_files_and_configs(self):
        with _TmpConsumer() as project:
            (project / "AGENTS.md").write_bytes(b"user instructions\r\n")
            _wt(project / ".mcp.json", json.dumps({"mcpServers": {"other": {"command": "other"}}}) + "\n")
            before_agents = (project / "AGENTS.md").read_bytes()
            before_mcp = (project / ".mcp.json").read_bytes()

            _iwd_noop(project)
            _uwd(project)

            self._eq(before_agents, (project / "AGENTS.md").read_bytes())
            self._eq(before_mcp, (project / ".mcp.json").read_bytes())
            self._no((project / _HST_J).exists())
            self._no((project / _SK).exists())

    def test_uninstall_checks_restored_images_before_unwiring_chaos_only_hooks(self):
        # A chaos-only .agents/hooks.json recorded as the before image is restored
        # by prepare, then unlinked by unwire. The byte check must run first.
        with _TmpConsumer() as project:
            _iwd_noop(project)
            hosts = _hosts(project)
            receipt, raw = hosts.read_receipt(project)
            after = receipt["after"][".agents/hooks.json"]
            self.assertIsInstance(after, str)
            document = json.loads(base64.b64decode(after))
            self._eq({"chaos-engine"}, set(document))
            receipt["before"][".agents/hooks.json"] = after
            hosts.write_receipt(project, receipt, raw)

            _uwd(project)

            self._no((project / _CE).exists())
            self._no((project / _HST_J).exists())

    def test_core_uninstall_collision_is_preflighted_before_runtime_removal(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            _wt(project / MODULE.UNINSTALL_ARCHIVE_NAME, "mine")
            with self._rr(ValueError, "archive"):
                _uwd(project)

            self._ok((project / _CE).exists())
            self._ok((project / _RT_DIR).exists())

    def test_uninstall_never_executes_a_drifted_dependency_controller(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            sentinel = project / "executed.txt"
            controller = installed / "runtime/dependencies.py"
            _wt(controller, _rt(controller) + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n")

            with self._rr(ValueError, "ownership drift"):
                _uwd(project)

            self._no(sentinel.exists())

    def test_late_core_uninstall_failure_restores_prepared_runtime(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            with _pm("uninstall", side_effect=RuntimeError("changed")):
                with self._rr(RuntimeError, "changed"):
                    _uwd(project)

            self._ok((project / _CE).exists())
            self._ok((project / _RT_DIR).exists())
            self._no((project / f"{_RT_DIR}.removing").exists())

    def test_dependency_cancel_failure_does_not_skip_host_cancel(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            real_controller = MODULE.load_dependency_controller(project / _CE)
            real_controller.cancel_remove = mock.Mock(side_effect=RuntimeError("cancel failed"))
            with _pm("load_dependency_controller", return_value=real_controller):
                with _pm("uninstall", side_effect=RuntimeError("core failed")):
                    with self.assertRaises(Exception):
                        _uwd(project)

            self._eq("healthy", _hosts(project).verify(project, core_commit=TEST_COMMIT)["status"])

    def test_absent_core_retry_finishes_owned_runtime_and_tombstone(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / _RT_DIR
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
            removing = project / f"{_RT_DIR}.removing"
            shutil.copytree(runtime, removing)

            _uwd(project)

            self._no(runtime.exists())
            self._no(removing.exists())

    def test_absent_core_retry_respects_the_dependency_runtime_lock(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / _RT_DIR
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))

            with dependency_module.runtime_lock(runtime):
                with self._rr(RuntimeError, "already running"):
                    _uwd(project)

            self._ok(runtime.exists())

    def test_absent_core_invalid_journal_fails_before_runtime_removal(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / _RT_DIR
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
            _wt(project / MODULE.JOURNAL_NAME, "{invalid")

            with self._rr(ValueError, "journal"):
                _uwd(project)

            self._ok(runtime.exists())

    def test_absent_core_with_unprepared_hosts_fails_before_runtime_removal(self):
        with _TmpConsumer() as project:
            runtime = project / _RT_DIR
            _iwd(project, provisioner=_dep_provision())
            shutil.rmtree(project / _CE)

            with self._rr(ValueError, "host removal"):
                _uwd(project)

            self._ok(runtime.exists())
            self._ok((project / _HST_J).exists())

    def test_source_and_project_trees_must_be_disjoint(self):
        with _TDP() as root:
            source = _cs(root)
            nested_project = source / "consumer"
            nested_project.mkdir()
            with self._rr(ValueError, "disjoint"):
                MODULE.install(nested_project, source, TEST_COMMIT)
            with self._rr(ValueError, "disjoint"):
                MODULE.install(source, source, TEST_COMMIT)
            outer_project = root / "outer-project"
            outer_project.mkdir()
            nested_source = copy_source(outer_project / "portable-source")
            with self._rr(ValueError, "disjoint"):
                MODULE.install(outer_project, nested_source, TEST_COMMIT)

    def test_status_and_same_commit_install_are_read_only(self):
        with _TD() as temporary:
            project = Path(temporary) / "مشروع consumer"
            project.mkdir()
            installed = _inst(project)
            before = tree_digest(project)

            status = _st(project)
            same = _inst(project)

            self._eq("healthy", status["status"])
            self._eq(TEST_COMMIT, status["commit"])
            self._eq(installed, same)
            self._eq(before, tree_digest(project))
            self._no((project / _BK).exists())

    def test_update_and_rollback_swap_only_verified_trees(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            old_digest = tree_digest(MODULE.install(project, source, TEST_COMMIT))
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")

            MODULE.install(project, source, C2)
            self._ne(old_digest, tree_digest(project / _CE))
            self._eq(C2, _st_c(project))

            _rb(project)
            self._eq(old_digest, tree_digest(project / _CE))
            self._eq(TEST_COMMIT, _st_c(project))

    def test_content_drift_repairs_on_update_and_still_rejects_uninstall(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            installed = MODULE.install(project, source, TEST_COMMIT)
            _wt(installed / "profiles/README.md", "user edit\n")

            with self._rr(ValueError, "drift"):
                _un(project)

            MODULE.install(project, source, C2)

            repaired = project / _CE
            self._ne("user edit\n", _rt(repaired / "profiles/README.md"))
            _vi(repaired)
            self._eq(C2, _st_c(project))
            self._no_bk(project)
            self._ok(installed.exists())

    def test_crlf_drifted_install_upgrades_to_clean_payload(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            installed = MODULE.install(project, source, TEST_COMMIT)
            host_token = _rj(installed / "manifest.json")["hostToken"]
            for path in installed.rglob("*"):
                if path.is_file():
                    path.chmod(path.stat().st_mode | 0o200)
                    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))

            with self._rr(ValueError, "ownership drift"):
                _vi(installed)

            MODULE.install(project, source, C2)

            repaired = project / _CE
            _vi(repaired)
            manifest = _rj(repaired / "manifest.json")
            self._eq(host_token, manifest["hostToken"])
            self._eq(C2, manifest["source"]["commit"])
            self._ni(b"\r\n", (repaired / "profiles/README.md").read_bytes())
            self._no_bk(project)

    def test_generated_python_cache_is_not_ownership_drift(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            cache = installed / "__pycache__"
            cache.mkdir()
            (cache / "hosts.cpython-314.pyc").write_bytes(b"generated")
            before = tree_digest(project)

            _vi(installed)
            same = _inst(project)

            self._eq(installed, same)
            self._eq(before, tree_digest(project))
            self._ok((cache / "hosts.cpython-314.pyc").is_file())

    def test_repair_install_never_executes_a_drifted_controller(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            sentinel = project / "executed.txt"
            for name in ("runtime/hosts.py", "runtime/dependencies.py"):
                controller = installed / name
                _wt(controller, _rt(controller) + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n")

            _iwd_noop(project, C2)

            self._no(sentinel.exists())
            _vi(project / _CE)
            self._eq(C2, _st_c(project))
            self._no_bk(project)

    def test_invalid_manifest_tree_is_replaced_on_install(self):
        with _TmpConsumer() as project:
            leftover = project / _CE
            leftover.mkdir()
            _wt(leftover / "leftover.txt", "junk\n")

            _inst(project)

            repaired = project / _CE
            self._no((repaired / "leftover.txt").exists())
            _vi(repaired)
            self._eq(TEST_COMMIT, _st_c(project))
            self._no_bk(project)

    def test_content_drift_repair_ignores_link_in_the_project_path(self):
        with _TD() as temporary:
            project = Path(temporary) / "linkage-app"
            project.mkdir()
            installed = _inst(project)
            _wt(installed / "profiles/README.md", "user edit\n")

            _inst(project, C2)

            _vi(project / _CE)
            self._eq(C2, _st_c(project))
            self._no_bk(project)

    def test_rollback_never_executes_a_drifted_controller(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            sentinel = project / "executed.txt"
            controller = installed / "runtime/hosts.py"
            _wt(controller, _rt(controller) + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n")

            with self._rr(ValueError, "ownership drift"):
                _rb(project)

            self._no(sentinel.exists())
            self._ok(installed.exists())

    def test_failed_repair_publish_is_retryable(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            installed = MODULE.install(project, source, TEST_COMMIT)
            _wt(installed / "profiles/README.md", "user edit\n")
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")
            real_replace = os.replace

            def fail_stage_publish(path, destination):
                if Path(path).name.startswith(".chaos-engine-stage-") and Path(destination) == installed:
                    raise OSError("injected")
                return real_replace(path, destination)

            with mock.patch.object(os, "replace", side_effect=fail_stage_publish):
                with self._rr(OSError, "injected"):
                    MODULE.install(project, source, C2)

            MODULE.install(project, source, C2)

            _vi(project / _CE)
            self._eq(C2, _st_c(project))
            self._no((project / _TX).exists())
            self._no_bk(project)

    def test_update_recovery_discards_a_drifted_displaced_tree(self):
        with _TDP() as root:
            project, other = root / "consumer", root / "other"
            project.mkdir()
            other.mkdir()
            _inst(project)
            _inst(other)
            drifted = other / _CE
            _wt(drifted / "profiles/README.md", "user edit\n")
            MODULE.write_journal(project, "update", C2)
            drifted.replace(project / MODULE.NEXT_BACKUP_NAME)

            MODULE.recover_transaction(project)

            _vi(project / _CE)
            self._no((project / MODULE.NEXT_BACKUP_NAME).exists())
            self._no((project / MODULE.BACKUP_NAME).exists())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_update_recovery_restores_verified_displaced_over_drifted_target(self):
        with _TDP() as root:
            project, other = root / "consumer", root / "other"
            project.mkdir()
            other.mkdir()
            _inst(project)
            _inst(other)
            _wt(project / _CE / "profiles/README.md", "user edit\n")
            MODULE.write_journal(project, "update", C2)
            (other / _CE).replace(project / MODULE.NEXT_BACKUP_NAME)

            MODULE.recover_transaction(project)

            _vi(project / _CE)
            self._no((project / MODULE.NEXT_BACKUP_NAME).exists())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_failed_publish_restores_last_known_good(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            installed = MODULE.install(project, source, TEST_COMMIT)
            before = tree_digest(installed)
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")

            real_replace = os.replace

            def fail_stage_publish(path, destination):
                if Path(path).name.startswith(".chaos-engine-stage-") and Path(destination) == installed:
                    raise OSError("injected")
                return real_replace(path, destination)

            with mock.patch.object(os, "replace", side_effect=fail_stage_publish):
                with self._rr(OSError, "injected"):
                    MODULE.install(project, source, C2)

            self._eq(before, tree_digest(installed))
            self._eq(TEST_COMMIT, _st_c(project))

    def test_exclusive_lock_rejects_a_concurrent_operation(self):
        with _TmpConsumer() as project:
            with MODULE.project_lock(project):
                with self._rr(RuntimeError, "already running") as raised:
                    with MODULE.project_lock(project, wait_seconds=0):
                        self.fail("contended lock was acquired")
            message = str(raised.exception)
            self._in("fix-next:", message)
            self._in("do not delete `.chaos-engine.lock`", message)
            if Path("/proc/locks").is_file():
                self._in(f"pid={os.getpid()}", message)

    def test_lock_holders_match_overlayfs_device_mismatch_by_open_fd(self):
        """Containers on overlayfs: /proc/locks dev differs from st_dev; confirm via fd."""
        with _TD() as temporary:
            lock = Path(temporary) / ".chaos-engine.lock"
            _wt(lock, "")
            inode = lock.stat().st_ino
            locks = f"1: FLOCK  ADVISORY  WRITE 4242 ff:ff:{inode} 0 EOF\n2: FLOCK  ADVISORY  WRITE 5151 ff:ff:{inode} 0 EOF\n"
            holders = MODULE.linux_flock_holders(lock, locks_text=locks, cmdline_by_pid={4242: "python3 install.py"}, fd_paths_by_pid={4242: [str(lock)], 5151: ["/elsewhere"]})
            self._eq([4242], [pid for pid, _cmd, _elapsed in holders])

    def test_project_lock_waits_then_acquires_after_release(self):
        """#6019: transient dual-op lock should wait instead of failing Install core."""
        import threading
        import time as time_module

        with _TmpConsumer() as project:
            held, released, acquired, errors = threading.Event(), threading.Event(), threading.Event(), []

            def holder():
                with MODULE.project_lock(project, wait_seconds=0):
                    held.set()
                    released.wait(timeout=5)
                    time_module.sleep(0.05)

            def waiter():
                try:
                    with MODULE.project_lock(project, wait_seconds=5.0):
                        acquired.set()
                except Exception as error:  # noqa: BLE001 - collect for assertion
                    errors.append(error)

            thread_holder, thread_waiter = threading.Thread(target=holder), threading.Thread(target=waiter)
            thread_holder.start()
            # #6325: never start the waiter before the holder owns the lock; a
            # loaded runner can schedule the holder later than any fixed sleep.
            self._ok(held.wait(timeout=5))
            thread_waiter.start()
            time_module.sleep(0.1)
            self._no(acquired.is_set())
            released.set()
            thread_holder.join(timeout=5)
            thread_waiter.join(timeout=5)
            self._eq([], errors)
            self._ok(acquired.is_set())

    def test_project_lock_waits_out_a_creator_still_writing_the_magic(self):
        """#6328: a reader racing the creator's write must not report a lock collision."""
        import threading

        with _TmpConsumer() as project:
            lock = project / MODULE.LOCK_NAME
            lock.write_bytes(MODULE.LOCK_MAGIC[:5])  # creator mid-write
            acquired = False
            finished = threading.Timer(0.2, lambda: lock.write_bytes(MODULE.LOCK_MAGIC))
            finished.start()
            try:
                with MODULE.project_lock(project, wait_seconds=0):
                    acquired = True
            finally:
                finished.cancel()
            # Read after release: Windows byte-range locks are mandatory (#6205).
            self._ok(acquired)
            self._eq(MODULE.LOCK_MAGIC, lock.read_bytes())

    def test_project_lock_still_rejects_foreign_contents_at_once(self):
        """#6328: only an empty or partial magic is waited out; foreign bytes fail fast."""
        import time as time_module

        with _TmpConsumer() as project:
            lock = project / MODULE.LOCK_NAME
            lock.write_bytes(b"someone-else\n")
            started = time_module.monotonic()
            with self._rr(ValueError, "lock collision"):
                with MODULE.project_lock(project, wait_seconds=5):
                    pass
            self.assertLess(time_module.monotonic() - started, 1.0)
            self._eq(b"someone-else\n", lock.read_bytes())

    def test_dependency_lock_waits_out_a_creator_still_writing_the_magic(self):
        """#6328: the dependency-runtime lock shares the same partial-magic window."""
        import threading

        with _TD() as temporary:
            runtime = Path(temporary) / "runtime"
            runtime.mkdir()
            lock = runtime.with_name(f"{runtime.name}.lock")
            lock.write_bytes(b"")
            acquired = False
            finished = threading.Timer(0.2, lambda: lock.write_bytes(MODULE.DEPENDENCY_LOCK_MAGIC))
            finished.start()
            try:
                with MODULE.dependency_runtime_lock(runtime):
                    acquired = True
            finally:
                finished.cancel()
            # Read after release: Windows byte-range locks are mandatory (#6205).
            self._ok(acquired)
            self._eq(MODULE.DEPENDENCY_LOCK_MAGIC, lock.read_bytes())

    def test_format_lock_holder_detail_includes_pid_and_truncates_cmdline(self):
        detail = MODULE.format_lock_holder_detail([(4242, "python3 " + ("x" * 200), "12s"), (7, "", None), ])
        self._in("pid=4242", detail)
        self._in("elapsed=12s", detail)
        self._in("cmdline=", detail)
        self._in("...", detail)
        self.assertLessEqual(len(detail), 400)
        self._in("pid=7", detail)
        self._eq("", MODULE.format_lock_holder_detail([]))

    @unittest.skipUnless(hasattr(os, "major"), "st_dev major/minor split is POSIX-only")
    def test_linux_flock_holders_parses_hex_maj_min_from_proc_locks(self):
        with _TD() as temporary:
            lock_path = Path(temporary) / ".chaos-engine.lock"
            lock_path.write_bytes(MODULE.LOCK_MAGIC)
            named = os.stat(lock_path, follow_symlinks=False)
            identity = f"{os.major(named.st_dev):x}:{os.minor(named.st_dev):02x}:{named.st_ino}"
            holders = MODULE.linux_flock_holders(
                lock_path,
                locks_text=f"1: FLOCK  ADVISORY  WRITE 424242 {identity} 0 EOF\n2: FLOCK  ADVISORY  WRITE 7 0:0:1 0 EOF\n",
                cmdline_by_pid={424242: "python3 .chaos-engine/install.py doctor"},
            )
            self._eq([(424242, "python3 .chaos-engine/install.py doctor", None)], holders)

    def test_lock_busy_message_uses_injected_holders_and_empty_race_guidance(self):
        with _TD() as temporary:
            lock_path = Path(temporary) / ".chaos-engine.lock"
            lock_path.write_bytes(MODULE.LOCK_MAGIC)
            with_holders = MODULE.lock_busy_message("ChaosEngine operation", lock_path, holders=[(99901, "python3 .chaos-engine/install.py doctor", "3s")])
            self._in("pid=99901", with_holders)
            self._in("install.py doctor", with_holders)
            self._in("fix-next:", with_holders)
            self._in("do not delete `.chaos-engine.lock`", with_holders)
            empty = MODULE.lock_busy_message("ChaosEngine operation", lock_path, holders=[])
            self._in("already running", empty)
            self._ni("holder(s):", empty)
            self._in("fix-next:", empty)
            self._in("do not run install one-liner in parallel", empty)

    def test_uninstall_removes_only_a_verified_install(self):
        with _TmpConsumer() as project:
            keep = project / "keep.txt"
            _wt(keep, "user\n")
            _inst(project)

            _un(project)

            self._no((project / _CE).exists())
            self._eq("user\n", _rt(keep))

    def test_retry_recovers_a_crash_moved_tree_before_staging(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            before = tree_digest(installed)
            installed.replace(project / _BK)
            MODULE.write_journal(project, "update", C2)

            with mock.patch.object(MODULE.shutil, "copy2", side_effect=OSError("injected")):
                with self._rr(OSError, "injected"):
                    _inst(project, C2)

            self._eq(before, tree_digest(project / _CE))

    def test_rollback_second_swap_failure_preserves_both_verified_trees(self):
        with _TD() as temporary:
            root = Path(temporary).resolve()
            project = root / "consumer"
            project.mkdir()
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")
            MODULE.install(project, source, C2)
            real_replace = Path.replace
            def fail_second_swap(path, destination):
                if path == project / _BK and destination == project / _CE:
                    raise OSError("injected second swap")
                return real_replace(path, destination)

            with mock.patch.object(Path, "replace", autospec=True, side_effect=fail_second_swap):
                with self._rr(OSError, "second swap"):
                    _rb(project)

            MODULE.recover_transaction(project)
            self._eq(C2, _st_c(project))
            self._ok((project / _BK).exists())

    def test_uninstall_is_absent_noop_and_removes_recovery_after_success(self):
        with _TmpConsumer() as project:
            _un(project)
            installed = _inst(project)
            before = tree_digest(installed)

            _un(project)

            self._no(installed.exists())
            self._no((project / _BK).exists())
            self._ok(before)

    def test_failed_third_update_preserves_the_existing_rollback_point(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "v2\n")
            MODULE.install(project, source, C2)
            rollback_before = tree_digest(project / _BK)
            _wt(_harness_tree(source) / "profiles/README.md", "v3\n")

            with _pm("publish_staged_tree", side_effect=OSError("injected")):
                with self._rr(OSError, "injected"):
                    MODULE.install(project, source, C3)

            self._eq(C2, _st_c(project))
            self._eq(rollback_before, tree_digest(project / _BK))

    def test_partial_obsolete_backup_cleanup_does_not_brick_recovery(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "v2\n")
            MODULE.install(project, source, C2)
            _wt(_harness_tree(source) / "profiles/README.md", "v3\n")
            real_rmtree = MODULE.shutil.rmtree

            def fail_obsolete(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine.backup.old":
                    raise OSError("obsolete cleanup")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=fail_obsolete):
                with self._rr(OSError, "obsolete cleanup"):
                    MODULE.install(project, source, C3)

            MODULE.recover_transaction(project)
            self._eq(C3, _st_c(project))
            _rb(project)
            self._eq(C2, _st_c(project))

    def test_update_rejects_obsolete_backup_collision_before_publish(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "v2\n")
            MODULE.install(project, source, C2)
            collision = project / ".chaos-engine.backup.old"
            collision.mkdir()
            _wt(collision / "mine.txt", "mine\n")
            before = tree_digest(project / _CE)

            with self._rr(ValueError, "collision"):
                MODULE.install(project, source, C3)

            self._eq(before, tree_digest(project / _CE))
            self._no((project / _TX).exists())

    def test_scratch_collision_fails_before_journal_mutation(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            source = _cs(Path(temporary))
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")
            MODULE.install(project, source, C2)
            collision = project / ".chaos-engine-rollback"
            collision.mkdir()
            _wt(collision / "user.txt", "mine\n")

            with self._rr(ValueError, "collision"):
                _rb(project)

            self._no((project / _TX).exists())
            self._eq("mine\n", _rt(collision / "user.txt"))

    def test_control_and_payload_symlinks_are_rejected(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            external = Path(temporary) / "external.txt"
            _wt(external, "outside\n")
            lock = project / ".chaos-engine.lock"
            try:
                lock.symlink_to(external)
            except OSError as error:
                self.skipTest(f"symlinks unavailable: {error}")
            with self._rr(ValueError, "link or reparse"):
                _inst(project)
            self._eq("outside\n", _rt(external))
            lock.unlink()
            victim = _inst(project) / "profiles/README.md"
            victim.unlink()
            victim.symlink_to(external)
            with self._rr(ValueError, "link or reparse"):
                _st(project)

    def test_unowned_regular_lock_file_is_rejected_without_mutation(self):
        with _TmpConsumer() as project:
            lock = project / ".chaos-engine.lock"
            lock.write_bytes(b"")
            with self._rr(ValueError, "lock collision"):
                _inst(project)
            self._eq(b"", lock.read_bytes())

    def test_status_reports_an_outstanding_transaction(self):
        with _TmpConsumer() as project:
            _inst(project)
            MODULE.write_journal(project, "update", C2)
            self._eq("recovery-required", _st(project)["status"])

    def test_failed_uninstall_restore_keeps_archive_for_later_recovery(self):
        with _TmpConsumer() as project:
            _inst(project)
            real_rmtree = MODULE.shutil.rmtree

            def partial_delete(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine-uninstall-current":
                    (Path(path) / "profiles/README.md").unlink(missing_ok=True)
                    raise OSError("partial delete")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=partial_delete), _pm("restore_archive", side_effect=OSError("restore failed")):
                with self._rr(OSError, "restore failed"):
                    _un(project)

            self._ok((project / ".chaos-engine-uninstall-recovery.zip").exists())
            MODULE.recover_transaction(project)
            self._eq(TEST_COMMIT, _st_c(project))

    def test_partial_archive_creation_recovers_from_verified_removed_tree(self):
        with _TmpConsumer() as project:
            _inst(project)
            with mock.patch.object(MODULE.zipfile.ZipFile, "write", side_effect=OSError("zip failed")):
                with self._rr(OSError, "zip failed"):
                    _un(project)
            MODULE.recover_transaction(project)
            self._eq(TEST_COMMIT, _st_c(project))
            self._no((project / ".chaos-engine-uninstall-recovery.zip").exists())

    def test_uninstall_archive_survives_obsolete_backup_cleanup_failure(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "v2\n")
            MODULE.install(project, source, C2)
            real_rmtree = MODULE.shutil.rmtree

            def fail_old(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine-uninstall-old-backup":
                    raise OSError("old cleanup")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=fail_old):
                with self._rr(OSError, "old cleanup"):
                    _un(project)
            self._ok((project / ".chaos-engine-uninstall-recovery.zip").exists())
            MODULE.recover_transaction(project)
            self._eq(C2, _st_c(project))
            self._no((project / ".chaos-engine-uninstall-old-backup").exists())
            _un(project)
            self._no((project / _CE).exists())

    def test_uninstall_archive_collision_fails_before_tree_mutation(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            before = tree_digest(installed)
            collision = project / ".chaos-engine-uninstall-recovery.zip"
            _wt(collision, "mine\n")
            with self._rr(ValueError, "collision"):
                _un(project)
            self._eq(before, tree_digest(installed))
            self._eq("mine\n", _rt(collision))

    def test_uninstall_archive_scratch_collision_fails_before_tree_mutation(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            before = tree_digest(installed)
            collision = project / ".chaos-engine-uninstall-recovery.zip.tmp"
            _wt(collision, "mine\n")
            with self._rr(ValueError, "collision"):
                _un(project)
            self._eq(before, tree_digest(installed))
            self._no((project / _TX).exists())
            self._no((project / ".chaos-engine-uninstall-current").exists())
            self._eq("mine\n", _rt(collision))



if __name__ == "__main__":
    unittest.main()
