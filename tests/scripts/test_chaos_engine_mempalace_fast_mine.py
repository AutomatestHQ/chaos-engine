"""Tests for chaos-engine/mempalace_fast_mine.py and its stores wiring."""
from __future__ import annotations
import importlib.util
import sqlite3
import stat
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import manifest_path, runtime_root  # noqa: E402
def _load(name: str):
    path = ROOT / f"{name}.py"
    if not path.is_file():
        nested = runtime_root(ROOT) / f"{name}.py"
        if nested.is_file():
            path = nested
    spec = importlib.util.spec_from_file_location(f"ce_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
class _Collection:
    def _fts_available(self, cur):
        return True
class FastMineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.shim = _load("mempalace_fast_mine")
        self.db = sqlite3.connect(":memory:")
        cur = self.db.cursor()
        cur.execute("CREATE TABLE documents(collection_id INTEGER, id TEXT, metadata_json TEXT)")
        cur.execute("CREATE VIRTUAL TABLE docs_fts USING fts5(collection_id UNINDEXED, doc_id UNINDEXED, document)")
        for doc in ("a", "b"):
            cur.execute("INSERT INTO docs_fts(collection_id, doc_id, document) VALUES (1, ?, ?)", (doc, f"old {doc}"))
        self.replace = self.shim.replace_fts(None)
    def rows(self):
        return sorted(self.db.execute("SELECT doc_id, document FROM docs_fts").fetchall())
    def test_replace_keeps_exactly_one_row_per_drawer(self) -> None:
        collection = _Collection()
        self.replace(collection, self.db.cursor(), 1, "a", "new a")
        self.replace(collection, self.db.cursor(), 1, "a", "newer a")
        self.replace(collection, self.db.cursor(), 1, "c", "new c")
        self.assertEqual([("a", "newer a"), ("b", "old b"), ("c", "new c")], self.rows())
        self.assertEqual(1, self.db.execute("SELECT count(*) FROM sqlite_master WHERE name = 'chaos_engine_idx_source_file'").fetchone()[0])
    def test_stale_map_falls_back_to_the_full_delete(self) -> None:
        collection = _Collection()
        self.replace(collection, self.db.cursor(), 1, "a", "new a")
        self.db.execute("UPDATE fts_rowid_map SET fts_rowid = 999 WHERE doc_id = 'a'")
        self.replace(collection, self.db.cursor(), 1, "a", "fixed a")
        self.assertEqual([("a", "fixed a"), ("b", "old b")], self.rows())
    def test_shim_retires_when_upstream_deletes_by_rowid(self) -> None:
        """#6912: an upstream _replace_fts with the rowid delete is never wrapped."""
        def upstream(self, cur, collection_id, doc_id, document):
            cur.execute("DELETE FROM docs_fts WHERE rowid = ?", (1,))
        def legacy(self, cur, collection_id, doc_id, document):
            cur.execute("DELETE FROM docs_fts WHERE collection_id = ? AND doc_id = ?", (collection_id, doc_id))
        self.assertTrue(self.shim.upstream_deletes_by_rowid(upstream))
        self.assertFalse(self.shim.upstream_deletes_by_rowid(legacy))
        self.assertFalse(self.shim.upstream_deletes_by_rowid(len))
    def test_unsupported_mempalace_is_left_unpatched(self) -> None:
        self.assertNotIn("9.9.9", self.shim.SUPPORTED_VERSIONS)
        self.assertIn(self.shim.install(), {True, False})
    def test_source_index_does_not_require_a_supported_version(self) -> None:
        self.shim.ensure_source_file_index(self.db.cursor())
        self.assertEqual(1, self.db.execute("SELECT count(*) FROM sqlite_master WHERE name = 'chaos_engine_idx_source_file'").fetchone()[0])
    def test_retired_shim_still_creates_the_source_index_on_connect(self) -> None:
        """3.12 deletes by rowid, so install must arm the index on _connect."""
        import os, types
        db = self.db
        class Collection:
            def _connect(self, palace_path, create=False, *, read_only=False):
                return db
            def _replace_fts(self, cur, collection_id, doc_id, document):
                cur.execute("DELETE FROM docs_fts WHERE rowid = ?", (1,))
        self.assertTrue(self.shim.upstream_deletes_by_rowid(Collection._replace_fts))
        backend = types.SimpleNamespace(sqlite_exact=types.SimpleNamespace(SQLiteExactCollection=Collection))
        package = types.SimpleNamespace(__version__="3.12.0")
        with unittest.mock.patch.dict(sys.modules, {"mempalace": package, "mempalace.backends": backend, "mempalace.backends.sqlite_exact": backend.sqlite_exact, }, ):
            self.shim.install()
        Collection()._connect("palace")
        self.assertEqual(1, db.execute("SELECT count(*) FROM sqlite_master WHERE name = 'chaos_engine_idx_source_file'").fetchone()[0])
    def test_stores_and_roots_are_cached_per_process(self) -> None:
        first = self.shim._stores()
        second = self.shim._stores()
        self.assertIs(first, second)
        calls = {"n": 0}
        real = first.registered_roots
        def counting(start):
            calls["n"] += 1
            return real(start)
        first.registered_roots = counting
        self.shim.cached_registered_roots(first, Path("."))
        self.shim.cached_registered_roots(first, Path("."))
        self.assertEqual(1, calls["n"])
    def test_alias_lookup_survives_a_missing_runtime_import(self) -> None:
        wrapped = self.shim.wrap_file_already_mined(lambda *_args, **_kwargs: False)
        with unittest.mock.patch.object(self.shim, "_stores", side_effect=ModuleNotFoundError("runtime")):
            self.assertFalse(wrapped(None, "/tmp/no-such-source.py"))
    def test_script_launch_can_open_the_store_registry(self) -> None:
        """MemPalace's interpreter runs the shim with runtime/ on sys.path, not the install root."""
        import os
        import subprocess
        script = runtime_root(ROOT) / "mempalace_fast_mine.py"
        probe = """
import importlib.util, os, sys
from pathlib import Path
script = Path(os.environ["SHIM"])
install_root = script.parent.parent.resolve()
sys.path = [str(script.parent)] + [
    item for item in sys.path
    if item and Path(item).resolve() != install_root
]
os.environ.pop("CHAOS_ENGINE_STORE_REGISTRY", None)
spec = importlib.util.spec_from_file_location("mempalace_fast_mine_probe", script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module._STORES = None
registry = module._stores()._registry_dir()
if not Path(registry).is_absolute():
    raise SystemExit("registry path is not absolute")
print(registry)
"""
        env = os.environ.copy()
        env["SHIM"] = str(script)
        env.pop("PYTHONPATH", None)
        env.pop("CHAOS_ENGINE_STORE_REGISTRY", None)
        with tempfile.TemporaryDirectory() as temporary:
            completed = subprocess.run([sys.executable, "-c", probe], cwd=temporary, env=env, capture_output=True, text=True, check=False, )
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertTrue(Path(completed.stdout.strip()).is_absolute())
class FastMinePinTest(unittest.TestCase):
    def test_pinned_mempalace_is_a_supported_shim_version(self) -> None:
        """A MemPalace pin bump silently disables the 4.8x shim; re-measure and extend SUPPORTED_VERSIONS."""
        import json
        shim = _load("mempalace_fast_mine")
        pin = json.loads((manifest_path(ROOT, "dependencies.json")).read_text(encoding="utf-8"))
        package = json.dumps(pin)
        version = package.split("mempalace==", 1)[1].split('"', 1)[0]
        self.assertIn(version, shim.SUPPORTED_VERSIONS)
class FastMinePrefixTest(unittest.TestCase):
    def test_launcher_shebang_selects_the_shim(self) -> None:
        stores = _load("stores")
        with tempfile.TemporaryDirectory() as temporary:
            launcher = Path(temporary) / "mempalace"
            launcher.write_text(f"#!{sys.executable}\nprint()\n", encoding="utf-8")
            launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC)
            prefix = stores.fast_mine_prefix(str(launcher))
            self.assertEqual(sys.executable, prefix[0])
            self.assertTrue(prefix[1].endswith("mempalace_fast_mine.py"))
            self.assertEqual(["/missing/mempalace"], stores.fast_mine_prefix("/missing/mempalace"))
