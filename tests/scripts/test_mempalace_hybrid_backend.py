"""Hybrid MemPalace backend resolution and rank fusion."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from runtime.repo_layout import runtime_root

ROOT = Path(__file__).resolve().parents[2]

def _load(name: str, relative: str):
    import importlib.util
    import sys

    path = runtime_root(ROOT) / relative
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

class HybridBackendTest(unittest.TestCase):
    def setUp(self) -> None:
        self.stores = _load("ce_hybrid_stores", "stores.py")
        self.retrieve = _load("ce_hybrid_retrieve", "retrieve.py")
        self.project = Path(self.id().replace(".", "_"))
        self.palace = self.project / "palace"
        self.palace.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        import shutil

        shutil.rmtree(self.project, ignore_errors=True)

    def _backend(self, **env: str) -> str:
        with mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop("CHAOS_ENGINE_MEMPALACE_BACKEND", None)
            os.environ.update(env)
            with mock.patch.object(self.stores, "resolve_palace", return_value=self.palace):
                return self.stores.resolve_palace_backend(self.project)

    def test_env_pin_wins(self) -> None:
        self.assertEqual("chromadb", self._backend(CHAOS_ENGINE_MEMPALACE_BACKEND="chromadb"))
        self.assertEqual("sqlite_exact", self._backend(CHAOS_ENGINE_MEMPALACE_BACKEND="sqlite_exact"))

    def test_chroma_file_selects_hybrid_and_missing_store_falls_back(self) -> None:
        self.assertEqual("sqlite_exact", self._backend())
        (self.palace / "sqlite_exact.sqlite3").write_bytes(b"")
        self.assertEqual("sqlite_exact", self._backend())
        (self.palace / "chroma.sqlite3").write_bytes(b"")
        self.assertEqual("hybrid", self._backend())
        self.assertEqual("chromadb", self.stores.mempalace_backend_flag(self.palace))

    def test_fusion_and_lexical_fallback(self) -> None:
        semantic = [{"path": "a.py", "line": 1, "store": "mempalace"}, {"path": "b.py", "line": 2, "store": "mempalace"}]
        lexical = [{"path": "b.py", "line": 2, "store": "mempalace"}, {"path": "c.py", "line": 3, "store": "mempalace"}]

        def search(_project, _query, backend, *_rest):
            return semantic if backend == "chromadb" else lexical

        import runtime.stores as live_stores

        with mock.patch.object(self.retrieve, "_mempalace_search", side_effect=search):
            with mock.patch.object(live_stores, "resolve_palace_backend", return_value="hybrid"):
                with mock.patch.object(live_stores, "resolve_palace", return_value=self.palace):
                    (self.palace / "sqlite_exact.sqlite3").write_bytes(b"")
                    fused = self.retrieve._run_mempalace_hybrid(self.project, "why the palace")
        self.assertEqual("hybrid", fused[0]["retrieval_mode"])
        self.assertEqual("b.py", fused[0]["path"])

        def semantic_miss(_project, _query, backend, *_rest):
            if backend == "chromadb":
                raise RuntimeError("degraded")
            return lexical

        with mock.patch.object(self.retrieve, "_mempalace_search", side_effect=semantic_miss):
            with mock.patch.object(live_stores, "resolve_palace_backend", return_value="hybrid"):
                with mock.patch.object(live_stores, "resolve_palace", return_value=self.palace):
                    lexical_only = self.retrieve._run_mempalace_hybrid(self.project, "why the palace")
        self.assertTrue(lexical_only)
        self.assertTrue(all(hit["retrieval_mode"] == "lexical" for hit in lexical_only))

if __name__ == "__main__":
    unittest.main()
