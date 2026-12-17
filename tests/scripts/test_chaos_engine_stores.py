"""Shared MemPalace and Graphify resolution for every ChaosEngine checkout."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess  # nosec B404 - tests run fixed local Git commands.
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import runtime_root, tool_entry  # noqa: E402
STORES = runtime_root(ROOT) / "stores.py"
TOOL = tool_entry(ROOT)


def load_stores():
    import importlib.util

    spec = importlib.util.spec_from_file_location("chaos_engine_stores", STORES)
    module = importlib.util.module_from_spec(spec)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {STORES}")
    spec.loader.exec_module(module)
    return module


def load_tool():
    import importlib.util

    spec = importlib.util.spec_from_file_location("chaos_engine_tool_stores", TOOL)
    module = importlib.util.module_from_spec(spec)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {TOOL}")
    spec.loader.exec_module(module)
    return module


class SharedStoreTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.sandbox = Path(self.temporary.name)
        self.primary = self.sandbox / "primary"
        self.primary.mkdir()
        self.git("init", cwd=self.primary)
        self.git("config", "user.email", "stores@example.invalid", cwd=self.primary)
        self.git("config", "user.name", "Stores Test", cwd=self.primary)
        (self.primary / "source.py").write_text("print('indexed')\n", encoding="utf-8")
        self.git("add", "source.py", cwd=self.primary)
        self.git("commit", "-m", "indexed source", cwd=self.primary)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=self.primary)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main", cwd=self.primary, )
        self.linked = self.sandbox / "linked"
        self.git("worktree", "add", "-b", "feature", str(self.linked), cwd=self.primary)
        self.stores = load_stores()
        self.home = self.sandbox / "home"
        self.home.mkdir()

    def git(self, *args, cwd):
        git_executable = shutil.which("git")
        self.assertIsNotNone(git_executable)
        return subprocess.run(  # nosec B603 - resolved Git and fixture arguments.
            [git_executable, *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )

    def test_primary_and_linked_worktree_share_palace_and_graph_without_a_shaft_resolver(self):
        self.assertFalse((self.primary / "tools/repository-map/resolve_mempalace.py").exists())

        primary_palace = self.stores.resolve_palace(self.primary)
        linked_palace = self.stores.resolve_palace(self.linked)
        primary_graph = self.stores.resolve_graph_out(self.primary)
        linked_graph = self.stores.resolve_graph_out(self.linked)

        self.assertEqual(primary_palace, linked_palace)
        self.assertEqual(self.primary / ".git" / "chaos-engine" / "mempalace", primary_palace, )
        self.assertEqual(primary_graph, linked_graph)
        self.assertEqual(self.primary / "graphify-out", primary_graph)
        self.assertIsNone(self.stores.user_scoped_project_state(self.linked))

    def test_explicit_user_scope_shares_the_primary_root_hash(self):
        env = {"CHAOS_ENGINE_SCOPE": "user", "XDG_DATA_HOME": str(self.sandbox / "xdg"), }
        with unittest.mock.patch.dict(os.environ, env):
            primary_state = self.stores.user_scoped_project_state(self.primary)
            linked_state = self.stores.user_scoped_project_state(self.linked)
            self.assertIsNotNone(primary_state)
            self.assertEqual(primary_state, linked_state)
            self.assertEqual(primary_state / "graphify-out", self.stores.resolve_graph_out(self.linked))
            self.assertEqual(primary_state / "mempalace", self.stores.resolve_palace(self.linked))
            self.assertFalse(str(primary_state).startswith(str(self.primary)))
            self.assertFalse(str(primary_state).startswith(str(self.linked)))

    def test_incremental_mine_paths_stays_incremental_for_large_change_sets(self):
        """#7465: a tip delta above the old 400-file limit must not force a full mine."""
        previous = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        for index in range(450):
            relative = self.primary / f"bulk_{index:04d}.py"
            relative.write_text(f"print({index})\n", encoding="utf-8")
        self.git("add", ".", cwd=self.primary)
        self.git("commit", "-m", "bulk change set", cwd=self.primary)
        tip = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        # Use the primary checkout as the snapshot stand-in for path listing.
        snapshot = self.primary
        paths = self.stores.incremental_mine_paths(snapshot, previous, tip)
        self.assertIsNotNone(paths)
        self.assertGreater(len(paths), 400)
        self.assertTrue(all(name.startswith("bulk_") for name in paths))
        # Missing stamp / non-ancestor still force full.
        self.assertIsNone(self.stores.incremental_mine_paths(snapshot, None, tip))
        self.assertIsNone(self.stores.incremental_mine_paths(snapshot, "f" * 40, tip))

    def test_second_clone_of_the_same_origin_reuses_populated_stores(self):
        registry = self.sandbox / "registry"
        registry.mkdir()
        origin = "https://example.invalid/org/repo.git"
        self.git("remote", "add", "origin", origin, cwd=self.primary)
        clone = self.sandbox / "clone"
        clone.mkdir()
        self.git("init", cwd=clone)
        self.git("config", "user.email", "stores@example.invalid", cwd=clone)
        self.git("config", "user.name", "Stores Test", cwd=clone)
        (clone / "keep.py").write_text("print('clone')\n", encoding="utf-8")
        self.git("add", "keep.py", cwd=clone)
        self.git("commit", "-m", "clone source", cwd=clone)
        self.git("remote", "add", "origin", origin, cwd=clone)
        palace = self.primary / ".git" / "chaos-engine" / "mempalace"
        palace.mkdir(parents=True)
        database = palace / "sqlite_exact.sqlite3"
        connection = sqlite3.connect(database)
        connection.execute("create table documents (collection_id integer, id text, metadata_json text)")
        connection.execute("insert into documents values (1, 'd1', ?)", (json.dumps({"source_file": str(self.primary / "source.py")}),), )
        connection.commit()
        connection.close()
        graph = self.primary / "graphify-out"
        graph.mkdir()
        (graph / "graph.json").write_text("{}\n", encoding="utf-8")
        tool = self.sandbox / "mempalace"
        tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        tool.chmod(0o755)
        receipt = {"schemaVersion": 2, "scope": "user", "components": {"mempalace": {"action": "reuse"}}, "commands": {"mempalace": str(tool)}, }
        (self.primary / ".chaos-engine-dependencies.json").write_text(json.dumps(receipt), encoding="utf-8")
        (self.primary / "source.py").write_text("print('indexed')\n", encoding="utf-8")
        (clone / "source.py").write_text("print('indexed')\n", encoding="utf-8")

        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_REGISTRY": str(registry)}):
            self.assertEqual(palace, self.stores.resolve_palace(self.primary))
            self.assertEqual(graph, self.stores.resolve_graph_out(self.primary))
            self.assertEqual(palace, self.stores.resolve_palace(clone))
            self.assertEqual(graph, self.stores.resolve_graph_out(clone))
            self.assertTrue(self.stores.palace_records_source(clone, "source.py"))
            self.assertFalse((clone / ".git" / "chaos-engine" / "mempalace").exists())
            self.assertFalse((clone / "graphify-out").exists())

            import importlib.util

            dependencies_path = runtime_root(ROOT) / "dependencies.py"
            spec = importlib.util.spec_from_file_location("chaos_engine_dependencies_stores", dependencies_path)
            dependencies = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(dependencies)
            self.assertEqual([str(tool.resolve()), "--version"], dependencies.active_dispatch(clone, "mempalace", ["--version"]), )

            shim_path = runtime_root(ROOT) / "mempalace_fast_mine.py"
            shim_spec = importlib.util.spec_from_file_location("chaos_engine_fast_mine_stores", shim_path)
            shim = importlib.util.module_from_spec(shim_spec)
            shim_spec.loader.exec_module(shim)

            def original(_collection, source_file, check_mtime=False):
                return source_file == str((self.primary / "source.py").resolve())

            wrapped = shim.wrap_file_already_mined(original)
            self.assertTrue(wrapped(None, str((clone / "source.py").resolve()), check_mtime=True))
            self.assertFalse(wrapped(None, str((clone / "missing.py").resolve())))

    def test_tool_search_binds_the_shared_palace_before_the_subcommand(self):
        tool = load_tool()
        palace = self.stores.resolve_palace(self.linked)
        bound = tool.bind_store_invocation("mempalace", ["/tools/mempalace", "search", "worktree palace"], self.linked, ROOT, )

        self.assertEqual(["/tools/mempalace", "--palace", str(palace), "--backend", "sqlite_exact", "search", "worktree palace", ], bound, )
        self.assertLess(bound.index("--palace"), bound.index("search"))
        self.assertNotIn(str(Path.home() / ".mempalace"), " ".join(bound))

    def test_relative_and_blank_overrides_fail_closed(self):
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": "relative/palace"}):
            with self.assertRaisesRegex(RuntimeError, "CHAOS_ENGINE_MEMPALACE must be absolute"):
                self.stores.resolve_palace(self.primary)
        with unittest.mock.patch.dict(os.environ, {"SHAFT_GRAPHIFY_OUT": "   "}):
            with self.assertRaisesRegex(RuntimeError, "SHAFT_GRAPHIFY_OUT must not be blank"):
                self.stores.resolve_graph_out(self.primary)

    def test_second_refresh_sees_the_lock_and_does_not_build(self):
        calls = []

        def runner(command, cwd):
            calls.append(command)
            return 0

        with self.stores.refresh_lock(self.primary / ".git"):
            with self.assertRaisesRegex(RuntimeError, "already running"):
                self.stores.refresh(self.linked, runner=runner)

        self.assertEqual([], calls)

    def test_if_stale_refresh_skips_while_another_refresh_runs_6757(self):
        calls = []

        def runner(command, cwd):
            calls.append(command)
            return 0

        with self.stores.refresh_lock(self.primary / ".git"):
            self.assertEqual(0, self.stores.refresh(self.linked, if_stale=True, runner=runner))

        self.assertEqual([], calls)

    def test_if_stale_does_not_build_when_the_marker_matches(self):
        revision = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        graph_out = self.primary / "graphify-out"
        graph_out.mkdir()
        (graph_out / "graph.json").write_text("{}\n", encoding="utf-8")
        manifest = graph_out / "manifest.json"
        manifest.write_text('{"nodes": 1}\n', encoding="utf-8")
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        (graph_out / ".chaos-engine-source-revision.json").write_text(json.dumps({"schema_version": 1, "indexed_revision": revision, "manifest_sha256": digest, }), encoding="utf-8", )
        palace = self.stores.resolve_palace(self.primary)
        palace.mkdir(parents=True)
        # #6377: a palace counts as current only with at least one document row,
        # and that mine must be stamped at the default-branch tip.
        connection = sqlite3.connect(palace / "sqlite_exact.sqlite3")
        connection.execute("create table documents (id integer primary key, body text)")
        connection.execute("insert into documents (body) values ('x')")
        connection.commit()
        connection.close()
        self.stores.write_palace_marker(palace, revision)
        calls = []

        fresh, _message = self.stores.graph_freshness(self.primary)
        self.assertTrue(fresh)
        result = self.stores.refresh(self.linked, if_stale=True, runner=lambda command, cwd: calls.append(command), )

        self.assertEqual(0, result)
        self.assertEqual([], calls)

    def _fresh_graph(self, revision: str) -> None:
        graph_out = self.primary / "graphify-out"
        graph_out.mkdir(exist_ok=True)
        (graph_out / "graph.json").write_text("{}\n", encoding="utf-8")
        manifest = graph_out / "manifest.json"
        manifest.write_text('{"nodes": 1}\n', encoding="utf-8")
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        (graph_out / ".chaos-engine-source-revision.json").write_text(json.dumps({"schema_version": 1, "indexed_revision": revision, "manifest_sha256": digest, }), encoding="utf-8", )

    def _palace_with_one_row(self) -> Path:
        palace = self.stores.resolve_palace(self.primary)
        palace.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(palace / "sqlite_exact.sqlite3")
        connection.execute("create table documents (id integer primary key, body text)")
        connection.execute("insert into documents (body) values ('x')")
        connection.commit()
        connection.close()
        return palace

    def test_refresh_reuses_one_snapshot_and_skips_unchanged_mtimes(self):
        revision = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        self._fresh_graph(revision)
        palace = self._palace_with_one_row()
        calls: list[list[str]] = []
        self.ignores: list[list[str]] = []

        def runner(command, cwd):
            calls.append(command)
            ignore = Path(cwd) / ".gitignore"
            if "mine" in command and ignore.is_file():
                self.ignores.append(ignore.read_text(encoding="utf-8").split())
            return 0

        original_which = self.stores.shutil.which

        def which(name, *args, **kwargs):
            if name == "mempalace":
                return "/tools/mempalace"
            return original_which(name, *args, **kwargs)

        with unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which):
            self.assertEqual(0, self.stores.refresh(self.primary, runner=runner))
        common = self.stores.resolve_common_dir(self.primary)
        snapshot = self.stores.store_snapshot_path(common)
        source = snapshot / "source.py"
        self.assertTrue(source.is_file())
        untouched = source.stat().st_mtime_ns
        self.assertEqual(revision, self.stores.palace_indexed_revision(palace))
        mines = [command for command in calls if "mine" in command]
        syncs = [command for command in calls if "sync" in command]
        self.assertEqual(1, len(mines))
        self.assertEqual(1, len(syncs))
        self.assertIn(str(snapshot), mines[0])
        self.assertLess(mines[0].index("--palace"), mines[0].index("mine"))
        self.assertIn("--apply", syncs[0])
        self.assertIn(str(snapshot), syncs[0])

        (self.primary / "other.py").write_text("print('other')\n", encoding="utf-8")
        self.git("add", "other.py", cwd=self.primary)
        self.git("commit", "-m", "other file", cwd=self.primary)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=self.primary)
        moved = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        self._fresh_graph(moved)
        with unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which), \
                contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(0, self.stores.refresh(self.primary, runner=runner))
        self.assertIn("mempalace mine (incremental, 1 changed file(s))", log.getvalue())
        self.assertEqual(untouched, source.stat().st_mtime_ns)
        self.assertEqual(moved, self.stores.palace_indexed_revision(palace))
        self.assertEqual(snapshot, self.stores.store_snapshot_path(common))
        self.assertEqual(2, len([command for command in calls if "mine" in command]))
        self.assertEqual(["/*", "!/other.py"], self.ignores[-1])
        self.assertFalse((snapshot / ".gitignore").exists())
        self.assertEqual(["other.py"], self.stores.incremental_mine_paths(snapshot, revision, moved))
        self.assertEqual([], self.stores.incremental_mine_paths(snapshot, moved, moved))
        self.assertIsNone(self.stores.incremental_mine_paths(snapshot, None, moved))
        self.assertIsNone(self.stores.incremental_mine_paths(snapshot, "f" * 40, moved))

        held = len(calls)
        with unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which):
            self.assertEqual(0, self.stores.refresh(self.primary, if_stale=False, runner=runner))
        self.assertEqual(held, len(calls))
        self.assertTrue(source.is_file())

    def test_retrieve_reports_graph_freshness_after_a_new_commit(self):
        # #6409: retrieve never answers from an outdated graph silently.
        import importlib.util

        spec = importlib.util.spec_from_file_location("ce_retrieve_6409", runtime_root(ROOT) / "retrieve.py")
        retrieve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(retrieve)
        self.assertEqual("absent", retrieve.graph_freshness_field(self.primary)["status"])
        graph_out = self.primary / "graphify-out"
        graph_out.mkdir()
        (graph_out / "graph.json").write_text("{}\n", encoding="utf-8")
        (graph_out / "manifest.json").write_text('{"nodes": 1}\n', encoding="utf-8")
        self.stores.write_marker(graph_out, self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip())
        self.assertEqual("fresh", retrieve.graph_freshness_field(self.primary)["status"])
        (self.primary / "source.py").write_text("print('changed')\n", encoding="utf-8")
        self.git("commit", "-am", "new commit", cwd=self.primary)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=self.primary)
        stale = retrieve.graph_freshness_field(self.primary)
        self.assertEqual("stale", stale["status"])
        self.assertIn("stores refresh", stale["refresh"])

    def test_refresh_does_not_create_a_home_palace(self):
        bare = self.sandbox / "no-origin"
        bare.mkdir()
        self.git("init", cwd=bare)
        with unittest.mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            with self.assertRaisesRegex(RuntimeError, "fix-next: git fetch"):
                self.stores.refresh(bare, runner=lambda command, cwd: 0)

        self.assertFalse((self.home / ".mempalace").exists())

    def test_local_only_repository_uses_its_local_default_branch(self):
        """#6493: without a remote the graph could never be marked fresh after install."""
        local = self.sandbox / "local-only"
        local.mkdir()
        self.git("init", "-b", "main", cwd=local)
        self.git("config", "user.email", "stores@example.invalid", cwd=local)
        self.git("config", "user.name", "Stores Test", cwd=local)
        (local / "source.py").write_text("print('local')\n", encoding="utf-8")
        self.git("add", "source.py", cwd=local)
        self.git("commit", "-m", "local source", cwd=local)
        head = self.git("rev-parse", "HEAD", cwd=local).stdout.strip()

        self.assertEqual(head, self.stores.default_branch_commit(local))

        self.git("remote", "add", "origin", "https://example.invalid/never-fetched.git", cwd=local)
        with self.assertRaisesRegex(RuntimeError, "fix-next: git fetch"):
            self.stores.default_branch_commit(local)

    def test_doctor_names_a_stale_graph_and_the_repair_command(self):
        graph_out = self.primary / "graphify-out"
        graph_out.mkdir()
        (graph_out / "graph.json").write_text("{}\n", encoding="utf-8")
        (graph_out / "manifest.json").write_text("{}\n", encoding="utf-8")
        (graph_out / ".chaos-engine-source-revision.json").write_text(json.dumps({"schema_version": 1, "indexed_revision": "a" * 40, "manifest_sha256": "b" * 64, }), encoding="utf-8", )

        row = self.stores.graphify_doctor_row(self.linked)

        self.assertIsNotNone(row)
        self.assertEqual("degraded", row["status"])
        self.assertIn("stale", row["detail"])
        self.assertIn("repair --project . --component graphify", row["fixNext"])

    def test_unstamped_graph_stays_sync_advisory(self):
        graph_out = self.primary / "graphify-out"
        graph_out.mkdir()
        (graph_out / "graph.json").write_text("{}\n", encoding="utf-8")
        (graph_out / "manifest.json").write_text("{}\n", encoding="utf-8")

        row = self.stores.graphify_doctor_row(self.primary)

        self.assertEqual("sync-advisory", row["status"])
        self.assertIn("no indexed revision marker", row["detail"])
        self.assertIn("stores refresh --if-stale", row["fixNext"])

    def test_tip_lag_is_sync_advisory_and_ancestor_refresh_is_incremental(self):
        revision = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        self._fresh_graph(revision)
        (self.primary / "graphify-out" / "graph.json").write_text('{"nodes":[{"id":"keep"}]}\n', encoding="utf-8")
        self.stores.write_marker(self.primary / "graphify-out", revision)
        (self.primary / "other.py").write_text("print('other')\n", encoding="utf-8")
        self.git("add", "other.py", cwd=self.primary)
        self.git("commit", "-m", "other file", cwd=self.primary)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=self.primary)
        moved = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        row = self.stores.graphify_doctor_row(self.primary)
        self.assertEqual("sync-advisory", row["status"])
        self.assertIn(f"indexed={revision}", row["detail"])
        self.assertIn("stores refresh --if-stale", row["fixNext"])

        palace = self._palace_with_one_row()
        self.stores.write_palace_marker(palace, revision)
        seen = {"seeded": "", "mine": []}

        def runner(command, cwd):
            if "extract" in command:
                produced = Path(command[command.index("--out") + 1]) / "graphify-out"
                seen["seeded"] = (produced / "graph.json").read_text(encoding="utf-8")
                produced.mkdir(parents=True, exist_ok=True)
                (produced / "graph.json").write_text('{"nodes":[]}\n', encoding="utf-8")
                (produced / "manifest.json").write_text("{}\n", encoding="utf-8")
            if "mine" in command:
                seen["mine"].append(Path(cwd) / ".gitignore")
            return 0

        original_which = self.stores.shutil.which

        def which(name, *args, **kwargs):
            if name in {"graphify", "mempalace"}:
                return name
            return original_which(name, *args, **kwargs)

        with unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which), \
                contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(0, self.stores.refresh(self.primary, runner=runner))
        self.assertIn('{"id":"keep"}', seen["seeded"])
        self.assertIn("stores: graphify incremental extract", log.getvalue())
        self.assertIn("mempalace mine (incremental, 1 changed file(s))", log.getvalue())
        self.assertEqual(["other.py"], self.stores.incremental_mine_paths(self.stores.store_snapshot_path(self.stores.resolve_common_dir(self.primary)), revision, moved, ), )

        self._fresh_graph("f" * 40)
        (self.primary / "graphify-out" / "graph.json").write_text('{"nodes":[{"id":"foreign"}]}\n', encoding="utf-8")
        self.stores.write_marker(self.primary / "graphify-out", "f" * 40)
        marker = self.stores.palace_marker_path(palace)
        if marker.exists():
            marker.unlink()
        legacy_marker = palace / self.stores.GENERIC_MARKER
        if legacy_marker.exists():
            legacy_marker.unlink()

        def full_runner(command, cwd):
            if "extract" in command:
                produced = Path(command[command.index("--out") + 1]) / "graphify-out"
                self.assertFalse((produced / "graph.json").exists())
                produced.mkdir(parents=True, exist_ok=True)
                (produced / "graph.json").write_text('{"nodes":[]}\n', encoding="utf-8")
                (produced / "manifest.json").write_text("{}\n", encoding="utf-8")
            return 0

        with unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which), \
                contextlib.redirect_stderr(io.StringIO()) as full_log:
            self.assertEqual(0, self.stores.refresh(self.primary, runner=full_runner))
        self.assertIn("stores: graphify full extract", full_log.getvalue())
        self.assertIn("mempalace mine (full tree)", full_log.getvalue())

        current = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        self._fresh_graph(current)
        self.stores.write_palace_marker(palace, current)
        calls = []
        with unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which):
            self.assertEqual(0, self.stores.refresh(self.primary, runner=lambda command, cwd: calls.append(command)), )
        self.assertEqual([], calls)

    def test_busy_if_stale_refresh_drops_the_attempt_stamp(self):
        common = self.stores.resolve_common_dir(self.primary)
        stamp = common / "chaos-engine" / self.stores.ATTEMPT_STAMP
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(("a" * 40) + "\n", encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_REFRESH": "1"}):
            with self.stores.refresh_lock(common):
                self.assertEqual(0, self.stores.refresh(self.primary, if_stale=True, runner=lambda command, cwd: 0))
                self.assertEqual("running", self.stores.maybe_spawn_refresh(self.primary, popen=lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("spawned")), ), )
        self.assertFalse(stamp.exists())

    def test_session_start_spawns_once_and_does_not_wait(self):
        spawned = []

        def popen(command, **kwargs):
            spawned.append((command, kwargs))
            self.assertTrue(kwargs.get("start_new_session"))
            self.assertIs(kwargs.get("stdout"), subprocess.DEVNULL)
            return object()

        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_REFRESH": "1"}):
            first = self.stores.maybe_spawn_refresh(self.linked, popen=popen)
            second = self.stores.maybe_spawn_refresh(self.linked, popen=popen)

        self.assertEqual("spawned", first)
        self.assertEqual("cooldown", second)
        self.assertEqual(1, len(spawned))
        self.assertIn("stores", spawned[0][0])
        self.assertIn("refresh", spawned[0][0])
        self.assertIn("--if-stale", spawned[0][0])

        stamp = self.stores.resolve_common_dir(self.linked) / "chaos-engine" / self.stores.ATTEMPT_STAMP
        stamp.write_text(("c" * 40) + "\n", encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_REFRESH": "1"}):
            moved = self.stores.maybe_spawn_refresh(self.linked, popen=popen)
        self.assertEqual("spawned", moved)
        self.assertEqual(2, len(spawned))

    def test_install_schedule_writes_a_daily_timer_without_a_home_palace(self):
        timer = self.stores.install_schedule(self.primary, home=self.home)
        service = timer.with_name("chaosengine-stores.service")
        text = timer.read_text(encoding="utf-8") + service.read_text(encoding="utf-8")

        self.assertIn("stores refresh --if-stale", text)
        self.assertIn("OnCalendar=daily", text)
        self.assertFalse((self.home / ".mempalace").exists())

    def test_uninstall_schedule_removes_timer_only_after_last_project_807(self):
        import json, unittest.mock

        reg = self.sandbox / "reg-807"
        reg.mkdir(parents=True, exist_ok=True)
        proj_a = self.sandbox / "proj-a"
        proj_b = self.sandbox / "proj-b"
        for p in (proj_a, proj_b):
            (p / ".chaos-engine").mkdir(parents=True, exist_ok=True)
            (p / ".chaos-engine" / "tool.py").write_text("# tool\n", encoding="utf-8")
        (reg / "shared.json").write_text(
            json.dumps({"origin": "https://example.invalid/repo.git", "roots": [str(proj_a.resolve()), str(proj_b.resolve())]}),
            encoding="utf-8",
        )
        with unittest.mock.patch.dict("os.environ", {"CHAOS_ENGINE_STORE_REGISTRY": str(reg)}):
            timer = self.stores.install_schedule(proj_a, home=self.home)
            self.assertTrue(self.stores.schedule_installed(self.home))
            (proj_a / ".chaos-engine" / "tool.py").unlink()
            kept = self.stores.uninstall_schedule(proj_a, home=self.home)
            self.assertEqual([], kept)
            self.assertTrue(timer.is_file())
            (proj_b / ".chaos-engine" / "tool.py").unlink()
            removed = self.stores.uninstall_schedule(proj_b, home=self.home)
            self.assertTrue(removed)
            self.assertFalse(self.stores.schedule_installed(self.home))
        macos_home = self.sandbox / "mac-home"
        plist = macos_home / "Library/LaunchAgents/com.chaosengine.stores.refresh.plist"
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_text("<plist/>", encoding="utf-8")
        self.assertTrue(self.stores.schedule_installed(macos_home))
        self.assertEqual([plist.resolve()], self.stores.uninstall_schedule(home=macos_home, force=True))
        self.assertFalse(self.stores.schedule_installed(macos_home))

    def test_mcp_args_and_cli_resolver_use_the_same_palace(self):
        import importlib.util

        hosts_spec = importlib.util.spec_from_file_location("ce_hosts_palace_6248", runtime_root(ROOT) / "hosts.py")
        if hosts_spec is None or hosts_spec.loader is None:
            raise AssertionError("cannot load chaos-engine/hosts.py")
        hosts = importlib.util.module_from_spec(hosts_spec)
        hosts_spec.loader.exec_module(hosts)
        deps_spec = importlib.util.spec_from_file_location("ce_deps_palace_6248", runtime_root(ROOT) / "dependencies.py")
        if deps_spec is None or deps_spec.loader is None:
            raise AssertionError("cannot load chaos-engine/dependencies.py")
        deps = importlib.util.module_from_spec(deps_spec)
        deps_spec.loader.exec_module(deps)

        canonical = self.stores.resolve_palace(self.linked)
        self.assertEqual(canonical, deps.mempalace_project_palace(self.linked))
        tool_spec = importlib.util.spec_from_file_location("ce_tool_palace_6248", tool_entry(ROOT))
        if tool_spec is None or tool_spec.loader is None:
            raise AssertionError("cannot load chaos-engine/tool.py")
        tool = importlib.util.module_from_spec(tool_spec)
        tool_spec.loader.exec_module(tool)
        tool_palace = tool._load_stores(ROOT)["resolve_palace"](self.linked)
        self.assertEqual(canonical, tool_palace)
        arguments = hosts.mempalace_mcp_arguments(self.linked)
        self.assertEqual([".chaos-engine/tool.py", "mempalace-mcp"], arguments)
        self.assertNotIn("--palace", arguments)
        self.assertNotIn("--backend", arguments)

        legacy = self.linked / ".chaos-engine-state" / "mempalace"
        legacy.mkdir(parents=True)
        (legacy / "keep.txt").write_text("legacy data\n", encoding="utf-8")
        hint = self.stores.palace_migration_hint(self.linked)
        self.assertIsNotNone(hint)
        self.assertIn(str(legacy.resolve()), hint)
        self.assertIn(str(canonical), hint)
        self.assertTrue((legacy / "keep.txt").is_file())
        digest = hosts.doctor_digest({"status": "healthy", "components": {"mempalace": {"status": "healthy", "migrationHint": hint}}, })
        self.assertIn("legacy MemPalace directory", digest)
        self.assertIsNone(self.stores.palace_migration_hint(self.primary))

    def test_documentation_refresh_files_mdx_headings_and_links(self):
        corpus = self.sandbox / "docs-corpus"
        (corpus / "journeys").mkdir(parents=True)
        (corpus / "guide.md").write_text("# Guide page\n\n[Start](journeys/start.mdx)\n", encoding="utf-8")
        (corpus / "journeys" / "start.mdx").write_text("# Journey start\n\n[Back](../guide.md)\n", encoding="utf-8", )
        indexed = self.stores.index_documentation(corpus)
        paths = {page["path"] for page in indexed["pages"]}
        self.assertEqual(paths, {"guide.md", "journeys/start.mdx"})
        mdx = next(page for page in indexed["pages"] if page["path"].endswith(".mdx"))
        self.assertEqual(mdx["headings"], ["Journey start"])
        self.assertEqual(mdx["links"], ["../guide.md"])

        scratch = self.sandbox / "graph-scratch"
        original_which = self.stores.shutil.which

        def which(name, *args, **kwargs):
            if name in {"graphify", "mempalace"}:
                return name
            return original_which(name, *args, **kwargs)

        def graph_runner(command, cwd):
            produced = Path(command[command.index("--out") + 1]) / "graphify-out"
            produced.mkdir(parents=True, exist_ok=True)
            (produced / "graph.json").write_text('{"nodes": [], "edges": []}\n', encoding="utf-8")
            (produced / "manifest.json").write_text("{}\n", encoding="utf-8")
            return 0

        with unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which):
            self.stores._refresh_graphify(self.primary, snapshot=corpus, scratch=scratch, revision="c" * 40, invoke=graph_runner, )
        graph = json.loads((self.stores.resolve_graph_out(self.primary) / "graph.json").read_text(encoding="utf-8"))
        document = next(node for node in graph["nodes"] if node["path"] == "journeys/start.mdx")
        self.assertEqual(document["label"], "Journey start")
        self.assertIn({"source": "docs:journeys/start.mdx", "target": "docs:guide.md", "kind": "link", "relation": "link", "confidence": "EXTRACTED", "source_file": "journeys/start.mdx"}, graph["edges"], )
        filing = json.loads((self.stores.resolve_graph_out(self.primary) / "documentation-pages.json").read_text(encoding="utf-8"))
        self.assertIn("journeys/start.mdx", {page["path"] for page in filing["pages"]})

        def mine_runner(command, cwd):
            return 0

        with unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which):
            self.stores._refresh_mempalace(self.primary, snapshot=corpus, primary=self.primary, revision="c" * 40, invoke=mine_runner, )
        palace = self.stores.resolve_palace(self.primary)
        sidecar = palace.parent / "mempalace-documentation-pages.json"
        self.assertTrue(sidecar.is_file(), sidecar)
        self.assertFalse((palace / "documentation-pages.json").exists())
        palace_filing = json.loads(sidecar.read_text(encoding="utf-8"))
        self.assertIn("journeys/start.mdx", {page["path"] for page in palace_filing["pages"]})

    def _stamp_default_tip(self) -> str:
        revision = self.git("rev-parse", "HEAD", cwd=self.primary).stdout.strip()
        self._fresh_graph(revision)
        palace = self._palace_with_one_row()
        self.stores.write_palace_marker(palace, revision)
        return revision

    def test_store_status_line_reports_joint_freshness_for_three_stores(self):
        # tool.py stores status prints graph_freshness's message (#534).
        revision = self._stamp_default_tip()
        fresh, message = self.stores.graph_freshness(self.primary)
        self.assertTrue(fresh)
        self.assertIn("joint=fresh", message)
        self.assertIn(f"indexed_graphify={revision}", message)
        self.assertIn(f"indexed_mempalace={revision}", message)
        self.assertIn("indexed_memory=unconfigured", message)
        self.assertIn(f"tip={revision}", message)
        self.assertIn(f"head={revision}", message)
        self.assertIn("head_equals_indexed_graphify=true", message)
        self.assertIn("head_equals_indexed_mempalace=true", message)
        self.assertIn("head_equals_indexed_memory=n/a", message)
        row = self.stores.graphify_doctor_row(self.primary)
        self.assertEqual("healthy", row["status"])
        self.assertIn("joint=fresh", row["detail"])

    def test_feature_branch_is_not_current_for_this_worktree(self):
        revision = self._stamp_default_tip()
        (self.linked / "only_feature.py").write_text("def feature_only_symbol():\n    return 1\n", encoding="utf-8", )
        self.git("add", "only_feature.py", cwd=self.linked)
        self.git("commit", "-m", "feature only symbol", cwd=self.linked)
        head = self.git("rev-parse", "HEAD", cwd=self.linked).stdout.strip()
        self.assertNotEqual(revision, head)

        fresh, message = self.stores.graph_freshness(self.linked)
        self.assertFalse(fresh)
        self.assertIn("joint=default-fresh-worktree-drift", message)
        self.assertIn("not current for this worktree", message)
        self.assertIn("default-branch snapshot", message)
        self.assertIn(f"indexed_graphify={revision}", message)
        self.assertIn(f"tip={revision}", message)
        self.assertIn(f"head={head}", message)
        self.assertIn("head_equals_indexed_graphify=false", message)
        self.assertIn("head_equals_indexed_mempalace=false", message)
        row = self.stores.graphify_doctor_row(self.linked)
        self.assertEqual("sync-advisory", row["status"])
        self.assertIn("joint=default-fresh-worktree-drift", row["detail"])
        self.assertNotIn("repair --project . --component graphify", row["fixNext"])

        import importlib.util

        spec = importlib.util.spec_from_file_location("ce_retrieve_534", runtime_root(ROOT) / "retrieve.py")
        retrieve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(retrieve)
        field = retrieve.graph_freshness_field(self.linked)
        self.assertEqual("worktree-drift", field["status"])
        self.assertTrue(field.get("defaultBranchFresh"))
        self.assertNotIn("refresh", field)
        self.assertIn("not current for this worktree", field["detail"])
        self.assertIn("default-branch snapshot", field["detail"])

        graph_text = (self.primary / "graphify-out" / "graph.json").read_text(encoding="utf-8")
        self.assertNotIn("feature_only_symbol", graph_text)
        notice = self.stores.graph_symbol_miss(self.linked, "feature_only_symbol")
        self.assertIn("default-branch snapshot", notice)
        self.assertNotEqual("no such symbol on this worktree", notice.strip())
        if "no such symbol on this worktree" in notice:
            self.assertIn("default-branch snapshot", notice)

    def test_memory_stamp_blocks_fresh_spawn_when_configured(self):
        revision = self._stamp_default_tip()
        (self.primary / ".memory").mkdir()
        (self.primary / ".memory" / "config.json").write_text("{}\n", encoding="utf-8")
        spawned = []

        def popen(command, **kwargs):
            spawned.append(command)
            return object()

        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_REFRESH": "1"}):
            missing = self.stores.maybe_spawn_refresh(self.primary, popen=popen)
        self.assertEqual("spawned", missing)
        self.assertEqual(1, len(spawned))

        common = self.stores.resolve_common_dir(self.primary)
        self.stores.write_memory_marker(common, revision)
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_REFRESH": "1"}):
            current = self.stores.maybe_spawn_refresh(self.primary, popen=popen)
        self.assertEqual("fresh", current)

        self.stores.write_memory_marker(common, "b" * 40)
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_REFRESH": "1"}):
            stale = self.stores.maybe_spawn_refresh(self.primary, popen=popen)
        self.assertNotEqual("fresh", stale)
        report = self.stores.store_consistency(self.primary)
        self.assertEqual("stale", report["joint"])
        self.assertEqual("b" * 40, report["memory"]["indexed"])

    def test_failed_if_stale_retries_once_and_busy_does_not(self):
        spawned = []

        def popen(command, **kwargs):
            spawned.append(command)
            return object()

        def boom(command, cwd):
            raise RuntimeError("refresh failed")

        common = self.stores.resolve_common_dir(self.primary)
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_REFRESH": "1"}):
            with self.stores.refresh_lock(common):
                self.assertEqual(0, self.stores.refresh(self.primary, if_stale=True, runner=lambda command, cwd: 0), )
                self.assertEqual("running", self.stores.maybe_spawn_refresh(self.primary, popen=popen), )
            self.assertFalse((common / "chaos-engine" / self.stores.ATTEMPT_STAMP).exists())
            first = self.stores.maybe_spawn_refresh(self.primary, popen=popen)
            immediate = self.stores.maybe_spawn_refresh(self.primary, popen=popen)
            self.assertEqual("spawned", first)
            self.assertEqual("cooldown", immediate)
            with self.assertRaises(RuntimeError):
                self.stores.refresh(self.primary, if_stale=True, runner=boom)
            retry = self.stores.maybe_spawn_refresh(self.primary, popen=popen)
            in_flight = self.stores.maybe_spawn_refresh(self.primary, popen=popen)
            self.assertEqual("spawned", retry)
            self.assertEqual("cooldown", in_flight)
            with self.assertRaises(RuntimeError):
                self.stores.refresh(self.primary, if_stale=True, runner=boom)
            stopped = self.stores.maybe_spawn_refresh(self.primary, popen=popen)
        self.assertEqual("cooldown", stopped)
        self.assertEqual(2, len(spawned))

    def test_graphify_md_matches_refresh_fetch_contract(self):
        text = (ROOT / "harness/references/graphify.md").read_text(encoding="utf-8")
        refresh = " ".join(text.split("## Refresh", 1)[1].split())
        self.assertIn("may fetch", refresh)
        self.assertIn("fast-forward", refresh)
        self.assertIn("does not reset or clean", refresh)
        self.assertNotIn("does not fetch, reset, or clean", refresh)

    def test_architecture_points_at_issue_536(self):
        text = (ROOT / "docs/guides/architecture.md").read_text(encoding="utf-8")
        self.assertIn("Issue 536 records that Hindsight, Obsidian Sync, Hermes, Muse, and Tailscale are not required ChaosEngine dependencies.", text, )


