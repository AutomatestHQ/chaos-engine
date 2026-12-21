"""Lane A Memory Brain tests: Graphify explain, KG hardening, FTS5 BM25, RRF, and refresh."""
from __future__ import annotations
import importlib.util, json, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
from runtime.repo_layout import ensure_import_path, runtime_root

ROOT = Path(__file__).resolve().parents[2]
ensure_import_path(ROOT)

def _load(name: str, rel: str):
    path = (ROOT / "harness" / rel) if rel.startswith("hooks/") else (runtime_root(ROOT) / rel)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

class BrainLaneATest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bridge = _load("ce_la_bridge", "brain_bridge.py")
        cls.stores = _load("ce_la_stores", "stores.py")
        cls.corpus = _load("ce_la_corpus", "corpus_split.py")
        cls.retrieve = _load("ce_la_retrieve", "retrieve.py")

    def test_graphify_explain_and_compaction_packet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            gdir = project / "graphify-out"
            gdir.mkdir()
            for key in ("edges", "links"):
                (gdir / "graph.json").write_text(json.dumps({
                    "schema_version": 2,
                    "nodes": [
                        {"id": "n_in", "label": "cli_entry", "source_file": "src/cli.py", "line": 10, "community": "cli"},
                        {"id": "n_mid", "label": "resolve_palace", "source_file": "src/stores.py", "line": 42, "community": "stores"},
                        {"id": "n_out", "label": "read_cfg", "source_file": "src/cfg.py", "line": 7, "community": "cfg"},
                    ],
                    key: [{"source": "n_in", "target": "n_mid", "relation": "calls"}, {"source": "n_mid", "target": "n_out", "relation": "uses"}],
                }), encoding="utf-8")
                with mock.patch.object(self.bridge, "_resolve_graph_path", return_value=gdir / "graph.json"):
                    res = self.bridge._graphify_explain(project, "src/stores.py::resolve_palace")
                self.assertFalse(res["degraded"])
                self.assertEqual("src/stores.py:42", res["file:line"])
                self.assertEqual("stores", res["community"])
                self.assertEqual(["n_in"], [c["id"] for c in res["callers"]])
                self.assertEqual(["n_out"], [c["id"] for c in res["callees"]])
                self.assertIn("staleness", res)
            state = project / ".chaos-engine-state"
            state.mkdir()
            (state / "ce-brief.md").write_text("# Brief\nLane A memory brain.\n", encoding="utf-8")
            (state / "retrieve-citations.json").write_text(json.dumps({"paths": ["harness/runtime/brain_bridge.py"]}), encoding="utf-8")
            (state / "wake-pack.md").write_text("# Wake\n", encoding="utf-8")
            pkt = self.bridge.build_compaction_survival_packet(project)
            self.assertIn("Lane A memory brain", pkt["active_brief"])
            self.assertEqual(["harness/runtime/brain_bridge.py"], pkt["top_cited_paths"])
            self.assertEqual(".chaos-engine-state/wake-pack.md", pkt["wake_pack_pointer"])
            self.assertIn("wake_pack=", pkt["summary"])

    def test_kg_wal_indexes_limit_tunnels_and_envelope_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            db = self.stores.ensure_knowledge_graph(project / "palace")
            conn = sqlite3.connect(db)
            try:
                self.assertEqual("wal", str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower())
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertTrue({"nodes", "triples", "tunnels"}.issubset(tables))
                idxs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
                self.assertTrue({"idx_triples_subject_valid", "idx_triples_object_valid", "idx_tunnels_wing_rooms"}.issubset(idxs))
            finally:
                conn.close()
            with mock.patch.object(self.bridge, "_database", return_value=db):
                for i in range(4):
                    self.bridge.kg_record(project, subject=f"src/a.py::Fn{i}", predicate="chose", obj=f"v{i}", wing="wa", room="ra")
                self.assertEqual(2, len(self.bridge.kg_query(project, "src/a.py::Fn", limit=2)["triples"]))
                self.bridge.tunnel_link(project, source_room="ra", target_room="rb", label="feeds", wing="wa")
                self.bridge.tunnel_link(project, source_room="rx", target_room="ry", label="other", wing="wb")
                with mock.patch.object(self.bridge, "_graphify_explain", return_value={"symbol": "Fn0", "community": "ra", "degraded": False}):
                    scoped = self.bridge.explain_with_context(project, "src/a.py::Fn0", wing="wa", room="ra")
                self.assertEqual(["feeds"], [t["label"] for t in scoped["tunnels"]])
            gout = project / "graphify-out"
            gout.mkdir()
            init = {"schema_version": 3, "nodes": [{"id": "n1", "label": "a", "community": "core"}], "hyperedges": [{"id": "h1"}], "links": [{"source": "n1", "target": "n2"}]}
            (gout / "graph.json").write_text(json.dumps(init), encoding="utf-8")
            with mock.patch.object(self.stores, "resolve_graph_out", return_value=gout):
                self.stores.write_graph_edge(project, {"source": "n2", "target": "n3"})
                self.assertEqual(2, len(self.stores.graph_edges(project)))
            saved = json.loads((gout / "graph.json").read_text(encoding="utf-8"))
            self.assertEqual((3, init["nodes"], init["hyperedges"]), (saved["schema_version"], saved["nodes"], saved["hyperedges"]))
            bmap = self.stores._write_brain_map(project, gout, project / "palace").read_text(encoding="utf-8")
            self.assertIn("god: n2", bmap)
            self.assertIn("rooms: core", bmap)

    def test_fts_312_fallback_sanitized_bm25_and_backend_rrf_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            db = project / "sqlite_exact.sqlite3"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, collection_id INTEGER, document TEXT, metadata_json TEXT)")
            conn.execute("CREATE VIRTUAL TABLE docs_fts USING fts5(doc_id UNINDEXED, content)")
            for did, txt, meta in [
                ("d1", "foo-bar harness/runtime/stores.py::resolve_palace user@host", {"source_file": "harness/runtime/stores.py", "wing": "core", "room": "stores", "created_at": "2026-12-10"}),
                ("d2", "foo-bar foo-bar in harness/runtime/other.py", {"source_file": "harness/runtime/other.py", "wing": "other", "room": "misc", "created_at": "2025-01-01"}),
            ]:
                conn.execute("INSERT INTO documents VALUES (?, 1, ?, ?)", (did, txt, json.dumps(meta)))
                conn.execute("INSERT INTO docs_fts VALUES (?, ?)", (did, txt))
            conn.commit()
            self.assertEqual(["harness/runtime/stores.py"], [h["path"] for h in self.corpus._symbol_hits(conn, "resolve_palace")])
            conn.close()
            self.assertIn('"foo-bar"', self.retrieve._sanitize_fts5_query("foo-bar harness/runtime/stores.py::resolve_palace user@host"))
            ranked = self.retrieve.fts_ranked_hits(db, "foo-bar user@host", project, wing="core", room="stores", since="2026-01-01", limit=5)
            self.assertEqual(["harness/runtime/stores.py"], [h["path"] for h in ranked])
            self.assertTrue(ranked[0].get("section"))
            self.assertEqual(1, len(self.retrieve.fts_source_hits(db, "foo-bar", project, limit=1)))

            subprocess.run(["git", "init", "-q"], cwd=project, check=True)
            palace = project / ".git" / "chaos-engine" / "mempalace"
            palace.mkdir(parents=True)
            (palace / "chroma.sqlite3").write_bytes(b"")
            c2 = sqlite3.connect(palace / "sqlite_exact.sqlite3")
            c2.execute("CREATE TABLE meta (key TEXT, value TEXT)")
            c2.execute("INSERT INTO meta VALUES ('embedder_model:mempalace_drawers', 'minilm')")
            c2.commit()
            c2.close()
            self.stores.ensure_mempalace_project_config(project)
            self.assertEqual("hybrid", json.loads((self.stores.mempalace_project_config_dir(project) / "config.json").read_text())["backend"])
            self.assertIsNone(self.stores.mempalace_config_gap(project))

            (project / "src").mkdir()
            (project / "src" / "alpha.py").write_text("def alpha_fn():\n    return 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "src/alpha.py"], cwd=project, check=True)
            self.assertEqual(["src/alpha.py"], [h["path"] for h in self.retrieve._parse_mempalace_output(project, json.dumps({"results": [{"source_file": "src/alpha.py"}]}), "alpha")])
            self.assertEqual(["src/alpha.py"], [h["path"] for h in self.retrieve._parse_mempalace_output(project, "Source: src/alpha.py\nalpha_fn\n", "alpha")])
            route = self.retrieve.classify_scope("who calls alpha_fn and why did we decide it")
            self.assertEqual("dual", route["reason"])
            seen = []
            def fake_exec(_p, _q, step):
                seen.append(dict(step))
                return {"store": step["store"], "status": "used", "reason": "hits", "hits": [{"path": "src/alpha.py", "line": 1}], "excerpt": "ok"}
            with mock.patch.object(self.retrieve, "_execute_step", side_effect=fake_exec), mock.patch.object(self.retrieve, "_store_pointer_configured", return_value=True), mock.patch.object(self.retrieve, "_commit_retrieve_receipt"):
                rec = self.retrieve.retrieve("who calls alpha_fn and why did we decide it", project=project, wing="w1", room="r1", account=False)
            self.assertEqual(("used", ["graphify", "mempalace"], "w1", "r1"), (rec["status"], [s["store"] for s in seen], seen[1]["wing"], seen[1]["room"]))

            wdir = project / ".chaos-engine-user" / "wiki"
            wdir.mkdir(parents=True)
            (wdir / "alpha.md").write_text("# alpha_fn\nalpha_fn lexical fallback.\n", encoding="utf-8")
            with mock.patch.object(self.retrieve, "_run_store", return_value={"store": "mempalace", "status": "degraded", "reason": "timeout", "query": "alpha_fn"}), mock.patch.object(self.retrieve, "_commit_retrieve_receipt"):
                fb = self.retrieve.retrieve("alpha_fn", store="mempalace", project=project, account=False)
            self.assertEqual(("used", "local-index", True), (fb["status"], fb["store"], fb.get("degraded_external")))
            fs = mock.Mock()
            fs.graph_freshness.return_value = (True, "fresh")
            with mock.patch.object(self.retrieve, "_load_stores", return_value=fs), mock.patch.object(self.retrieve.runpy, "run_path", side_effect=AssertionError("no runpy")):
                self.assertEqual("fresh", self.retrieve.graph_freshness_field(project)["status"])

    def test_duplicate_basenames_refresh_log_and_worktree_delta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)
            for rel in ("docs/README.md", "pkg/README.md", "harness/runtime/stores_parts/00.py", "harness/runtime/retrieve_parts/00.py"):
                t = project / rel
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_text(f"# {rel}\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=project, check=True)
            body = "Source: harness/runtime/stores_parts/00.py\nstores\nSource: README.md\nSee docs/README.md overview\n"
            self.assertEqual(["harness/runtime/stores_parts/00.py", "docs/README.md"], [h["path"] for h in self.retrieve._source_name_hits(project, body)])
            log = project / ".chaos-engine-state" / "logs" / "stores-refresh.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_bytes(b"x" * 2048)
            fh = self.stores._open_refresh_log(project, max_bytes=1024)
            self.assertIsNotNone(fh)
            fh.close()
            self.assertLessEqual(log.stat().st_size, 1024)
            (project / "src").mkdir(exist_ok=True)
            (project / "src" / "mod.py").write_text("import json\ndef compute_delta():\n    return 42\n", encoding="utf-8")
            self.assertEqual("queued", self.stores.maybe_spawn_worktree_graph_delta(project, ["src/mod.py"]))
            delta = json.loads((project / ".chaos-engine-state" / "graph-delta.json").read_text(encoding="utf-8"))
            self.assertIn("src/mod.py::compute_delta", {n["id"] for n in delta["nodes"]})
            self.assertTrue(any(e["target"] == "json" and e["relation"] == "imports" for e in delta["edges"]))

if __name__ == "__main__":
    unittest.main()

class AdversarialBrainReviewTests(unittest.TestCase):
    def test_adv_graph_delta_and_tunnel_guard(self):
        import json, sqlite3, tempfile, time
        from pathlib import Path
        import importlib.util as _ilu
        def _load_mod(name, path):
            spec = _ilu.spec_from_file_location(name, str(Path(path).resolve()))
            mod = _ilu.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        bb = _load_mod("ce_adv_bb", Path("harness/runtime/brain_bridge.py"))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            gdir = root / "graphify-out"
            sdir = root / ".chaos-engine-state"
            gdir.mkdir(parents=True); sdir.mkdir(parents=True)
            (gdir / "graph.json").write_text(json.dumps({
                "nodes": [
                    {"id": "a.py::dup", "label": "dup", "source_file": "a.py"},
                    {"id": "b.py::dup", "label": "dup", "source_file": "b.py"},
                    {"id": "stale.py::old", "label": "old", "source_file": "stale.py"},
                ],
                "edges": [{"source": "a.py::dup", "target": "b.py::dup", "relation": "calls"}],
            }), encoding="utf-8")
            time.sleep(0.02)
            (sdir / "graph-delta.json").write_text(json.dumps({
                "files": ["stale.py"],
                "nodes": [{"id": "stale.py::fresh", "label": "fresh", "source_file": "stale.py"}],
                "edges": [],
            }), encoding="utf-8")
            g = bb.load_graph_json(root)
            ids = {n["id"] for n in g["nodes"]}
            self.assertIn("stale.py::fresh", ids)
            self.assertNotIn("stale.py::old", ids)
            # P2-1: duplicate-label inter-file edge preserved
            ex = bb._graphify_explain(root, "dup")
            self.assertTrue(any(c["id"] == "b.py::dup" for c in ex["callees"]))
            # P1-1: compaction packet reads retrieve-justification.json -> citations
            (sdir / "retrieve-justification.json").write_text(json.dumps({"citations": ["src/app.py"]}), encoding="utf-8")
            pkt = bb.build_compaction_survival_packet(root)
            self.assertIn("src/app.py", pkt["top_cited_paths"])
            # P1-3: unmatched symbol does not leak unrelated tunnels
            db = sdir / "knowledge-graph.sqlite3"
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE nodes (id TEXT PRIMARY KEY, label TEXT)")
            con.execute("CREATE TABLE triples (subject TEXT, predicate TEXT, object TEXT, valid_to TEXT, wing TEXT, room TEXT)")
            con.execute("CREATE TABLE tunnels (source_room TEXT, target_room TEXT, label TEXT, wing TEXT)")
            con.execute("INSERT INTO tunnels VALUES ('roomA', 'roomB', 'link', 'wing1')")
            con.commit(); con.close()
            ctx = bb.explain_with_context(root, "totally_nonexistent_symbol_xyz")
            self.assertEqual([], ctx["tunnels"])
