"""#6377: retrieve-first and companions are concrete; Grok Bot loads the core card."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess  # nosec B404 - tests run fixed local Git and Python commands.
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import harness_root, references_root, runtime_root, skills_root  # noqa: E402
SOURCE = ROOT
BOT_ENTRY = "chaos-engine/references/bot-entry.md"
CORE = (skills_root(SOURCE) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")


def module_source(path: Path) -> str:
    """Loader text plus ordered part files when the module is split."""
    parts = path.parent / f"{path.stem}_parts"
    chunks = [path.read_text(encoding="utf-8")]
    if parts.is_dir():
        chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
    return "".join(chunks)


def _load(name: str):
    path = SOURCE / f"{name}.py"
    if not path.is_file():
        nested = runtime_root(SOURCE) / f"{name}.py"
        if nested.is_file():
            path = nested
    spec = importlib.util.spec_from_file_location(f"_t6377_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CoreCardTest(unittest.TestCase):
    def test_retrieve_is_a_concrete_step(self):
        self.assertIn("tool.py retrieve", CORE)
        self.assertIn("skipped(<reason>)", CORE)
        self.assertNotIn("first when it pays", CORE)

    def test_companions_load_at_task_start(self):
        self.assertIn("at task start", CORE)
        self.assertNotIn("cards before the first edit", CORE)


class GrokBotTest(unittest.TestCase):
    def test_grok_bot_has_no_auto_loaded_instructions(self):
        hosts = _load("hosts")
        entry = hosts.INSTRUCTION_ONLY_HOSTS["grok-bot"]
        self.assertEqual(BOT_ENTRY, entry["instructions"])

    def test_independent_bots_share_the_entry(self):
        hosts = _load("hosts")
        self.assertEqual(BOT_ENTRY, hosts.INSTRUCTION_ONLY_HOSTS["independent-bot"]["instructions"])
        overlay = _load("worktree_overlay")
        self.assertEqual((BOT_ENTRY,), overlay.HOST_FILES["grok-bot"])

    def test_bot_entry_names_every_startup_step(self):
        body = (references_root(ROOT) / "bot-entry.md").read_text(encoding="utf-8")
        for needle in ("tool.py entry", "skills/chaos-engine/SKILL.md", "companions/style-card.md", "retrieve-first.md", "Grok Bot", "GPT"):
            self.assertIn(needle, body)

    def test_entry_bundle_carries_core_and_companions(self):
        tool = _load("tool")
        bundle = tool.entry_bundle(SOURCE)
        self.assertIn("# ChaosEngine", bundle)
        self.assertIn("Caveman", bundle)
        self.assertIn("Ponytail", bundle)
        self.assertIn("tool.py retrieve", bundle)

    def test_entry_loads_ultra_cards_until_explicit_stop(self):
        """Fresh consumer of entry_bundle, the real start path."""
        tool = _load("tool")
        loaded = tool.entry_files()
        self.assertIn("companions/style-card.md", loaded)
        bundle = tool.entry_bundle(SOURCE)
        self.assertIn("<!-- companions/caveman-ultra.md -->", bundle)
        self.assertIn("<!-- companions/ponytail-ultra.md -->", bundle)
        self.assertNotIn("# Caveman\n\nPlugin adapter", bundle)
        stopped = tool.entry_bundle(SOURCE, "please stop caveman")
        self.assertNotIn("<!-- companions/caveman-ultra.md -->", stopped)
        self.assertIn("<!-- companions/ponytail-ultra.md -->", stopped)
        stopped2 = tool.entry_bundle(SOURCE, "normal mode")
        self.assertNotIn("<!-- companions/caveman-ultra.md -->", stopped2)
        self.assertNotIn("<!-- companions/ponytail-ultra.md -->", stopped2)
        self.assertNotIn("<!-- companions/ponytail-ultra.md -->", tool.entry_bundle(SOURCE, "stop ponytail"), )

    def test_entry_command_applies_the_stop_phrase(self):
        """Drives tool.py main, the documented bot start path."""
        tool = _load("tool")
        argv = ["tool.py", "entry", "please", "stop", "caveman"]
        with unittest.mock.patch.object(sys, "argv", argv):
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                code = tool.main()
        self.assertEqual(0, code)
        printed = stdout.getvalue()
        self.assertNotIn("<!-- companions/caveman-ultra.md -->", printed)
        self.assertIn("<!-- companions/ponytail-ultra.md -->", printed)
        self.assertNotIn("vendor/caveman/skills/caveman/SKILL.md\n", printed)
        with unittest.mock.patch.object(sys, "argv", ["tool.py", "entry", "stop", "ponytail"]):
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                code = tool.main()
        self.assertEqual(0, code)
        printed = stdout.getvalue()
        self.assertIn("<!-- companions/caveman-ultra.md -->", printed)
        self.assertNotIn("<!-- companions/ponytail-ultra.md -->", printed)
        with unittest.mock.patch.object(sys, "argv", ["tool.py", "entry", "normal", "mode"]):
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                code = tool.main()
        self.assertEqual(0, code)
        printed = stdout.getvalue()
        self.assertNotIn("<!-- companions/caveman-ultra.md -->", printed)
        self.assertNotIn("<!-- companions/ponytail-ultra.md -->", printed)

    def test_entry_reprints_one_line_while_unchanged(self):
        tool = _load("tool")
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / ".chaos-engine"
            shutil.copytree(skills_root(SOURCE), installed / "skills")
            shutil.copytree(harness_root(SOURCE) / "companions", installed / "companions")
            shutil.copy(harness_root(SOURCE) / "identity.md", installed / "identity.md")
            first = tool.entry_output(installed)
            self.assertIn("# ChaosEngine", first)
            again = tool.entry_output(installed)
            self.assertEqual(1, len(again.strip().splitlines()))
            self.assertIn("entry --full", again)
            self.assertIn("context summary", again)
            self.assertIn("# ChaosEngine", tool.entry_output(installed, full=True))
            (installed / "companions/style-card.md").write_text("changed", encoding="utf-8")
            self.assertIn("changed", tool.entry_output(installed))

    def test_source_tree_entry_always_prints_the_bundle(self):
        tool = _load("tool")
        self.assertIn("# ChaosEngine", tool.entry_output(SOURCE))
        self.assertIn("# ChaosEngine", tool.entry_output(SOURCE))

    def test_matrix_row_does_not_claim_agents_md(self):
        matrix = (references_root(SOURCE) / "host-parity-matrix.md").read_text(encoding="utf-8")
        row = next(line for line in matrix.splitlines() if line.startswith("| GAP-GROKBOT-HOOKS"))
        self.assertNotIn("reads `AGENTS.md`", row)
        self.assertIn("core card", row)


class StallWatchdogTest(unittest.TestCase):
    """Graphify/MemPalace runs have no wall-clock cap; only a stall stops them (#6377)."""

    def setUp(self):
        self.stores = _load("stores")

    def test_retrieve_has_no_fixed_store_timeout(self):
        retrieve = module_source(runtime_root(SOURCE) / "retrieve.py")
        self.assertNotIn("timeout=store_timeout", retrieve)
        self.assertIn("run_until_stalled", retrieve)

    def test_progressing_process_outlives_the_stall_window(self):
        script = "import time\nend = time.monotonic() + 2.5\nwhile time.monotonic() < end:\n    pass\nprint('ok')"
        completed = self.stores.run_until_stalled([sys.executable, "-c", script], stall_seconds=1, capture_output=True, text=True, timeout=0.1, )
        self.assertEqual(0, completed.returncode)
        self.assertIn("ok", completed.stdout)

    def test_idle_process_is_stopped_as_stalled(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.stores.run_until_stalled([sys.executable, "-c", "import time; time.sleep(30)"], stall_seconds=1, capture_output=True, text=True, )

    def test_ps_fallback_measures_cpu_without_proc(self):
        with unittest.mock.patch.object(self.stores, "_descendant_cpu_ticks", return_value=None):
            self.assertIsNotNone(self.stores.process_tree_cpu(os.getpid()))

    def test_unmeasurable_cpu_still_stops_a_silent_hang(self):
        with unittest.mock.patch.object(self.stores, "process_tree_cpu", return_value=None), \
                unittest.mock.patch.object(self.stores, "OUTPUT_ONLY_STALL_FACTOR", 2):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.stores.run_until_stalled([sys.executable, "-c", "import time; time.sleep(30)"], stall_seconds=1, capture_output=True, text=True, )

    def test_independent_bots_never_drift_from_the_grok_bot_path(self):
        hosts = _load("hosts")
        overlay = _load("worktree_overlay")
        bot = hosts.INSTRUCTION_ONLY_HOSTS["independent-bot"]["instructions"]
        self.assertEqual(hosts.INSTRUCTION_ONLY_HOSTS["grok-bot"]["instructions"], bot)
        self.assertEqual((bot,), overlay.HOST_FILES["grok-bot"])
        matrix = (references_root(SOURCE) / "host-parity-matrix.md").read_text(encoding="utf-8")
        self.assertIn("GAP-BOT-ENTRY", matrix)
        self.assertIn("bot-entry.md", matrix)
        parity = (ROOT / "scripts/ci/agent_harness_parity.json").read_text(encoding="utf-8")
        self.assertIn(bot.removeprefix("chaos-engine/"), parity)

    def test_stall_window_env_override(self):
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STALL_SECONDS": "7"}):
            self.assertEqual(7, self.stores.stall_seconds())
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_STALL_SECONDS": "junk"}):
            self.assertEqual(self.stores.DEFAULT_STALL_SECONDS, self.stores.stall_seconds())

    def test_mine_paths_use_the_watchdog(self):
        dependencies = module_source(runtime_root(SOURCE) / "dependencies.py")
        self.assertNotIn("BACKGROUND_MINE_TIMEOUT_SECONDS", dependencies)
        self.assertIn("run_until_stalled", dependencies)


def _palace(root: Path, documents: int) -> Path:
    palace = root / "palace"
    palace.mkdir()
    connection = sqlite3.connect(palace / "sqlite_exact.sqlite3")
    connection.execute("create table documents (id integer primary key, body text)")
    connection.executemany("insert into documents (body) values (?)", [("x",)] * documents)
    connection.commit()
    connection.close()
    return palace


class EmptyPalaceTest(unittest.TestCase):
    """An existing but empty palace is not an indexed palace (#6377)."""

    def setUp(self):
        self.stores = _load("stores")
        self.tmp = Path(tempfile.mkdtemp())

    def test_drawer_count(self):
        self.assertEqual(0, self.stores.palace_drawer_count(self._make(0)))
        self.assertEqual(3, self.stores.palace_drawer_count(self._make(3, "b")))
        self.assertIsNone(self.stores.palace_drawer_count(self.tmp / "missing"))

    def _make(self, documents, name="a"):
        (self.tmp / name).mkdir()
        return _palace(self.tmp / name, documents)

    def test_empty_palace_is_not_current(self):
        empty = self._make(0)
        with unittest.mock.patch.dict(self.stores._component_current.__globals__, {"resolve_palace": lambda _cwd: empty}):
            self.assertFalse(self.stores._component_current(self.tmp, "mempalace"))
        full = self._make(2, "b")
        with unittest.mock.patch.dict(self.stores._component_current.__globals__, {"resolve_palace": lambda _cwd: full}):
            self.assertFalse(self.stores._component_current(self.tmp, "mempalace"))
        revision = "ab" * 20
        (full / self.stores.GENERIC_MARKER).write_text(json.dumps({"schema_version": 1, "indexed_revision": revision}) + "\n", encoding="utf-8", )
        with unittest.mock.patch.dict(self.stores._component_current.__globals__, {"resolve_palace": lambda _cwd: full, "is_git_work_tree": lambda _cwd: True, "default_branch_commit": lambda _cwd: revision, }, ):
            self.assertTrue(self.stores._component_current(self.tmp, "mempalace"))
        with unittest.mock.patch.dict(self.stores._component_current.__globals__, {"resolve_palace": lambda _cwd: full, "is_git_work_tree": lambda _cwd: True, "default_branch_commit": lambda _cwd: "cd" * 20, }, ):
            self.assertFalse(self.stores._component_current(self.tmp, "mempalace"))

    def test_setup_incomplete_when_empty(self):
        dependencies = _load("dependencies")
        empty = self._make(0)
        with unittest.mock.patch.dict(dependencies.mempalace_project_setup_complete.__globals__, {"mempalace_project_palace": lambda _p: empty}):
            self.assertFalse(dependencies.mempalace_project_setup_complete(self.tmp))


class DoctorEmptyPalaceTest(unittest.TestCase):
    """#260: an existing 0-drawer project palace reports status='empty', never healthy."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.install = _load("install")
        self.empty = _palace(self.tmp, 0)

    def _finding(self, index, *, drawer_count=0):
        stores = {"palace_drawer_count": lambda _p: drawer_count, "resolve_palace": lambda _p: self.empty}
        with unittest.mock.patch.object(self.install, "_load_stores_module", return_value=stores):
            return self.install._mempalace_empty_finding(self.tmp, index)

    def test_running_mine_or_absent_palace_is_not_empty(self):
        self.assertIsNone(self._finding({"status": "running"}))
        self.assertIsNone(self._finding(None, drawer_count=None))

    def test_zero_drawers_with_or_without_mine_record_is_empty(self):
        for state in (None, {"status": "complete"}, {"status": "failed"}, {"status": "interrupted"}):
            finding = self._finding(state)
            self.assertIsNotNone(finding)
            self.assertEqual("empty", finding["status"])
            self.assertIn("0 drawers", finding["detail"])


class SynchronousMineTest(unittest.TestCase):
    """The synchronous upgrade mine never hands float('inf') to a runner (#6377)."""

    def test_unbounded_mine_passes_no_infinite_timeout(self):
        dependencies = _load("dependencies")
        seen = {}

        def runner(args, **kwargs):
            seen.update(kwargs)
            return subprocess.CompletedProcess(args, 0, "", "")

        with unittest.mock.patch.object(dependencies, "resolve_account_launcher", lambda c, **_k: c):
            dependencies._run_transient_mempalace_mine([sys.executable, "-V"], Path.cwd(), runner=runner)
        self.assertIsNone(seen["timeout"])

    def test_traced_subprocess_runner_gets_the_stall_watchdog(self):
        dependencies = _load("dependencies")
        install = _load("install")

        class Reporter:
            def trace(self, _line):
                pass

        traced = install._tracing_dependency_runner(Reporter(), subprocess.run)
        with unittest.mock.patch.object(dependencies, "run_until_stalled") as watchdog, \
                unittest.mock.patch.object(dependencies, "resolve_account_launcher", lambda c, **_k: c):
            watchdog.return_value = subprocess.CompletedProcess([], 0, "", "")
            dependencies._run_transient_mempalace_mine([sys.executable, "-V"], Path.cwd(), runner=traced)
        watchdog.assert_called_once()


class NoResultsTest(unittest.TestCase):
    def test_no_results_text_is_not_used(self):
        retrieve = _load("retrieve")
        self.assertTrue(retrieve.is_empty_result('No results found for: "x"'))
        self.assertFalse(retrieve.is_empty_result("[1] src/Foo.java hit"))


def _git(path: Path, *args: str) -> str:
    git = shutil.which("git") or "git"
    return subprocess.run(  # nosec B603 B607 - resolved git, fixed test argv.
        [git, *args], cwd=path, capture_output=True, text=True, check=True
    ).stdout.strip()


class MaintainTest(unittest.TestCase):
    """`tool.py maintain` keeps checkouts from drifting (#6377)."""

    def setUp(self):
        self.tool = _load("tool")
        self.tmp = Path(tempfile.mkdtemp())
        self.origin = self.tmp / "origin.git"
        _git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.work = self.tmp / "work"
        _git(self.tmp, "clone", "-q", str(self.origin), str(self.work))
        for repo in (self.work,):
            _git(repo, "config", "user.email", "t@example.invalid")
            _git(repo, "config", "user.name", "t")
        (self.work / "a.txt").write_text("one\n", encoding="utf-8")
        (self.work / "b.txt").write_text("keep\n", encoding="utf-8")
        _git(self.work, "add", ".")
        _git(self.work, "commit", "-q", "-m", "one")
        _git(self.work, "push", "-q", "origin", "main")
        other = self.tmp / "other"
        _git(self.tmp, "clone", "-q", str(self.origin), str(other))
        _git(other, "config", "user.email", "t@example.invalid")
        _git(other, "config", "user.name", "t")
        (other / "a.txt").write_text("two\n", encoding="utf-8")
        _git(other, "commit", "-qam", "two")
        _git(other, "push", "-q", "origin", "main")

    def test_fast_forwards_and_keeps_tracked_edits(self):
        (self.work / "b.txt").write_text("local edit\n", encoding="utf-8")
        ok, summary = self.tool.maintain_sync(self.work)
        self.assertTrue(ok, summary)
        self.assertIn("fast-forwarded 1", summary)
        self.assertEqual("two\n", (self.work / "a.txt").read_text(encoding="utf-8"))
        self.assertEqual("local edit\n", (self.work / "b.txt").read_text(encoding="utf-8"))

    def test_skips_off_default_branch(self):
        _git(self.work, "checkout", "-q", "-b", "feature")
        ok, summary = self.tool.maintain_sync(self.work)
        self.assertTrue(ok)
        self.assertIn("skipped", summary)

    def test_reinstall_uses_recorded_source(self):
        root = self.tmp / "core"
        root.mkdir()
        (root / "manifest.json").write_text('{"source": {"repository": "o/r", "branch": "main"}, "distribution": {"id": "portable"}}', encoding="utf-8", )
        commands = self.tool.maintain_commands(root, self.work)
        self.assertIn("o/r", commands[0])
        self.assertNotIn("--distribution", commands[0])
        self.assertIn("doctor", commands[1])
        self.assertEqual(["stores", "refresh", "--if-stale"], commands[2][-3:])
        # #6849: the re-mine runs as a durable background job, never in maintain's foreground.
        self.assertEqual(["job", "start", "stores-refresh", "--"], commands[2][2:6])

    def test_maintain_does_not_pin_recorded_distribution(self):
        """A rerun reidentifies. Maintain must not pin a stale distribution id."""
        root = self.tmp / "repo-dist-core"
        root.mkdir()
        (root / "manifest.json").write_text('{"source": {"repository": "o/r", "branch": "main"}, "distribution": {"id": "repository"}}', encoding="utf-8", )
        reinstall = self.tool.maintain_commands(root, self.work)[0]
        self.assertNotIn("--distribution", reinstall)
        self.assertNotIn("repository", reinstall)


    def _digest_manifest(self, repository: str, branch: str) -> Path:
        import hashlib
        root = self.tmp / "digest-core"
        root.mkdir(exist_ok=True)
        source = {"commit": "0" * 40, "kind": "git-digest", "repositorySha256": hashlib.sha256(repository.casefold().encode()).hexdigest(), "branchSha256": hashlib.sha256(branch.encode()).hexdigest()}
        (root / "manifest.json").write_text(json.dumps({"source": source, "distribution": {"id": "portable"}}), encoding="utf-8")
        _git(self.work, "remote", "set-url", "origin", "https://github.com/Acme/Widget.git")
        return root

    def test_digest_install_recovers_repository_and_branch_6664(self):
        root = self._digest_manifest("Acme/Widget", "main")
        reinstall = self.tool.maintain_commands(root, self.work)[0]
        self.assertEqual(["--repository", "Acme/Widget"], reinstall[4:6])
        self.assertEqual("main", reinstall[reinstall.index("--branch") + 1])
        self.assertNotIn("", reinstall)

    def test_digest_install_unknown_branch_is_omitted_6664(self):
        root = self._digest_manifest("Acme/Widget", "release-x")
        reinstall = self.tool.maintain_commands(root, self.work)[0]
        self.assertNotIn("--branch", reinstall)
        self.assertIn("Acme/Widget", reinstall)

    def test_digest_install_in_consumer_repo_falls_back_to_harness_source(self):
        """A consumer repo's origin is not the harness source; the official one still matches."""
        root = self._digest_manifest("Harness/Source", "main")
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_REPOSITORY": ""}):
            with self.assertRaisesRegex(ValueError, "install one-liner"):
                self.tool.maintain_commands(root, self.work)
            record = self.work / self.tool.INSTALL_SOURCE_RECORD
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text('{"repository": "Harness/Source", "branch": "main"}', encoding="utf-8")
            reinstall = self.tool.maintain_commands(root, self.work)[0]
            self.assertEqual(["--repository", "Harness/Source"], reinstall[4:6])
            record.write_text('{"repository": "Other/Repo"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "install one-liner"):
                self.tool.maintain_commands(root, self.work)

    def _local_manifest(self) -> Path:
        root = self.tmp / "local-core"
        root.mkdir(exist_ok=True)
        (root / "manifest.json").write_text(json.dumps({"source": {"commit": "0" * 40, "kind": "local"}, "distribution": {"id": "portable"}}), encoding="utf-8")
        return root

    def test_local_install_reinstalls_from_source_snapshot_6757(self):
        source = self.work / "chaos-engine"
        source.mkdir()
        (source / "install.py").write_text("# stub\n", encoding="utf-8")
        pack = self.work / "demo-pack" / "ce-pack"
        pack.mkdir(parents=True)
        (pack / "profile.json").write_text("{}\n", encoding="utf-8")
        reinstall = self.tool.maintain_commands(self._local_manifest(), self.work)[0]
        snapshot = Path(reinstall[reinstall.index("--source") + 1])
        self.assertEqual("install", reinstall[2])
        self.assertTrue((snapshot / "install.py").is_file())
        self.assertNotEqual(source.resolve(), snapshot.resolve())
        self.assertFalse(snapshot.resolve().is_relative_to(self.work.resolve()))
        self.assertEqual(_git(self.work, "rev-parse", "HEAD"), reinstall[reinstall.index("--commit") + 1])
        # A recorded id must not be pinned. The sibling pack is staged so the
        # rerun can reidentify the same way the one-liner does.
        self.assertNotIn("--distribution", reinstall)
        self.assertTrue((snapshot.parent / "demo-pack" / "ce-pack" / "profile.json").is_file())
        self.assertNotIn("--repository", reinstall)

    def test_local_install_without_source_fails_before_running_6757(self):
        with self.assertRaisesRegex(ValueError, "local source"):
            self.tool.maintain_commands(self._local_manifest(), self.work)

    def test_digest_install_unknown_repository_fails_before_bootstrap_6664(self):
        root = self._digest_manifest("Other/Repo", "main")
        with self.assertRaisesRegex(ValueError, "install one-liner"):
            self.tool.maintain_commands(root, self.work)
        (root / "bootstrap.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
        calls = []
        with unittest.mock.patch.object(self.tool, "shared_project_root", return_value=self.work), \
                unittest.mock.patch.object(self.tool, "maintain_sync", return_value=(True, "sync: current")):
            code = self.tool.maintain(root, runner=lambda *a, **k: calls.append(a))
        self.assertEqual(1, code)
        self.assertEqual([], calls)

    def test_maintain_restarts_refresh_running_superseded_code(self):
        root = self.tmp / "core-superseded"
        root.mkdir()
        (root / "manifest.json").write_text('{"source": {"repository": "o/r", "branch": "main"}}', encoding="utf-8")
        (root / "stores.py").write_text("# reinstalled\n", encoding="utf-8")
        lease = self.work / ".chaos-engine-state/jobs/stores-refresh/lease.json"
        lease.parent.mkdir(parents=True)
        lease.write_text('{"state": "running", "started_at": 1}', encoding="utf-8")
        self.assertTrue(self.tool.refresh_runs_superseded_code(root, self.work))
        calls = []

        def runner(command, **_):
            calls.append(command)
            return unittest.mock.Mock(returncode=0)

        with unittest.mock.patch.object(self.tool, "shared_project_root", return_value=self.work), \
                unittest.mock.patch.object(self.tool, "maintain_sync", return_value=(True, "sync: current")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, self.tool.maintain(root, runner=runner))
        stops = [index for index, command in enumerate(calls) if command[-2:] == ["stop", "stores-refresh"]]
        starts = [index for index, command in enumerate(calls) if "start" in command and "stores-refresh" in command]
        self.assertEqual(1, len(stops))
        self.assertLess(stops[0], starts[0])
        lease.write_text('{"state": "done", "started_at": 1}', encoding="utf-8")
        self.assertFalse(self.tool.refresh_runs_superseded_code(root, self.work))

    def test_background_refresh_failure_only_warns_6849(self):
        root = self.tmp / "core-6849"
        root.mkdir()
        (root / "manifest.json").write_text('{"source": {"repository": "o/r", "branch": "main"}}', encoding="utf-8")

        def runner(command, **_):
            failed = "stores-refresh" in command
            return unittest.mock.Mock(returncode=7 if failed else 0)

        with unittest.mock.patch.object(self.tool, "shared_project_root", return_value=self.work), \
                unittest.mock.patch.object(self.tool, "maintain_sync", return_value=(True, "sync: current")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            code = self.tool.maintain(root, runner=runner)
        self.assertEqual(0, code)
        self.assertIn("job status stores-refresh", err.getvalue())

    def test_kanban_dod_runs_maintain(self):
        kanban = (skills_root(SOURCE) / "kanban/SKILL.md").read_text(encoding="utf-8")
        self.assertTrue("tool.py maintain" in kanban or "tool maintain" in kanban, kanban)

    def test_maintain_from_source_harness_root_uses_installed_overlay(self):
        repo = self.tmp / "dual-repo"
        source_harness = repo / "harness"
        source_harness.mkdir(parents=True)
        overlay = repo / ".chaos-engine"
        overlay.mkdir()
        (overlay / "manifest.json").write_text(json.dumps({"source": {"repository": "o/r", "branch": "main"}}), encoding="utf-8")
        (overlay / "stores.py").write_text("# reinstalled\n", encoding="utf-8")
        lease = repo / ".chaos-engine-state/jobs/stores-refresh/lease.json"
        lease.parent.mkdir(parents=True)
        lease.write_text('{"state": "running", "started_at": 1}', encoding="utf-8")
        calls = []

        def runner(command, **_):
            calls.append(command)
            return unittest.mock.Mock(returncode=0)

        with unittest.mock.patch.object(self.tool, "shared_project_root", return_value=repo), \
                unittest.mock.patch.object(self.tool, "maintain_sync", return_value=(True, "sync: current")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = self.tool.maintain(source_harness, runner=runner)
        self.assertEqual(0, code)
        self.assertEqual(4, len(calls))
        self.assertEqual(str(overlay / "bootstrap.py"), calls[0][1])
        self.assertEqual(str(overlay / "install.py"), calls[1][1])
        self.assertEqual(str(overlay / "tool.py"), calls[2][1])
        self.assertEqual(["stop", "stores-refresh"], calls[2][-2:])
        self.assertEqual(str(overlay / "tool.py"), calls[3][1])
        self.assertIn("stores-refresh", calls[3])
        with self.assertRaises(FileNotFoundError):
            self.tool.maintain_commands(source_harness, repo)

    def test_upgrade_from_source_harness_root_reads_overlay_manifest(self):
        repo = self.tmp / "dual-upgrade-repo"
        source_harness = repo / "harness"
        source_harness.mkdir(parents=True)
        overlay = repo / ".chaos-engine"
        overlay.mkdir()
        (overlay / "bootstrap.py").write_text("# boot\n", encoding="utf-8")
        (overlay / "manifest.json").write_text(json.dumps({"source": {"repository": "custom/org", "branch": "release"}}), encoding="utf-8")
        seen = []

        def runner(command, **_):
            seen.append(command)
            return unittest.mock.Mock(returncode=0)

        with unittest.mock.patch.object(self.tool, "shared_project_root", return_value=repo):
            code = self.tool.upgrade(source_harness, [], runner=runner)
        self.assertEqual(0, code)
        self.assertEqual(1, len(seen))
        self.assertEqual("custom/org", seen[0][seen[0].index("--repository") + 1])
        self.assertEqual("release", seen[0][seen[0].index("--branch") + 1])

    def test_local_reinstall_snapshots_dual_layout_source_excluding_git(self):
        import shutil

        repo = self.tmp / "dual-local"
        repo.mkdir(parents=True)
        _git(repo, "init", "-q")
        (repo / "harness" / "runtime").mkdir(parents=True)
        (repo / "harness" / "identity.md").write_text("# id\n", encoding="utf-8")
        (repo / "installer").mkdir()
        (repo / "installer" / "install.py").write_text("# installer\n", encoding="utf-8")
        (repo / "install.py").write_text("# entry\n", encoding="utf-8")
        (repo / "VERSION").write_text("1.20261211.1\n", encoding="utf-8")
        (repo / "tests").mkdir()
        (repo / "tests" / "secret.py").write_text("# ignored\n", encoding="utf-8")
        _git(repo, "add", "install.py", "VERSION", "harness/identity.md", "installer/install.py")
        _git(repo, "-c", "user.email=test@example.com", "-c", "user.name=Test", "commit", "-q", "-m", "init")
        overlay = repo / ".chaos-engine"
        overlay.mkdir()
        (overlay / "manifest.json").write_text(json.dumps({"source": {"commit": "0" * 40, "kind": "local"}}), encoding="utf-8")
        reinstall = self.tool.maintain_commands(overlay, repo)[0]
        snapshot = Path(reinstall[reinstall.index("--source") + 1])
        try:
            self.assertTrue((snapshot / "install.py").is_file())
            self.assertTrue((snapshot / "VERSION").is_file())
            self.assertTrue((snapshot / "harness" / "identity.md").is_file())
            self.assertTrue((snapshot / "installer" / "install.py").is_file())
            self.assertFalse((snapshot / ".git").exists())
            self.assertFalse((snapshot / "tests").exists())
            self.assertFalse((snapshot / ".chaos-engine").exists())
        finally:
            shutil.rmtree(snapshot.parent, ignore_errors=True)

    def test_snapshot_skips_symlinks_and_noise_while_keeping_evals_tests_and_valid_install(self):
        import os
        import shutil
        from runtime.repo_layout import stage_local_reinstall_snapshot

        legacy_repo = self.tmp / "legacy-noise"
        legacy_src = legacy_repo / "chaos-engine"
        (legacy_src / ".git").mkdir(parents=True)
        (legacy_src / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (legacy_src / ".chaos-engine").mkdir()
        (legacy_src / ".chaos-engine" / "manifest.json").write_text("{}\n", encoding="utf-8")
        (legacy_src / ".chaos-engine-state").mkdir()
        (legacy_src / ".chaos-engine-state" / "tasks").mkdir()
        (legacy_src / "tests").mkdir()
        (legacy_src / "tests" / "test_x.py").write_text("# skip top-level tests\n", encoding="utf-8")
        (legacy_src / "evals" / "live-tasks" / "t1" / "tests").mkdir(parents=True)
        (legacy_src / "evals" / "live-tasks" / "t1" / "tests" / "check.py").write_text("# keep nested eval tests\n", encoding="utf-8")
        (legacy_src / "install.py").write_text("# legacy\n", encoding="utf-8")
        if hasattr(os, "symlink"):
            os.symlink("/nonexistent-ce-target", legacy_src / "dangling-link")
            os.symlink(str(legacy_src), legacy_src / "loop-link")
        snap = stage_local_reinstall_snapshot(legacy_repo)
        self.assertIsNotNone(snap)
        try:
            self.assertTrue((snap / "install.py").is_file())
            self.assertTrue((snap / "evals" / "live-tasks" / "t1" / "tests" / "check.py").is_file())
            for excluded in (".git", ".chaos-engine", ".chaos-engine-state", "tests", "dangling-link", "loop-link"):
                self.assertFalse((snap / excluded).exists(), msg=excluded)
        finally:
            shutil.rmtree(snap.parent, ignore_errors=True)

        dual_snap = stage_local_reinstall_snapshot(SOURCE)
        self.assertIsNotNone(dual_snap)
        try:
            self.assertFalse((dual_snap / "harness" / ".chaos-engine-state").exists())
            self.assertFalse((dual_snap / ".chaos-engine").exists())
            spec = importlib.util.spec_from_file_location("ce_snap_inst", dual_snap / "installer" / "install.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _distribution, _digest = mod.load_distribution(dual_snap, "portable")
            loaded = mod.source_files(dual_snap, "portable")
            self.assertTrue(any(p.name == "identity.md" for p in loaded))
        finally:
            shutil.rmtree(dual_snap.parent, ignore_errors=True)

    def test_maintain_without_any_manifest_raises_and_upgrade_uses_root_bootstrap(self):
        repo = self.tmp / "no-manifest-repo"
        source_harness = repo / "harness"
        source_harness.mkdir(parents=True)
        (repo / "bootstrap.py").write_text("# root bootstrap\n", encoding="utf-8")
        with unittest.mock.patch.object(self.tool, "shared_project_root", return_value=repo), \
                unittest.mock.patch.object(self.tool, "maintain_sync", return_value=(True, "sync: current")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(FileNotFoundError):
                self.tool.maintain(source_harness)
        seen = []
        with unittest.mock.patch.object(self.tool, "shared_project_root", return_value=repo):
            code = self.tool.upgrade(source_harness, [], runner=lambda cmd, **_: (seen.append(cmd) or unittest.mock.Mock(returncode=0)))
        self.assertEqual(0, code)
        self.assertEqual(str(repo / "bootstrap.py"), seen[0][1])