class DocumentationPassTest(unittest.TestCase):
    """The Markdown pass honours .graphifyignore and files every section, not just the title."""

    def setUp(self):
        self.stores = load_stores()
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def _write(self, relative: str, text: str = "# Page\n") -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_graphifyignore_drops_harness_pages_but_not_bare_doc_suffix_rules(self):
        for relative in (".chaos-engine/identity.md", ".agents/skills/x/SKILL.md", "notes/keep.md", "notes/drafts/skip.md", "notes/drafts/keep-me.md", "deep/target-like/page.mdx"):
            self._write(relative)
        (self.root / ".graphifyignore").write_text("# harness\n.chaos-engine/\n.agents/\n*.md\n**/*.mdx\nnotes/drafts/\n!notes/drafts/keep-me.md\n", encoding="utf-8", )
        paths = [page["path"] for page in self.stores.index_documentation(self.root)["pages"]]
        self.assertEqual(["deep/target-like/page.mdx", "notes/drafts/keep-me.md", "notes/keep.md"], paths)

    def test_sections_become_graph_nodes_with_trail_labels_and_body_text(self):
        self._write("teaching/leveling-up.md", ("# Leveling Up\n\nIntro line.\n\n## Round 34\n\nAI-native cohort of 40 engineers.\n\n" "### Outcomes\n\nShipped SHAFT pipelines.\n\n```bash\n# not a heading\n```\n\n## Round 34\n\nRepeat.\n"))
        page = self.stores.index_documentation(self.root)["pages"][0]
        self.assertEqual(["Leveling Up", "Round 34", "Outcomes", "Round 34"], page["headings"])
        graph = self.stores.merge_documentation_graph(self.root / "graph.json", {"pages": [page]})
        nodes = {node["id"]: node for node in graph["nodes"]}
        top = nodes["docs:teaching/leveling-up.md"]
        self.assertEqual("Leveling Up", top["label"])
        self.assertEqual("Intro line.", top["rationale"])
        round_34 = nodes["docs:teaching/leveling-up.md#round-34"]
        self.assertEqual("Leveling Up › Round 34", round_34["label"])
        self.assertEqual("AI-native cohort of 40 engineers.", round_34["rationale"])
        self.assertEqual("teaching/leveling-up.md", round_34["source_file"])
        outcomes = nodes["docs:teaching/leveling-up.md#outcomes"]
        self.assertEqual("Leveling Up › Round 34 › Outcomes", outcomes["label"])
        self.assertIn("# not a heading", outcomes["rationale"])
        self.assertIn("docs:teaching/leveling-up.md#round-34-1", nodes)
        self.assertIn(
            {"source": "docs:teaching/leveling-up.md", "target": "docs:teaching/leveling-up.md#outcomes", "kind": "contains", "relation": "contains", "confidence": "EXTRACTED", "source_file": "teaching/leveling-up.md"},
            graph["edges"],
        )

    def test_link_edges_resolve_only_to_indexed_pages_and_anchors(self):
        links = {
            "../topics/target%20page.mdx": "docs:topics/target page.mdx",
            "../topics/target%20page.mdx#overview": "docs:topics/target page.mdx",
            "/topics/target%20page.mdx?view=1#next%2Dsteps": "docs:topics/target page.mdx#next-steps",
            "#local": "docs:review/start.md#local",
            "../missing.md": None,
            "../ignored.md": None,
            "../topics/target%20page.mdx#missing": None,
            "../../present.md": None,
            "https://example.invalid/page.md": None,
            "//example.invalid/page.md": None,
            "mailto:help@example.invalid": None,
            "http://[invalid": None,
        }
        self._write("review/start.md", "# Review\n" + "\n".join(f"[Link]({link})" for link in links) + "\n## Local\n")
        self._write("topics/target page.mdx", "# Overview\n## Next steps\n")
        self._write("present.md")
        self._write("ignored.md")
        self._write(".graphifyignore", "ignored.md\n")
        filing = self.root / "filing"
        graph_file = self.root / "graph.json"
        self.stores._apply_documentation_index(self.root, graph_file, filing)
        graph = json.loads(graph_file.read_text(encoding="utf-8"))
        raw_pages = json.loads((filing / "documentation-pages.json").read_text(encoding="utf-8"))["pages"]
        start = next(page for page in raw_pages if page["path"] == "review/start.md")
        self.assertEqual(list(links), start["links"])
        self.assertEqual(
            [{"source": "docs:review/start.md", "target": target, "kind": "link", "relation": "link", "confidence": "EXTRACTED", "source_file": "review/start.md"} for target in links.values() if target is not None],
            [edge for edge in graph["edges"] if edge["kind"] == "link"],
        )
        node_ids = {node["id"] for node in graph["nodes"]}
        self.assertTrue(all({edge["source"], edge["target"]} <= node_ids for edge in graph["edges"]))

    def test_encoded_hash_stays_in_the_filename(self):
        self._write("guide.md", "# Introduction\n## Details\n")
        self._write("hash#guide.md", "# Hash guide\n## Details\n")
        self._write("start.md", "\n".join((
            "[File](hash%23guide.md)",
            "[Section](hash%23guide.md#details)",
            "[Title](hash%23guide.md#hash-guide)",
            "[Missing filename](guide.md%23details)",
            "[Missing filename matching title](guide.md%23introduction)",
            "[Missing filename with fragment](guide.md%23missing.md#details)",
        )))
        graph = self.stores.merge_documentation_graph(self.root / "graph.json", self.stores.index_documentation(self.root), )
        self.assertEqual(["docs:hash#guide.md", "docs:hash#guide.md#details", "docs:hash#guide.md"], [edge["target"] for edge in graph["edges"] if edge["kind"] == "link"], )

    def test_incremental_refresh_replaces_legacy_documentation_and_is_idempotent(self):
        corpus = self.root / "corpus"
        self._write("corpus/start.md", "# Start\n[Old](old.md)\n")
        self._write("corpus/old.md")
        target = self.root / "graphify-out"
        target.mkdir()
        graph_file = target / "graph.json"
        code_nodes = [{"id": "code:entry"}, {"id": "code:helper"}]
        code_edge = {"source": "code:entry", "target": "code:helper", "relation": "calls"}
        code_to_doc = {"source": "code:entry", "target": "docs:start.md", "relation": "references"}
        base = {"nodes": code_nodes, "edges": [code_edge], "hyperedges": []}
        graph_file.write_text(json.dumps({
            **base,
            "nodes": code_nodes + [{"id": "docs:start.md"}, {"id": "docs:old.md"}],
            "edges": [code_edge, code_to_doc,
                      {"source": "code:entry", "target": "docs:pruned.md", "relation": "references"},
                      {"source": "docs:pruned.md", "target": "code:helper", "relation": "references"},
                      {"source": "docs:pruned.md", "target": "pruned.md", "kind": "link"},
                      {"source": "docs:start.md", "target": "old.md", "kind": "link"}],
        }), encoding="utf-8")
        (target / "manifest.json").write_text("{}", encoding="utf-8")
        scratch = self.root / "scratch"
        (corpus / "old.md").unlink()

        def refresh():
            with unittest.mock.patch.multiple(
                self.stores,
                resolve_graph_out=lambda cwd: target,
                _ancestor_revision=lambda *args: True,
                _indexed_revision=lambda path: "b" * 40,
                _store_tool=lambda name: name,
                store_revision=lambda cwd: "c" * 40,
            ):
                self.stores._refresh_graphify(self.root, snapshot=corpus, scratch=scratch, revision="c" * 40, invoke=lambda command, cwd: 0, )
            return json.loads(graph_file.read_text(encoding="utf-8"))

        first = refresh()
        self.assertEqual(["code:entry", "code:helper", "docs:start.md"], [node["id"] for node in first["nodes"]])
        self.assertEqual(code_nodes, first["nodes"][:2])
        self.assertEqual([code_edge, code_to_doc], first["edges"])
        self.assertEqual(first, refresh())
        (corpus / "start.md").unlink()
        self.assertEqual(base, refresh())

    def test_removing_last_document_clears_existing_filings(self):
        corpus = self.root / "corpus"
        self._write("corpus/guide.md", "# Guide\n## Details\n")
        output = self.root / "graphify-out"
        palace = self.root / "mempalace"
        palace.mkdir()
        graph = output / "graph.json"
        graph_filing = output / "documentation-pages.json"
        palace_filing = self.stores.palace_documentation_path(palace)

        self.stores._apply_documentation_index(corpus, graph, output, palace)
        for filing in (graph_filing, palace_filing):
            self.assertEqual(1, len(json.loads(filing.read_bytes())["pages"]))
        (corpus / "guide.md").unlink()
        unused = self.root / "unused"
        self.stores._apply_documentation_index(corpus, graph, output, palace, unused)

        self.assertEqual({"nodes": [], "edges": []}, json.loads(graph.read_bytes()))
        for filing in (graph_filing, palace_filing):
            with self.subTest(filing=filing.name):
                self.assertEqual({"pages": []}, json.loads(filing.read_bytes()))
        self.assertFalse(unused.exists())

    def test_legacy_links_cache_survives_an_empty_documentation_refresh(self):
        graph_file = self.root / "graph.json"
        code_graph = {
            "nodes": [{"id": f"code:{label}", "label": label, "file_type": "code", "source_file": "code.py"} for label in ("entry", "helper")],
            "links": [{"source": "code:entry", "target": "code:helper", "relation": "calls", "confidence": "EXTRACTED", "source_file": "code.py"}],
        }
        graph_file.write_text(json.dumps(code_graph), encoding="utf-8")
        self.stores._apply_documentation_index(self.root, graph_file)
        self.assertEqual(code_graph, json.loads(graph_file.read_text(encoding="utf-8")))

        self._write("start.md", "# Start\n[Section](#details)\n## Details\n")
        self.stores._apply_documentation_index(self.root, graph_file)
        updated = json.loads(graph_file.read_text(encoding="utf-8"))
        self.assertNotIn("edges", updated)
        self.assertEqual(code_graph["links"], updated["links"][:1])
        self.assertEqual(["contains", "link"], [edge["relation"] for edge in updated["links"][1:]])

    def test_mixed_legacy_edge_lists_preserve_code_and_replace_old_docs(self):
        self._write("start.md", "# Start\n[Section](#details)\n## Details\n")
        graph_file = self.root / "graph.json"
        code_nodes = [{"id": "code:entry"}, {"id": "code:helper"}]
        code_edge = {"source": "code:entry", "target": "code:helper", "relation": "calls", "confidence": "EXTRACTED", "source_file": "code.py"}
        graph_file.write_text(json.dumps({"nodes": code_nodes + [{"id": "docs:start.md"}], "links": [code_edge], "edges": [{"source": "docs:start.md", "target": "#details", "kind": "link"}], }), encoding="utf-8")
        self.stores._apply_documentation_index(self.root, graph_file)
        graph = json.loads(graph_file.read_text(encoding="utf-8"))
        self.assertNotIn("links", graph)
        self.assertEqual(code_nodes, graph["nodes"][:2])
        self.assertEqual(code_edge, graph["edges"][0])
        self.assertEqual([("contains", "docs:start.md#details"), ("link", "docs:start.md#details")], [(e["relation"], e["target"]) for e in graph["edges"][1:]])
        self.stores._apply_documentation_index(self.root, graph_file)
        self.assertEqual(graph, json.loads(graph_file.read_text(encoding="utf-8")))

    def test_malformed_cached_rows_do_not_disrupt_the_documentation_merge(self):
        self._write("start.md", "# Start\n## Section\n")
        graph_file = self.root / "graph.json"
        code_nodes = [{"id": "code:entry"}, {"id": "code:helper"}, {"id": []}, {"id": {}}, None]
        code_edges = [{"source": "code:entry", "target": "code:helper", "relation": "calls"}, {"source": [], "target": {}, "relation": "calls"}, {"source": {}, "target": [], "relation": "calls"}, "invalid cached row", ]
        graph_file.write_text(json.dumps({"nodes": code_nodes, "edges": code_edges}), encoding="utf-8")
        self.stores._apply_documentation_index(self.root, graph_file)
        graph = json.loads(graph_file.read_text(encoding="utf-8"))
        self.assertEqual(code_nodes, graph["nodes"][:len(code_nodes)])
        self.assertEqual(code_edges, graph["edges"][:len(code_edges)])
        self.assertEqual("docs:start.md#section", graph["edges"][-1]["target"])
        self.stores._apply_documentation_index(self.root, graph_file)
        self.assertEqual(graph, json.loads(graph_file.read_text(encoding="utf-8")))

    @unittest.skipUnless(shutil.which("graphify"), "graphify CLI not installed")
    def test_graphify_query_finds_text_under_a_sub_heading(self):
        self._write("teaching/leveling-up.md", "# Leveling Up\n\n## Cohorts\n\nRound thirtyfour mentoring.\n")
        self._write("other.md", "# Other\n\n[Cohorts](teaching/leveling-up.md#cohorts)\n")
        graph = self.root / "graph.json"
        graph.write_text('{"directed": false, "multigraph": false, "graph": {}, "nodes": [], "edges": []}\n', encoding="utf-8")
        self.stores.merge_documentation_graph(graph, self.stores.index_documentation(self.root))
        completed = subprocess.run(  # nosec B603 B607 - fixed graphify argv.
            ["graphify", "query", "thirtyfour mentoring", "--graph", str(graph)],
            capture_output=True, text=True, check=False, timeout=60,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("Leveling Up › Cohorts", completed.stdout)
        seeded = subprocess.run(  # nosec B603 B607 - fixed graphify argv.
            ["graphify", "query", "thirtyfour mentoring", "--seed", "docs:other.md", "--depth", "1", "--graph", str(graph)],
            capture_output=True, text=True, check=True, timeout=60,
        )
        self.assertIn("Start (given): ['Other']", seeded.stdout)
        self.assertIn("Other --link [EXTRACTED]--> Leveling Up › Cohorts", seeded.stdout)
        diagnostic = subprocess.run(  # nosec B603 B607 - fixed graphify argv.
            ["graphify", "diagnose", "multigraph", "--graph", str(graph)],
            capture_output=True, text=True, check=True, timeout=60,
        )
        self.assertIn("dangling_endpoint_edges: 0", diagnostic.stdout)
        self.assertIn("post_build_edges: 2", diagnostic.stdout)
        self.assertNotIn("Extraction warning", diagnostic.stderr)

    @unittest.skipUnless(shutil.which("graphify"), "graphify CLI not installed")
    def test_graphify_incremental_extraction_rebuilds_docs_and_preserves_code(self):
        corpus = self.root / "corpus"
        self._write("corpus/entry.py", "def entry():\n    return 1\n")
        self._write("corpus/start.md", "# Start\n[Guide](guide.md#details)\n")
        self._write("corpus/guide.md", "# Guide\n## Details\n")
        output = self.root / "output"
        graph_file = output / "graphify-out" / "graph.json"

        def extract():
            return subprocess.run(  # nosec B603 B607 - fixed graphify argv.
                ["graphify", "extract", str(corpus), "--code-only", "--no-cluster", "--out", str(output)],
                cwd=corpus, capture_output=True, text=True, check=True, timeout=60,
            ).stdout

        def read_graph():
            return json.loads(graph_file.read_text(encoding="utf-8"))

        extract()
        code_graph = read_graph()
        self.assertTrue(code_graph["nodes"])
        self.assertTrue(code_graph["edges"])
        self.stores._apply_documentation_index(corpus, graph_file)
        first = read_graph()
        self.assertEqual(code_graph["nodes"], first["nodes"][:len(code_graph["nodes"])])
        self.assertEqual(code_graph["edges"], first["edges"][:len(code_graph["edges"])])
        self.assertIn("docs:guide.md#details", [edge["target"] for edge in first["edges"] if edge.get("relation") == "link"])
        self.assertIn("no incremental changes detected", extract().lower())
        self.stores._apply_documentation_index(corpus, graph_file)
        self.assertEqual(first, read_graph())

        (corpus / "guide.md").unlink()
        self.assertIn("incremental", extract().lower())
        self.stores._apply_documentation_index(corpus, graph_file)
        graph = read_graph()
        self.assertEqual([node["id"] for node in code_graph["nodes"]] + ["docs:start.md"], [node["id"] for node in graph["nodes"]])
        self.assertEqual(code_graph["nodes"], graph["nodes"][:-1])
        self.assertEqual(code_graph["edges"], graph["edges"])


class StoreIndexAttributionTest(unittest.TestCase):
    """Doc nodes name their file; an incremental mine stays confined to its paths."""

    PATHS = ["chaos-engine/skills/architect/SKILL.md", "chaos-engine/skills/architect/references/design.md", "top.md"]

    def setUp(self):
        self.stores = load_stores()
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def _tree(self) -> None:
        for relative in [*self.PATHS, "chaos-engine/skills/architect/references/other.md", "chaos-engine/skills/kanban/SKILL.md", "chaos-engine/tool.py", "drop.md"]:
            (self.root / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.root / relative).write_text("x\n", encoding="utf-8")
        (self.root / ".gitignore").write_text("\n".join(self.stores.confine_rules(self.PATHS)) + "\n", encoding="utf-8")

    def test_doc_node_carries_source_file_and_retrieve_names_it(self):
        graph = self.root / "graph.json"
        merged = self.stores.merge_documentation_graph(graph, {"pages": [{"path": self.PATHS[0], "headings": ["Architect"], "links": []}]})
        node = next(n for n in merged["nodes"] if n["id"] == "docs:" + self.PATHS[0])
        self.assertEqual(self.PATHS[0], node["source_file"])
        import importlib.util
        spec = importlib.util.spec_from_file_location("ce_retrieve_doc_src", runtime_root(ROOT) / "retrieve.py")
        retrieve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(retrieve)
        line = f"NODE {node['label']} [src={node['source_file']} loc= community=]"
        self.assertEqual([{"path": self.PATHS[0]}], retrieve._structured_hits(line, query="architect"))

    def test_confine_rules_have_no_wildcard_negation_and_git_keeps_only_paths(self):
        self._tree()
        rules = self.stores.confine_rules(self.PATHS)
        self.assertNotIn("!*/", rules)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)  # nosec B603 B607
        listed = subprocess.run(  # nosec B603 B607
            ["git", "ls-files", "--others", "--exclude-standard"], cwd=self.root,
            capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(sorted(self.PATHS), sorted(listed))

    def test_mempalace_scanner_mines_only_the_paths(self):
        try:
            from mempalace.miner import scan_project
        except ImportError:
            self.skipTest("mempalace is not importable")
        self._tree()
        found = sorted(Path(p).relative_to(self.root.resolve()).as_posix() for p in scan_project(str(self.root)))
        self.assertEqual(sorted(self.PATHS), found)


class PalaceSnapshot7118Test(unittest.TestCase):
    """#7118: a snapshot during a mine is refused; a consistent snapshot passes quick_check."""

    def setUp(self):
        self.stores = load_stores()
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)  # nosec B603 B607
        # Project overlay keeps resolve_palace on the in-tree .git palace (#595).
        (self.root / ".chaos-engine").mkdir()
        self.palace = self.root / ".git" / "chaos-engine" / "mempalace"
        self.palace.mkdir(parents=True)
        self.database = self.palace / "sqlite_exact.sqlite3"
        connection = sqlite3.connect(self.database)
        connection.execute("create table documents(id integer primary key, body text)")
        connection.execute("insert into documents(body) values ('live')")
        connection.commit()
        connection.close()

    def test_snapshot_is_consistent_and_refused_while_a_mine_holds_the_lease(self):
        destination = self.root / "snap.sqlite3"
        self.assertEqual("ok", self.stores.snapshot_palace_database(self.root, destination))
        self.assertEqual("ok", self.stores.sqlite_quick_check(destination))
        copied = sqlite3.connect(destination)
        try:
            self.assertEqual("live", copied.execute("select body from documents").fetchone()[0])
        finally:
            copied.close()
        flag = self.root / "held"
        holder = subprocess.Popen(  # nosec B603 - fixed interpreter holding the store lease.
            [sys.executable, "-c", """import importlib.util, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location('stores', sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
flag = Path(sys.argv[3])
with mod.refresh_lock(Path(sys.argv[2])):
    flag.write_text('held')
    time.sleep(30)
""", str(STORES), str(self.root / ".git"), str(flag)],
        )
        try:
            for _ in range(50):
                if flag.is_file():
                    break
                time.sleep(0.05)
            self.assertTrue(flag.is_file())
            with self.assertRaises(self.stores.SnapshotRefused):
                self.stores.snapshot_palace_database(self.root, self.root / "during-mine.sqlite3")
            self.assertFalse((self.root / "during-mine.sqlite3").exists())
        finally:
            holder.terminate()
            holder.wait(timeout=5)

    def test_corrupt_palace_is_quarantined_instead_of_returned_as_hits(self):
        self.database.write_bytes(b"not a database")
        import importlib.util
        spec = importlib.util.spec_from_file_location("ce_retrieve_7118", runtime_root(ROOT) / "retrieve.py")
        retrieve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(retrieve)
        project = self.root
        (project / "chaos-engine").mkdir()
        (project / "chaos-engine" / "tool.py").write_text("# tool\n", encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(self.palace)}), \
             unittest.mock.patch.object(retrieve.subprocess, "run", side_effect=AssertionError("searched")):
            receipt = retrieve._run_store(project, "mempalace", "lease")
        self.assertEqual("degraded", receipt["status"])
        self.assertEqual("corrupt-quarantined", receipt["reason"])
        self.assertEqual([], receipt["hits"])
        self.assertEqual(self.stores.CORRUPT_PALACE_DETAIL, receipt["detail"])
        self.assertFalse(self.database.exists())
        self.assertTrue(list((self.palace / ".chaos-engine-quarantine").glob("corrupt-*")))
        status = load_hosts_directory_status(self.palace)
        # #7431: quarantine leftovers without a live sqlite are recovery-required
        # (not initialization-required); see test_quarantined_palace_without_sqlite_is_recovery_required_7431.
        self.assertEqual("recovery-required", status["status"])

    def test_doctor_reports_corrupt_before_the_file_is_already_gone(self):
        fresh = self.palace / "other"
        fresh.mkdir()
        torn = fresh / "sqlite_exact.sqlite3"
        torn.write_bytes(b"not a database")
        status = load_hosts_directory_status(fresh)
        self.assertEqual("recovery-required", status["status"])
        self.assertEqual(self.stores.CORRUPT_PALACE_DETAIL, status["detail"])
        self.assertFalse(torn.exists())