class ShimRetirementTripwire6912Test(unittest.TestCase):
    """#6912: a MemPalace pin bump must re-decide the shim, never silently orphan it."""
    def test_pinned_mempalace_is_a_version_the_shim_knows(self):
        import json
        import re
        deps = json.loads((manifest_path(ROOT, "dependencies.json")).read_text(encoding="utf-8"))
        pins = set(re.findall(r"mempalace==([0-9][0-9.]*)", json.dumps(deps)))
        self.assertTrue(pins, "mempalace pin not found")
        shim = _load("mempalace_fast_mine")
        self.assertLessEqual(
            pins, set(shim.SUPPORTED_VERSIONS),
            "MemPalace pin bumped: if the release deletes FTS rows by rowid (upstream #2727, f0a23f0), "
            "delete mempalace_fast_mine.py and its wiring; otherwise add the version to SUPPORTED_VERSIONS",
        )
class ThermalAndConcurrencyGuard801Test(unittest.TestCase):
    def test_worker_cap_nice_and_thermal_backoff(self) -> None:
        shim = _load("mempalace_fast_mine")
        self.assertEqual(4, shim.default_mine_workers(16))
        self.assertEqual(1, shim.default_mine_workers(2))
        workers, rest = shim.parse_shim_args(["--backend", "sqlite_exact", "--workers", "3", "mine"])
        self.assertEqual(3, workers)
        self.assertEqual(["--backend", "sqlite_exact", "mine"], rest)
        env: dict[str, str] = {}
        with unittest.mock.patch("os.nice", side_effect=[0, 10]) as nice_mock:
            info = shim.apply_low_priority_and_worker_caps(2, nice_target=10, environ=env)
        self.assertEqual(2, info["workers"])
        self.assertEqual("2", env["OMP_NUM_THREADS"])
        self.assertEqual("false", env["TOKENIZERS_PARALLELISM"])
        self.assertEqual(2, nice_mock.call_count)
        with tempfile.TemporaryDirectory() as td:
            hw = Path(td) / "hwmon0"
            hw.mkdir()
            (hw / "name").write_text("k10temp\n", encoding="utf-8")
            (hw / "temp1_label").write_text("Tctl\n", encoding="utf-8")
            (hw / "temp1_input").write_text("91400\n", encoding="utf-8")
            self.assertAlmostEqual(91.4, shim.read_cpu_temp_c(Path(td)) or 0.0, places=1)
        temps = iter([91.2, 84.0, 77.5])
        slept: list[float] = []
        polls = shim.thermal_guard_wait(pause_c=88.0, resume_c=78.0, sleep_fn=slept.append, temp_fn=lambda: next(temps))
        self.assertEqual(2, polls)
        self.assertEqual([2.0, 2.0], slept)
    def test_scan_filters_skip_minified_oversized_and_binary(self) -> None:
        import os, types
        shim = _load("mempalace_fast_mine")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            good = root / "app.py"
            good.write_text("print(1)\n", encoding="utf-8")
            minified = root / "bundle.min.js"
            minified.write_text("var a=1;", encoding="utf-8")
            smap = root / "app.js.map"
            smap.write_text("{}", encoding="utf-8")
            big = root / "dump.json"
            big.write_bytes(b"a" * 2048)
            nul = root / "fake.txt"
            nul.write_bytes(b"hi\x00bin")
            self.assertFalse(shim.should_skip_mine_file(good, max_bytes=1024))
            for bad in (minified, smap, big, nul):
                self.assertTrue(shim.should_skip_mine_file(bad, max_bytes=1024), bad.name)
            fake_miner = types.SimpleNamespace(
                MAX_FILE_SIZE=500 * 1024 * 1024,
                scan_project=lambda *_a, **_k: [good, minified, smap, big, nul],
            )
            with unittest.mock.patch.dict(sys.modules, {"mempalace.miner": fake_miner}):
                with unittest.mock.patch.dict("os.environ", {"CHAOS_ENGINE_MEMPALACE_MAX_FILE_BYTES": "1024"}):
                    self.assertTrue(shim.install_scan_filters())
                    self.assertEqual(1024, fake_miner.MAX_FILE_SIZE)
                    self.assertEqual([good], fake_miner.scan_project(str(root)))
                    self.assertFalse(shim.install_scan_filters())
            if hasattr(os, "symlink"):
                ln = root / "link.py"
                ln.symlink_to(good)
                self.assertTrue(shim.should_skip_mine_file(ln, max_bytes=1024))
if __name__ == "__main__":
    unittest.main()