def load_hosts_directory_status(palace: Path) -> dict:
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_hosts_7118", runtime_root(ROOT) / "hosts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.mempalace_directory_status(palace)


class StoreHardeningTest(unittest.TestCase):
    """#164 store integrity and OS parity. Each test names shipped behavior."""

    def setUp(self):
        self.stores = load_stores()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_sqlite_ro_uri_uses_file_uri_and_closes(self):
        database = self.tmp / "sqlite_exact.sqlite3"
        connection = sqlite3.connect(database)
        connection.execute("create table documents (id integer primary key)")
        connection.commit()
        connection.close()
        uri = self.stores.sqlite_ro_uri(database)
        self.assertEqual(f"{database.resolve().as_uri()}?mode=ro", uri)
        self.assertEqual(uri, load_split().sqlite_ro_uri(database))
        self.assertEqual(uri, load_split_module("mempalace_privacy").sqlite_ro_uri(database))
        opened = []
        real = sqlite3.connect

        def wrapped(*args, **kwargs):
            conn = real(*args, **kwargs)
            opened.append((args, kwargs, conn))
            return conn

        with unittest.mock.patch.object(self.stores.sqlite3, "connect", side_effect=wrapped):
            self.assertEqual(0, self.stores.palace_drawer_count(self.tmp))
        self.assertEqual(uri, opened[0][0][0])
        self.assertTrue(opened[0][1].get("uri"))
        with self.assertRaises(sqlite3.ProgrammingError):
            opened[0][2].execute("select 1")

    def test_merge_documentation_graph_is_idempotent(self):
        page = {"path": "guide.md", "headings": ["Guide"], "links": ["other.md"], "text": "Body", "sections": []}
        graph = self.stores.merge_documentation_graph(self.tmp / "graph.json", {"pages": [page]})
        again = self.stores.merge_documentation_graph(self.tmp / "graph.json", {"pages": [page]})
        docs = [node for node in again["nodes"] if str(node.get("id", "")).startswith("docs:")]
        self.assertEqual(1, len(docs))
        sources = [edge for edge in again["edges"] if str(edge.get("source", "")).startswith("docs:")]
        self.assertEqual(len(sources), len({(edge["source"], edge.get("target"), edge.get("kind")) for edge in sources}))
        self.assertEqual(len(graph["nodes"]), len(again["nodes"]))

    def test_palace_sidecars_leave_the_palace_directory(self):
        palace = self.tmp / "mempalace"
        palace.mkdir()
        legacy_pages = palace / "documentation-pages.json"
        legacy_pages.write_text('{"pages":[{"path":"old.md"}]}', encoding="utf-8")
        legacy_marker = palace / self.stores.GENERIC_MARKER
        legacy_marker.write_text(json.dumps({"schema_version": 1, "indexed_revision": "ab" * 20}), encoding="utf-8", )
        self.assertEqual("ab" * 20, self.stores.palace_indexed_revision(palace))
        self.assertFalse(legacy_marker.exists())
        self.assertTrue((palace.parent / "mempalace-source-revision.json").is_file())
        self.stores.write_documentation_filing(palace, {"pages": [{"path": "new.md"}]})
        self.assertFalse(legacy_pages.exists())
        self.assertTrue((palace.parent / "mempalace-documentation-pages.json").is_file())

    def test_schedule_definitions_are_os_specific(self):
        argv = ["/usr/bin/python3", "/tmp/My Tools/tool.py", "stores", "refresh-registered"]
        launchd = self.stores.launchd_program(argv)
        self.assertEqual(4, launchd.count("<string>"))
        self.assertIn("<string>/tmp/My Tools/tool.py</string>", launchd)
        self.assertNotIn("/usr/bin/python3 /tmp", launchd)
        escaped = self.stores.launchd_program(["/tmp/a&b<c>.py"])
        self.assertIn("/tmp/a&amp;b&lt;c&gt;.py", escaped)
        service = self.stores.systemd_unit(argv)
        self.assertEqual(1, service.count("Description="))
        self.assertIn('"/tmp/My Tools/tool.py"', service)
        self.assertIn("stores refresh --if-stale", service)
        command = self.stores.windows_refresh_cmd([r"C:\Program Files\Python\python.exe", r"C:\Users\A B\tool.py", "stores", "refresh-registered"])
        self.assertIn('"C:\\Program Files\\Python\\python.exe"', command)
        self.assertIn('"C:\\Users\\A B\\tool.py"', command)
        self.assertEqual(Path("D:/data/stores-refresh.cmd"), self.stores.windows_schedule_destination(Path("D:/data")), )

    def test_fast_mine_prefix_prefers_structural_python(self):
        tool = self.tmp / "uv-tools" / "mempalace" / "Scripts"
        tool.mkdir(parents=True)
        interpreter = tool / "python.exe"
        interpreter.write_text("interp", encoding="utf-8")
        launcher = tool / "mempalace.exe"
        launcher.write_text("#! /not/used/python\n", encoding="utf-8")
        with unittest.mock.patch.object(self.stores.os, "name", "nt"):
            prefix = self.stores.fast_mine_prefix(str(launcher))
        self.assertEqual(str(interpreter), prefix[0])
        self.assertTrue(prefix[1].endswith("mempalace_fast_mine.py"))
        spaced = self.tmp / "Program Files" / "python"
        spaced.parent.mkdir()
        spaced.write_text("py", encoding="utf-8")
        script = self.tmp / "mempalace"
        script.write_text(f"#!{spaced}\n", encoding="utf-8")
        prefix = self.stores.fast_mine_prefix(str(script))
        self.assertEqual(str(spaced), prefix[0])

    def test_windows_spawn_and_stop_do_not_need_posix(self):
        flags = self.stores.windows_spawn_flags()
        self.assertEqual(flags, 0x00000008 | 0x00000200 | 0x08000000, )
        self.assertEqual(["taskkill", "/F", "/T", "/PID", "9"], self.stores.windows_stop_command(9), )
        kwargs = self.stores.refresh_spawn_kwargs()
        if os.name == "nt":
            self.assertIn("creationflags", kwargs)
            self.assertNotIn("start_new_session", kwargs)
        else:
            self.assertTrue(kwargs.get("start_new_session"))
            self.assertIsNone(self.stores._windows_cpu_ticks(os.getpid()))

    def test_project_relative_casefolds_drive_letters(self):
        relative = self.stores._project_relative(r"C:\Repo\src\Foo.java", r"c:\repo")
        self.assertEqual("src/Foo.java", relative)
        split = load_split()
        self.assertEqual("src/Foo.java", split.relativize(r"C:\Repo\src\Foo.java"))

    def test_git_diff_disables_quotepath(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
        (repo / "a.py").write_text("a\n", encoding="utf-8")
        subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-m", "a"], cwd=repo, check=True, capture_output=True)
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
        (repo / "café.py").write_text("c\n", encoding="utf-8")
        subprocess.run(["git", "add", "café.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-m", "c"], cwd=repo, check=True, capture_output=True)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
        seen: list[tuple[str, ...]] = []
        real = self.stores._git

        def spy(cwd, *args):
            seen.append(args)
            return real(cwd, *args)

        with unittest.mock.patch.object(self.stores, "_git", side_effect=spy):
            names = self.stores.incremental_mine_paths(repo, base, head)
        self.assertEqual(["café.py"], names)
        self.assertTrue(any("core.quotepath=false" in args for args in seen))

    def test_nongit_full_mine_does_not_rewrite_gitignore(self):
        snapshot = self.tmp / "snap"
        (snapshot / "src").mkdir(parents=True)
        (snapshot / "chaos-engine").mkdir()
        (snapshot / "src" / "a.py").write_text("x\n", encoding="utf-8")
        (snapshot / "chaos-engine" / "SKILL.md").write_text("h\n", encoding="utf-8")
        ignore = snapshot / ".gitignore"
        ignore.write_text("keep\n", encoding="utf-8")
        before = ignore.read_bytes()
        seen = []

        def invoke(command, cwd):
            seen.append(ignore.read_bytes())
            return 0

        self.stores._mine_full_tree(snapshot, invoke, ["mempalace", "mine", str(snapshot)])
        self.assertEqual([before], seen)
        self.assertEqual(before, ignore.read_bytes())

    def test_refresh_graphify_stages_beside_the_target(self):
        project = self.tmp / "proj"
        project.mkdir()
        target_parent = self.tmp / "out"
        target_parent.mkdir()
        staged = []

        def invoke(command, cwd):
            out = Path(command[command.index("--out") + 1])
            staged.append(out)
            produced = out / "graphify-out"
            produced.mkdir(parents=True)
            (produced / "graph.json").write_text("{}\n", encoding="utf-8")
            (produced / "manifest.json").write_text("{}\n", encoding="utf-8")
            return 0

        with unittest.mock.patch.object(self.stores, "resolve_graph_out", return_value=target_parent / "graphify-out"), \
             unittest.mock.patch.object(self.stores, "_store_tool", return_value="graphify"), \
             unittest.mock.patch.object(self.stores, "store_revision", return_value="ab" * 20):
            self.stores._refresh_graphify(project, snapshot=project, scratch=self.tmp / "scratch", revision="ab" * 20, invoke=invoke)
        self.assertTrue(staged)
        self.assertEqual(target_parent, staged[0].parent)
        self.assertTrue((target_parent / "graphify-out" / "graph.json").is_file())

    def test_store_coverage_and_knowledge_graph_path(self):
        palace = self.tmp / "mempalace"
        palace.mkdir()
        with unittest.mock.patch.object(self.stores, "resolve_palace", return_value=palace), \
             unittest.mock.patch.object(self.stores, "resolve_graph_out", return_value=self.tmp / "graphify-out"):
            report = self.stores.store_coverage(self.tmp)
        self.assertEqual(str(palace / "knowledge_graph.sqlite3"), report["knowledgeGraph"])
        path = self.stores.ensure_knowledge_graph(palace)
        self.assertEqual(palace / "knowledge_graph.sqlite3", path)
        self.assertTrue(path.is_file())
        self.assertIn("mempalace", report)

    def test_python_cli_follows_the_os(self):
        with unittest.mock.patch.object(self.stores.os, "name", "nt"):
            self.assertEqual("py -3", self.stores.python_cli())
        with unittest.mock.patch.object(self.stores.os, "name", "posix"):
            self.assertEqual("python3", self.stores.python_cli())
        dependencies = load_split_module("dependencies")
        heal = load_split_module("official_self_heal")
        with unittest.mock.patch.object(dependencies.os, "name", "nt"), \
             unittest.mock.patch.object(heal.os, "name", "nt"):
            self.assertEqual("py -3", dependencies.python_cli())
            self.assertEqual("py -3", heal.python_cli())

    def test_host_excludes_match_dependencies(self):
        dependencies = load_split_module("dependencies")
        split = load_split()
        self.assertEqual(self.stores.HOST_EXCLUDE_PREFIXES, dependencies.HOST_EXCLUDE_PREFIXES)
        self.assertEqual(self.stores.HOST_EXCLUDE_PREFIXES, split.HOST_EXCLUDE_PREFIXES)
        self.assertEqual((".agents/", ".claude/", ".codex/", ".cursor/", ".gemini/", ".github/hooks/", ".grok/", ".opencode/", "plugins/"), self.stores.HOST_EXCLUDE_PREFIXES, )
        mined = self.stores.mine_harness_excludes()
        for prefix in self.stores.HOST_EXCLUDE_PREFIXES:
            self.assertIn(prefix, mined)

    def test_snapshot_source_is_judged_as_the_repository_file(self):
        dependencies = load_split_module("dependencies")
        project = self.tmp / "proj"
        project.mkdir()
        (project / "keep.py").write_text("x\n", encoding="utf-8")
        snapshot = project / ".git" / "chaos-engine" / "store-snapshot"
        self.assertFalse(dependencies._prunable_source(project, str(snapshot / "keep.py"), []))
        self.assertTrue(dependencies._prunable_source(project, str(snapshot / "gone.md"), []))
        self.assertFalse(dependencies._prunable_source(project, "/elsewhere/outside.py", []))

    def test_harness_class_ignores_identifier_case(self):
        split = load_split()
        self.assertFalse(split.is_harness_path("src/OrderService.java"))
        self.assertFalse(split.is_harness_path("src/order_service.py"))
        self.assertTrue(split.is_harness_path(".claude/skills/x/SKILL.md"))
        self.assertTrue(split.is_harness_path("plugins/chaos-engine/plugin.json"))
        hits = [{"path": "src/OrderService.java", "section": "OrderService", "label": "OrderService"}, {"path": "chaos-engine/OrderService.md", "section": "OrderService", "label": "OrderService"}, ]
        kept = split.apply_path_predicate("OrderService", hits)
        self.assertEqual({"src/OrderService.java", "chaos-engine/OrderService.md"}, {hit["path"] for hit in kept}, )

    def test_content_walk_skips_plugin_trees(self):
        root = self.tmp / "tree"
        (root / "plugins" / "x").mkdir(parents=True)
        (root / "src").mkdir()
        (root / "plugins" / "x" / "a.txt").write_text("a\n", encoding="utf-8")
        (root / "src" / "b.txt").write_text("b\n", encoding="utf-8")
        first = self.stores.project_content_revision(root)
        (root / "plugins" / "x" / "a.txt").write_text("changed\n", encoding="utf-8")
        self.assertEqual(first, self.stores.project_content_revision(root))
        (root / "AGENTS.md").write_text("<!-- updated by Activate clients -->\n", encoding="utf-8")
        (root / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
        (root / "GEMINI.md").write_text("@AGENTS.md\n", encoding="utf-8")
        self.assertEqual(first, self.stores.project_content_revision(root))

    def test_refresh_prunes_drawers_with_sqlite(self):
        calls = []
        project = self.tmp / "proj"
        project.mkdir()
        palace = self.tmp / "mempalace"
        palace.mkdir()

        def invoke(command, cwd):
            return 0

        with unittest.mock.patch.object(self.stores, "_store_tool", return_value="mempalace"), \
             unittest.mock.patch.object(self.stores, "resolve_palace", return_value=palace), \
             unittest.mock.patch.object(self.stores, "fast_mine_prefix", return_value=["mempalace"]), \
             unittest.mock.patch.object(self.stores, "incremental_mine_paths", return_value=[]), \
             unittest.mock.patch.object(self.stores, "read_wing", return_value=None), \
             unittest.mock.patch.object(self.stores, "_prune_palace_drawers", side_effect=lambda cwd: calls.append(cwd), create=True), \
             unittest.mock.patch.object(self.stores, "store_revision", return_value="ab" * 20):
            self.stores._refresh_mempalace(project, snapshot=project, primary=project, revision="ab" * 20, invoke=invoke)
        self.assertEqual([project], calls)

    def test_refresh_registered_command_is_wired(self):
        self.assertTrue(callable(self.stores.refresh_registered))
        with unittest.mock.patch.object(self.stores, "_registered_refresh_roots", return_value=[]):
            self.assertEqual(0, self.stores.refresh_registered())

    def test_wake_locator_is_empty_when_absent(self):
        wake = load_split_module("wake_pack")
        self.assertEqual("", wake.session_start_locator(self.tmp))
        self.assertEqual(0, len(wake.session_start_locator(self.tmp).encode("utf-8")))

    def test_refresh_pulls_origin_main_and_runs_memory_sync_488(self):
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp)
            origin = sandbox / "origin.git"
            primary = sandbox / "primary"
            other = sandbox / "other"
            subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
            subprocess.run(["git", "clone", str(origin), str(primary)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(primary), "checkout", "-B", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(primary), "config", "user.email", "s@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(primary), "config", "user.name", "Stores"], check=True)
            (primary / "a.py").write_text("print(1)\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(primary), "add", "a.py"], check=True)
            subprocess.run(["git", "-C", str(primary), "commit", "-m", "c1"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(primary), "push", "-u", "origin", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(primary), "remote", "set-head", "origin", "main"], check=True, capture_output=True)

            # Advance origin/main from another clone while primary main is behind.
            subprocess.run(["git", "clone", str(origin), str(other)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(other), "checkout", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(other), "config", "user.email", "o@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(other), "config", "user.name", "Other"], check=True)
            (other / "b.py").write_text("print(2)\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(other), "add", "b.py"], check=True)
            subprocess.run(["git", "-C", str(other), "commit", "-m", "c2"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(other), "push", "origin", "main"], check=True, capture_output=True)
            upstream_sha = subprocess.check_output(["git", "-C", str(other), "rev-parse", "HEAD"], text=True).strip()

            (primary / ".memory").mkdir()
            (primary / ".memory" / "config.json").write_text("{}\n", encoding="utf-8")
            calls: list[list[str]] = []

            def runner(command, cwd):
                calls.append(list(command))
                if "extract" in command:
                    out = Path(command[command.index("--out") + 1]) / "graphify-out"
                    out.mkdir(parents=True, exist_ok=True)
                    (out / "graph.json").write_text("{}\n", encoding="utf-8")
                    (out / "manifest.json").write_text("{}\n", encoding="utf-8")
                return 0

            original_which = self.stores.shutil.which

            def which(name, *args, **kwargs):
                if name in {"graphify", "mempalace", "memory"}:
                    return f"/tools/{name}"
                return original_which(name, *args, **kwargs)

            palace = sandbox / "palace"
            palace.mkdir()
            conn = sqlite3.connect(palace / "sqlite_exact.sqlite3")
            conn.execute("create table documents (id integer primary key, body text)")
            conn.execute("insert into documents (body) values ('x')")
            conn.commit()
            conn.close()

            with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(palace)}), \
                 unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which):
                self.assertEqual(0, self.stores.refresh(primary, if_stale=True, runner=runner))

            local_sha = subprocess.check_output(["git", "-C", str(primary), "rev-parse", "HEAD"], text=True).strip()
            self.assertEqual(upstream_sha, local_sha)
            self.assertTrue(any("graphify" in cmd[0] for cmd in calls))
            self.assertTrue(any("mempalace" in cmd[0] for cmd in calls))
            self.assertTrue(any("memory" in cmd[0] and "sync" in cmd for cmd in calls))

            # Second --if-stale refresh skips all three stores.
            calls.clear()
            with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(palace)}), \
                 unittest.mock.patch.object(self.stores.shutil, "which", side_effect=which):
                self.assertEqual(0, self.stores.refresh(primary, if_stale=True, runner=runner))
            self.assertEqual([], calls)

            # Dirty primary checkout behind origin/main blocks with fix-next.
            (other / "c.py").write_text("print(3)\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(other), "add", "c.py"], check=True)
            subprocess.run(["git", "-C", str(other), "commit", "-m", "c3"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(other), "push", "origin", "main"], check=True, capture_output=True)
            (primary / "a.py").write_text("dirty\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, r"fix-next:"):
                self.stores.refresh(primary, if_stale=True, runner=runner)


class BrainNodeTest(unittest.TestCase):
    """Issue 535 slice: status words, one localhost fact bank, per-repo Graphify."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.sandbox = Path(self.temporary.name)
        self.stores = load_stores()

    def _status(self, home: Path) -> tuple[str, str, list[str]]:
        import socket
        import urllib.request

        calls: list[str] = []

        def refuse(*_args, **_kwargs):
            calls.append("network")
            raise AssertionError("network")

        with unittest.mock.patch.object(socket, "socket", side_effect=refuse), \
             unittest.mock.patch.object(socket, "create_connection", side_effect=refuse), \
             unittest.mock.patch.object(urllib.request, "urlopen", side_effect=refuse), \
             contextlib.redirect_stdout(io.StringIO()) as captured:
            state = self.stores.brain_status(home=home)
        return state, captured.getvalue(), calls

    def test_unconfigured_brain_status_makes_no_network_call(self):
        home = self.sandbox / "home"
        home.mkdir()
        state, printed, calls = self._status(home)
        self.assertEqual("off", state)
        self.assertEqual("off\n", printed)
        self.assertEqual([], calls)

        config = home / ".config" / "chaos-engine" / "brain.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"bind": "127.0.0.1"}), encoding="utf-8")
        state, printed, calls = self._status(home)
        self.assertEqual("local", state)
        self.assertEqual("local\n", printed)
        self.assertEqual([], calls)

        config.write_text(json.dumps({"bind": "brain.example"}), encoding="utf-8")
        state, printed, calls = self._status(home)
        self.assertEqual("remote", state)
        self.assertEqual("remote\n", printed)
        self.assertEqual([], calls)

        config.write_text("{", encoding="utf-8")
        state, printed, calls = self._status(home)
        self.assertEqual("error", state)
        self.assertEqual("error\n", printed)
        self.assertEqual([], calls)

        config.write_text(json.dumps({"bind": "0.0.0.0"}), encoding="utf-8")
        state, printed, calls = self._status(home)
        self.assertEqual("error", state)
        self.assertEqual("error\n", printed)
        self.assertEqual([], calls)

    def test_two_project_directories_share_one_localhost_fact_bank(self):
        with self.assertRaisesRegex(ValueError, "localhost"):
            self.stores.serve_fact_bank(host="0.0.0.0")
        bank = self.stores.serve_fact_bank(host="127.0.0.1", port=0)
        self.addCleanup(bank.close)
        self.assertEqual("127.0.0.1", bank.host)
        self.assertNotEqual(0, bank.port)

        alpha = self.sandbox / "alpha"
        beta = self.sandbox / "beta"
        alpha.mkdir()
        beta.mkdir()
        self.stores.fact_save(bank, alpha, "user", "shared-fact")
        hits = self.stores.fact_retrieve(bank, beta, "shared-fact")
        self.assertEqual([{"project": str(alpha.resolve()), "scope": "user", "text": "shared-fact"}], hits, )
        self.stores.fact_save(bank, alpha, "project", "from-alpha")
        labelled = self.stores.fact_retrieve(bank, beta, "from-alpha")
        self.assertEqual(str(alpha.resolve()), labelled[0]["project"])
        self.assertEqual("project", labelled[0]["scope"])

    def test_graphify_edge_does_not_cross_repositories(self):
        alpha = self.sandbox / "alpha"
        beta = self.sandbox / "beta"
        alpha.mkdir()
        beta.mkdir()
        git = shutil.which("git")
        self.assertIsNotNone(git)
        for repo in (alpha, beta):
            subprocess.run([git, "init"], cwd=repo, check=True, capture_output=True)
        edge = {"source": "alpha.py", "target": "helper.py", "relation": "calls"}
        self.stores.write_graph_edge(alpha, edge)
        self.assertNotEqual(self.stores.resolve_graph_out(alpha).resolve(), self.stores.resolve_graph_out(beta).resolve(), )
        self.assertEqual([edge], self.stores.graph_edges(alpha))
        self.assertEqual([], self.stores.graph_edges(beta))
        bank = self.stores.serve_fact_bank()
        self.addCleanup(bank.close)
        self.stores.fact_save(bank, alpha, "project", "calls helper.py")
        self.assertEqual([], self.stores.graph_edges(beta))
        self.assertFalse((self.stores.resolve_graph_out(beta) / "graph.json").exists())

    def test_mempalace_yaml_not_gitignored(self):
        import subprocess
        res = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "mempalace.yaml"], capture_output=True, text=True, check=False, )
        self.assertNotEqual(0, res.returncode, res.stdout)

    def test_issue_697_composite_wal_progress_survives_900s_and_fails_when_stalled(self):
        from unittest import mock

        wal = self.sandbox / "sqlite_exact.sqlite3-wal"
        wal.write_bytes(b"seed")

        class FakeProc:
            def __init__(self, polls: list[int | None]):
                self._polls = list(polls)
                self.pid = 424242
                self.returncode = 0

            def poll(self):
                return self._polls.pop(0) if self._polls else 0

            def wait(self):
                self.returncode = -9
                return -9

        # Virtual clock advances past 120s and 900s while WAL grows; succeeds when finished.
        ticks, wal_sizes = iter([0.0, 0.0, 500.0, 500.0, 1000.0, 1000.0, 1001.0]), [100, 200, 300]
        fake_sig = lambda _p: ((str(wal), wal_sizes.pop(0) if wal_sizes else 300, 1),)
        with mock.patch("subprocess.Popen", return_value=FakeProc([None, None, None, 0])), \
             mock.patch.object(self.stores, "process_tree_cpu", return_value=None), \
             mock.patch.object(self.stores, "_storage_progress_signal", side_effect=fake_sig), \
             mock.patch("time.sleep"), mock.patch("time.monotonic", side_effect=lambda: next(ticks, 1001.0)):
            completed = self.stores.run_until_stalled(["mempalace", "mine"], stall_seconds=120.0, wall_clock_seconds=900.0, extend_wall_on_progress=True, progress_paths=[wal], capture_output=True, text=True)
            self.assertEqual(0, completed.returncode)

        stall_ticks = iter([0.0, 0.0, 10.0, 10.0, 135.0, 135.0])
        with mock.patch("subprocess.Popen", return_value=FakeProc([None] * 10)), \
             mock.patch.object(self.stores, "process_tree_cpu", return_value=None), \
             mock.patch.object(self.stores, "_storage_progress_signal", return_value=((str(wal), 300, 300),)), \
             mock.patch.object(self.stores, "stop_process_tree") as stopped, \
             mock.patch("time.sleep"), mock.patch("time.monotonic", side_effect=lambda: next(stall_ticks, 135.0)):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.stores.run_until_stalled(["mempalace", "mine"], stall_seconds=120.0, wall_clock_seconds=900.0, extend_wall_on_progress=True, progress_paths=[wal], capture_output=True)
            stopped.assert_called_once()

    def test_issue_736_non_git_fingerprint_ignores_managed_instruction_inventory_and_replace_restore(self):
        import runtime.instruction_mode as instruction_mode

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / "src").mkdir()
            (proj / "src" / "app.py").write_text("print('v1')\n", encoding="utf-8")
            (proj / "README.md").write_text("# Demo\n", encoding="utf-8")
            baseline = self.stores.project_content_revision(proj)

            # Root and nested Class I / Class P managed instruction files must not alter non-git revision
            (proj / "AGENT.md").write_text("agent rules\n", encoding="utf-8")
            (proj / "AGENTS.override.md").write_text("override\n", encoding="utf-8")
            (proj / "CLAUDE.local.md").write_text("personal\n", encoding="utf-8")
            (proj / "opencode.json").write_text('{"$schema":"https://opencode.ai/config.json"}\n', encoding="utf-8")
            (proj / "src" / "AGENTS.md").write_text("nested agents\n", encoding="utf-8")
            (proj / "src" / "CLAUDE.md").write_text("nested claude\n", encoding="utf-8")
            (proj / "src" / "GEMINI.md").write_text("nested gemini\n", encoding="utf-8")
            (proj / "src" / "CLAUDE.local.md").write_text("nested local\n", encoding="utf-8")
            self.assertEqual(baseline, self.stores.project_content_revision(proj))

            graph_out = self.stores.resolve_graph_out(proj)
            graph_out.mkdir(parents=True, exist_ok=True)
            (graph_out / "manifest.json").write_text('{"files":{}}\n', encoding="utf-8")
            (graph_out / "graph.json").write_text('{"nodes":[],"edges":[]}\n', encoding="utf-8")
            self.stores.write_marker(graph_out, baseline)
            self.assertTrue(self.stores.graph_freshness(proj)[0])

            outcome = instruction_mode.begin_replace(proj, yes=True, dry_run=False, consumer=False, scope="project", allow_dirty=True, force_source=False, include_local=True)
            stamp = str(outcome["stamp"])
            instruction_mode.restore(proj, stamp)
            self.assertEqual(baseline, self.stores.project_content_revision(proj))
            self.assertTrue(self.stores.graph_freshness(proj)[0])

            # Real source file edit still changes the content digest
            (proj / "src" / "app.py").write_text("print('v2')\n", encoding="utf-8")
            self.assertNotEqual(baseline, self.stores.project_content_revision(proj))

    def test_sqlite_quick_check_stamp_cache_timeout_fallback_and_corruption_detection(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "sqlite_exact.sqlite3"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE drawers (id INTEGER PRIMARY KEY, body TEXT)")
            for idx in range(50):
                conn.execute("INSERT INTO drawers (body) VALUES (?)", (f"row-{idx}",))
            conn.commit()
            conn.close()

            self.stores._QUICK_CHECK_CACHE.clear()
            self.assertEqual("ok", self.stores.sqlite_quick_check(db_path))
            stamp_file = Path(td) / ".quick-check-stamp.json"
            self.assertTrue(stamp_file.is_file())
            self.assertFalse(Path(f"{db_path}-wal").exists())

            # Cached call returns "ok" without opening sqlite3 again
            with unittest.mock.patch.object(self.stores.sqlite3, "connect", side_effect=AssertionError("cache miss")):
                self.assertEqual("ok", self.stores.sqlite_quick_check(db_path))

            # Simulated timeout triggers progress-handler abort + <5ms structural schema fallback
            self.stores._QUICK_CHECK_CACHE.clear()
            stamp_file.unlink()
            clock = iter([0.0, 10.0, 10.0, 10.0])
            with unittest.mock.patch.object(self.stores.time, "monotonic", side_effect=lambda: next(clock, 10.0)):
                # Force progress handler callback every 1 opcode so _on_step fires immediately
                orig_connect = self.stores.sqlite3.connect

                class WrappedConn:
                    def __init__(self, real):
                        self._real = real

                    def set_progress_handler(self, fn, n):
                        return self._real.set_progress_handler(fn, 1 if fn is not None else 0)

                    def __getattr__(self, item):
                        return getattr(self._real, item)

                with unittest.mock.patch.object(
                    self.stores.sqlite3, "connect", side_effect=lambda *a, **kw: WrappedConn(orig_connect(*a, **kw))
                ):
                    self.assertEqual("ok", self.stores.sqlite_quick_check(db_path, max_seconds=0.05))

            # Corrupt header fails immediately
            bad_path = Path(td) / "corrupt.sqlite3"
            bad_path.write_bytes(b"NOT_A_SQLITE_DB_" * 16)
            self.assertNotEqual("ok", self.stores.sqlite_quick_check(bad_path))

    def test_set_aside_and_ensure_exact_target_allow_quick_check_stamp(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("ce_deps_stamp_ci", runtime_root(ROOT) / "dependencies.py")
        assert spec and spec.loader
        deps = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(deps)
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            palace = proj / ".chaos-engine-state" / "mempalace"
            palace.mkdir(parents=True)
            (palace / ".quick-check-stamp.json").write_text("{}\n", encoding="utf-8")
            created = deps.ensure_mempalace_exact_target(proj)
            self.assertTrue(created.is_file())
            aside = deps.set_aside_mempalace_index(proj)
            self.assertIsNotNone(aside)
            self.assertFalse((palace / ".quick-check-stamp.json").exists())
            recreated = deps.ensure_mempalace_exact_target(proj)
            self.assertTrue(recreated.is_file())

    def test_issue_697_wall_budget_env_and_only_flag(self):
        from unittest import mock

        with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_WALL_SECONDS": "0", "CHAOS_ENGINE_STORE_MAX_WALL_SECONDS": "0"}):
            self.assertIsNone(self.stores.store_wall_seconds())
            self.assertIsNone(self.stores.store_max_wall_seconds())
        with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_WALL_SECONDS": "1800"}):
            self.assertEqual(1800.0, self.stores.store_wall_seconds())


def load_split():
    return load_split_module("corpus_split")


def load_split_module(name: str):
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"ce_{name}_ws2", runtime_root(ROOT) / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    unittest.main()


def test_maybe_spawn_refresh_skips_isolated_mempalace_override(tmp_path: Path, monkeypatch):
    import runtime.stores as st

    called = []
    monkeypatch.setenv("CHAOS_ENGINE_STORE_REFRESH", "1")
    monkeypatch.setenv("CHAOS_ENGINE_MEMPALACE", str(tmp_path / "isolated-no-palace"))
    result = st.maybe_spawn_refresh(ROOT, popen=lambda *a, **kw: called.append((a, kw)))
    assert result == "skipped"
    assert called == []


def test_ensure_store_snapshot_prunes_orphaned_index_lock(tmp_path: Path, monkeypatch):
    import runtime.stores as st

    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (
        ["git", "init", "-q", "-b", "main", str(repo)],
        ["git", "-C", str(repo), "config", "user.name", "Test"],
        ["git", "-C", str(repo), "config", "user.email", "test@example.invalid"],
    ):
        subprocess.run(args, check=True)
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)
    rev = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    common = repo / ".git"
    with st.refresh_lock(common):
        snap = st.ensure_store_snapshot(repo, common, rev)
        lock = common / "worktrees" / "store-snapshot" / "index.lock"
        lock.write_text("stale\n", encoding="utf-8")
        (repo / "README.md").write_text("v2\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "v2"], check=True)
        rev2 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
        monkeypatch.setattr(st, "_live_git_holds_snapshot", lambda *_a: False)
        snap2 = st.ensure_store_snapshot(repo, common, rev2)
        assert snap2 == snap
        assert not lock.exists()
        assert subprocess.check_output(["git", "-C", str(snap2), "rev-parse", "HEAD"], text=True).strip() == rev2

        # Live git holder protects lock; symlink lock is never unlinked.
        lock.write_text("live\n", encoding="utf-8")
        monkeypatch.setattr(st, "_live_git_holds_snapshot", lambda *_a: True)
        assert st._prune_orphaned_snapshot_locks(common, snap2) == []
        assert lock.is_file()
        lock.unlink()
        target = tmp_path / "outside.txt"
        target.write_text("keep\n", encoding="utf-8")
        lock.symlink_to(target)
        monkeypatch.setattr(st, "_live_git_holds_snapshot", lambda *_a: False)
        assert st._prune_orphaned_snapshot_locks(common, snap2) == []
        assert target.read_text(encoding="utf-8") == "keep\n"


def test_linked_worktree_drift_allows_edit_while_true_stale_blocks_812(tmp_path: Path) -> None:
    import importlib.util

    rj_path = Path(__file__).resolve().parents[2] / "harness" / "hooks" / "retrieve_justification.py"
    spec = importlib.util.spec_from_file_location("ce_rj_812", rj_path)
    assert spec is not None and spec.loader is not None
    rj = importlib.util.module_from_spec(spec)
    sys.modules["ce_rj_812"] = rj
    spec.loader.exec_module(rj)

    proj = tmp_path / "wt"
    proj.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(proj)], check=True)
    subprocess.run(["git", "-C", str(proj), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(proj), "config", "user.email", "t@example.invalid"], check=True)
    (proj / "base.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(proj), "add", "base.py"], check=True)
    subprocess.run(["git", "-C", str(proj), "commit", "-qm", "init"], check=True)
    (proj / "base.py").write_text("x = 2\n", encoding="utf-8")

    receipt = proj / ".chaos-engine-state" / "research-receipt.md"
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(
        'retrieve: used\n{"freshness": {"status": "worktree-drift", "defaultBranchFresh": true}, "hits": [{"path": "other.py"}]}\n',
        encoding="utf-8",
    )
    assert rj.impact_edit_block_reason(
        project=proj,
        event_name="PreToolUse",
        tool_name="Edit",
        session_id="s812",
        tool_input={"file_path": "base.py"},
    ) is None

    receipt.write_text(
        'retrieve: used\n{"freshness": {"status": "stale"}, "hits": [{"path": "base.py"}]}\n',
        encoding="utf-8",
    )
    blocked = rj.impact_edit_block_reason(
        project=proj,
        event_name="PreToolUse",
        tool_name="Edit",
        session_id="s812",
        tool_input={"file_path": "base.py"},
    )
    assert blocked is not None and "refresh first." in blocked


def test_ws4_graphify_diff_scoped_and_empty_fast_path(tmp_path: Path, monkeypatch) -> None:
    import importlib.util

    st_path = Path(__file__).resolve().parents[2] / "harness" / "runtime" / "stores.py"
    spec = importlib.util.spec_from_file_location("ce_stores_ws4", st_path)
    assert spec is not None and spec.loader is not None
    st = importlib.util.module_from_spec(spec)
    sys.modules["ce_stores_ws4"] = st
    spec.loader.exec_module(st)

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.invalid"], check=True)
    files = {f"f{i}.py": f"def f{i}(): return {i}\n" for i in range(6)}
    for name, content in files.items():
        (repo / name).write_text(content, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)
    rev1 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    target = st.resolve_graph_out(repo)
    target.mkdir(parents=True, exist_ok=True)
    (target / "graph.json").write_text(
        json.dumps(
            {
                "nodes": [{"id": "n0", "source_file": "f0.py"}, {"id": "n1", "source_file": "f1.py"}],
                "edges": [{"source": "n1", "target": "n0"}, {"source": "n0", "target": "n2"}],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (target / "manifest.json").write_text(
        json.dumps({"files": {name: 1 for name in files}}) + "\n",
        encoding="utf-8",
    )
    (target / "documentation-pages.json").write_text('{"pages": []}\n', encoding="utf-8")
    st.write_marker(target, rev1)

    monkeypatch.setattr(st, "_store_tool", lambda name: name)
    # 1) Empty diff fast-path skips extract.
    calls: list[list[str]] = []
    st._refresh_graphify(repo, snapshot=repo, scratch=tmp_path / "scr", revision=rev1, invoke=lambda cmd, _cwd: calls.append(cmd) or 0)
    assert calls == []

    # 2) 1 changed file (1/6 <= 25%) uses diff-scoped extract, merges nodes, and skips doc index.
    (repo / "f1.py").write_text("def f1(): return 99\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "f1.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "edit f1"], check=True)
    rev2 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    def fake_invoke(cmd, _cwd):
        calls.append(cmd)
        src = Path(cmd[cmd.index("extract") + 1])
        out = Path(cmd[cmd.index("--out") + 1]) / "graphify-out"
        out.mkdir(parents=True, exist_ok=True)
        assert (src / "f1.py").is_file() and not (src / "f0.py").exists()
        (out / "graph.json").write_text(
            json.dumps({"nodes": [{"id": "n1_new", "source_file": "f1.py"}], "edges": []}) + "\n",
            encoding="utf-8",
        )
        (out / "manifest.json").write_text('{"files": {"f1.py": 2}}\n', encoding="utf-8")
        return 0

    doc_calls: list[Path] = []
    monkeypatch.setattr(st, "_apply_documentation_index", lambda *a: doc_calls.append(a[0]) or {"pages": []})
    st._refresh_graphify(repo, snapshot=repo, scratch=tmp_path / "scr2", revision=rev2, invoke=fake_invoke)
    assert len(calls) == 1
    assert doc_calls == []
    merged_graph = json.loads((target / "graph.json").read_text(encoding="utf-8"))
    merged_ids = {n["id"] for n in merged_graph["nodes"]}
    assert merged_ids == {"n0", "n1_new"}
    assert merged_graph["edges"] == [{"source": "n0", "target": "n2"}]

    # 2b) Git copy (C) keeps old_rel nodes and manifest entry alive while indexing the new copy.
    (repo / "f0_copy.py").write_text(files["f0.py"], encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "f0_copy.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "copy f0"], check=True)
    rev_copy = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    orig_diff_status = st._graphify_git_diff_status
    monkeypatch.setattr(st, "_graphify_git_diff_status", lambda *_a: [("C100", "f0_copy.py", "f0.py")])

    def copy_invoke(cmd, _cwd):
        calls.append(cmd)
        src = Path(cmd[cmd.index("extract") + 1])
        out = Path(cmd[cmd.index("--out") + 1]) / "graphify-out"
        out.mkdir(parents=True, exist_ok=True)
        assert (src / "f0_copy.py").is_file() and not (src / "f0.py").exists()
        (out / "graph.json").write_text(
            json.dumps({"nodes": [{"id": "n0_copy", "source_file": "f0_copy.py"}], "edges": []}) + "\n",
            encoding="utf-8",
        )
        (out / "manifest.json").write_text('{"files": {"f0_copy.py": 1}}\n', encoding="utf-8")
        return 0

    st._refresh_graphify(repo, snapshot=repo, scratch=tmp_path / "scr_copy", revision=rev_copy, invoke=copy_invoke)
    monkeypatch.setattr(st, "_graphify_git_diff_status", orig_diff_status)
    copy_graph = json.loads((target / "graph.json").read_text(encoding="utf-8"))
    assert {n["id"] for n in copy_graph["nodes"]} == {"n0", "n1_new", "n0_copy"}
    copy_manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))["files"]
    assert "f0.py" in copy_manifest and "f0_copy.py" in copy_manifest

    # 3) .gitignore change forces full-snapshot extract.
    calls.clear()
    (repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", ".gitignore"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "ignore"], check=True)
    rev3 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    def full_invoke(cmd, _cwd):
        calls.append(cmd)
        src = Path(cmd[cmd.index("extract") + 1])
        assert src == repo
        out = Path(cmd[cmd.index("--out") + 1]) / "graphify-out"
        out.mkdir(parents=True, exist_ok=True)
        (out / "graph.json").write_text('{"nodes": [], "edges": []}\n', encoding="utf-8")
        (out / "manifest.json").write_text('{"files": {}}\n', encoding="utf-8")
        return 0

    st._refresh_graphify(repo, snapshot=repo, scratch=tmp_path / "scr3", revision=rev3, invoke=full_invoke)
    assert len(calls) == 1


def test_934_non_repo_store_dir_graphify_advisory_not_blocking(tmp_path: Path) -> None:
    """#934 W1: parent workspace store dir without .git returns non-blocking advisory freshness."""
    import sys as _sys

    hdir = str(ROOT / "harness")
    if hdir not in _sys.path:
        _sys.path.insert(0, hdir)
    from runtime import stores as st

    # assert-justified: tighten newly added #934 test to match real graph_freshness/graphify_doctor_row API without unused kwargs
    store_dir = tmp_path / "workspace"
    (store_dir / "child-repo" / ".git").mkdir(parents=True)
    ok, msg = st.graph_freshness(store_dir)
    assert ok is True
    assert "child-repo:absent" in msg
    row = st.graphify_doctor_row(store_dir)
    assert row is not None
    assert row["status"] == "healthy"
    assert row["detail"] == msg
