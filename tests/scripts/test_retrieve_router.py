"""Scope router: Graphify exit 3/4, miss fallback, cap, and reciprocal rank fusion."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path
from unittest import mock

from runtime.repo_layout import evals_experiments_root, harness_root, references_root, runtime_root  # noqa: E402


ROOT = Path(__file__).resolve().parents[2]
EXPERIMENTS_ROOT = evals_experiments_root(ROOT)
QUESTIONS = EXPERIMENTS_ROOT / "retrieve-router" / "questions.json"


def _load(name: str, relative: str):
    if relative.startswith("runtime/"):
        path = runtime_root(ROOT) / relative.split("/", 1)[1]
    else:
        path = ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _project() -> Path:
    root = Path(tempfile.mkdtemp())
    package = root / "chaos-engine"
    package.mkdir()
    (package / "tool.py").write_text("# tool\n", encoding="utf-8")
    runtime = root / "runtime"
    runtime.mkdir()
    (runtime / "keep.py").write_text("def keep():\n    return 1\n", encoding="utf-8")
    return root


class RetrieveRouterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retrieve = _load("ce_retrieve_router", "runtime/retrieve.py")
        cls.split = _load("ce_corpus_split_router", "runtime/corpus_split.py")

    def _run(self, project: Path, query: str, responder):
        with (
            mock.patch.object(self.retrieve.subprocess, "run", side_effect=responder),
            mock.patch.object(self.retrieve, "_tool_py", return_value=project / "chaos-engine" / "tool.py"),
            mock.patch.object(self.retrieve, "_record_store_outcome"),
        ):
            return self.retrieve.retrieve(query, project=project)

    def test_classifier_matches_the_frozen_routes(self):
        payload = json.loads(QUESTIONS.read_text(encoding="utf-8"))
        questions = payload["questions"]
        self.assertGreaterEqual(len(questions), 20)
        implicit = 0
        for item in questions:
            route = self.retrieve.classify_scope(item["question"])
            self.assertEqual(item["gold_route"], route["reason"], item["id"])
            gold = item["gold"][0]
            gold_path = gold["path"]
            if gold_path.startswith("runtime/"):
                file_path = runtime_root(ROOT) / gold_path.split("/", 1)[1]
            elif gold_path.startswith("references/"):
                file_path = references_root(ROOT) / gold_path.split("/", 1)[1]
            elif gold_path == "identity.md":
                file_path = harness_root(ROOT) / "identity.md"
            else:
                file_path = ROOT / gold_path
            lines = file_path.read_text(encoding="utf-8").splitlines()
            expect = gold.get("expect", item["expect"])
            occurrence = gold.get("occurrence", 1)
            hit = 0
            for line in lines:
                if expect in line:
                    hit += 1
                    if hit == occurrence:
                        break
            self.assertIn(expect, line)
            blob = f"{gold['path']} {line}"
            if self.retrieve.implicit_clue(item["question"], blob):
                implicit += 1
                self.assertTrue(item["implicit"], item["id"])
            else:
                self.assertFalse(item["implicit"], item["id"])
        self.assertGreaterEqual(implicit, 10)

    def test_graphify_exit_3_requeries_once_with_the_top_candidate(self):
        project = _project()
        calls: list[list[str]] = []

        def responder(args, **kwargs):
            calls.append(list(args))
            if len(calls) == 1:
                return mock.Mock(returncode=3, stdout="", stderr=("Ambiguous: 'pick_store' matches 2 nodes in different files.\n" "  runtime/keep.py\n" "    id: node-alpha\n" "  runtime/other.py\n" "    id: node-beta\n"))
            return mock.Mock(returncode=0, stdout="NODE pick_store [src=runtime/keep.py loc=L1\n", stderr="")

        receipt = self._run(project, "who calls pick_store", responder)
        store_calls = _store_calls(calls)
        self.assertEqual(2, len(store_calls))
        self.assertIn("node-alpha", store_calls[1])
        self.assertNotIn("node-beta", store_calls[1])
        self.assertEqual("used", receipt["status"])
        self.assertEqual("symbol-impact", receipt["route"]["reason"])
        self.assertLessEqual(len(receipt["hits"]), 8)

    def test_graphify_exit_4_is_a_miss_and_falls_back_once(self):
        project = _project()
        calls: list[list[str]] = []

        def responder(args, **kwargs):
            calls.append(list(args))
            return mock.Mock(returncode=4, stdout="", stderr="No unique node match for pick_store")

        receipt = self._run(project, "who calls pick_store", responder)
        self.assertEqual(2, len(_store_calls(calls)))
        self.assertNotEqual("degraded", receipt["status"])
        self.assertIn(receipt["reason"], {"no-node", "no-relevant-hits", "ambiguous", "ambiguous-unparsed"})

    def test_error_does_not_fall_back(self):
        project = _project()
        calls: list[list[str]] = []

        def responder(args, **kwargs):
            calls.append(list(args))
            return mock.Mock(returncode=2, stdout="", stderr="graphify exploded")

        receipt = self._run(project, "who calls pick_store", responder)
        self.assertEqual(1, len(_store_calls(calls)))
        self.assertEqual("degraded", receipt["status"])

    def test_backend_mismatch_does_not_fall_back(self):
        project = _project()
        calls: list[list[str]] = []

        def responder(args, **kwargs):
            calls.append(list(args))
            return mock.Mock(returncode=1, stdout="", stderr="backend mismatch")

        receipt = self._run(project, "why did we decide the palace layout", responder)
        self.assertEqual(1, len(_store_calls(calls)))
        self.assertEqual("degraded", receipt["status"])
        self.assertEqual("backend-mismatch", receipt["reason"])

    def test_empty_memory_falls_back_to_mempalace(self):
        project = _project()
        calls: list[list[str]] = []

        def responder(args, **kwargs):
            calls.append(list(args))
            if "memory" in args:
                return mock.Mock(returncode=0, stdout="No results found\n", stderr="")
            return mock.Mock(returncode=0, stdout="runtime/keep.py:1:def keep\n", stderr="")

        receipt = self._run(project, "has this constraint bitten us", responder)
        self.assertEqual(["memory", "mempalace"], [_store_name(call) for call in _store_calls(calls)])
        self.assertEqual("used", receipt["status"])
        self.assertEqual("mempalace", receipt["hits"][0]["store"])
        self.assertEqual("gotcha", receipt["hits"][0]["route"])
        self.assertEqual(1, receipt["hits"][0]["line"])
        self.assertIn("score", receipt["hits"][0])

    def test_absent_path_is_dropped(self):
        project = _project()

        def responder(args, **kwargs):
            return mock.Mock(returncode=0, stdout="missing/nope.py:3:x\nruntime/keep.py:1:def keep\n", stderr="")

        receipt = self._run(project, "has this constraint bitten us", responder)
        self.assertEqual(["runtime/keep.py"], [hit["path"] for hit in receipt["hits"]])

    def test_cap_is_eight_hits_and_800_bytes(self):
        project = _project()
        lines = []
        for index in range(20):
            relative = f"runtime/f{index}.py"
            (project / relative).write_text("def item():\n    return 1\n", encoding="utf-8")
            lines.append(f"{relative}:1:def item\n")
        body = "".join(lines) + ("x" * 5000)

        def responder(args, **kwargs):
            return mock.Mock(returncode=0, stdout=body, stderr="")

        groups = [[{"path": f"runtime/f{index}.py", "line": 1, "store": "memory", "route": "gotcha"} for index in range(20)]]
        fused = self.retrieve.reciprocal_rank_fusion(groups)
        self.assertEqual(8, len(fused))
        receipt = self._run(project, "has this constraint bitten us", responder)
        self.assertLessEqual(len(receipt["hits"]), 8)
        self.assertLessEqual(receipt["bytes"], 800)
        self.assertLessEqual(len(receipt["excerpt"].encode("utf-8")), 800)

    def test_rrf_ranks_the_shared_hit_first(self):
        fused = self.retrieve.reciprocal_rank_fusion(
            [
                [{"path": "a.py", "line": 1, "store": "memory", "route": "gotcha"}, {"path": "b.py", "line": 2, "store": "memory", "route": "gotcha"}, ],
                [{"path": "b.py", "line": 2, "store": "mempalace", "route": "gotcha"}, {"path": "c.py", "line": 3, "store": "mempalace", "route": "gotcha"}, ],
            ]
        )
        self.assertEqual("b.py", fused[0]["path"])
        self.assertGreater(fused[0]["score"], fused[1]["score"])
        self.assertEqual("mempalace", fused[0]["store"])

    def test_depth_budget_wing_and_results_are_passed(self):
        project = _project()
        (project / "mempalace.yaml").write_text("wing: harness\n", encoding="utf-8")
        calls: list[list[str]] = []

        def responder(args, **kwargs):
            calls.append(list(args))
            return mock.Mock(returncode=4, stdout="", stderr="No unique node match")

        self._run(project, "who calls pick_store", responder)
        affected = calls[0]
        self.assertIn("affected", affected)
        self.assertIn("--depth", affected)
        self.assertEqual("2", affected[affected.index("--depth") + 1])

        calls.clear()

        def history(args, **kwargs):
            calls.append(list(args))
            return mock.Mock(returncode=0, stdout="No results found\n", stderr="")

        self._run(project, "why did we decide the palace layout", history)
        search = calls[0]
        self.assertIn("mempalace", search)
        self.assertIn("--wing", search)
        self.assertEqual("harness", search[search.index("--wing") + 1])
        self.assertIn("--results", search)
        self.assertEqual("8", search[search.index("--results") + 1])

        calls.clear()

        def explain(args, **kwargs):
            calls.append(list(args))
            return mock.Mock(returncode=0, stdout="No results found\n", stderr="")

        self._run(project, "explain the module", explain)
        query = calls[0]
        self.assertIn("query", query)
        self.assertIn("--budget", query)
        self.assertEqual("1500", query[query.index("--budget") + 1])

    def test_budget_modes_scale_graphify_and_mempalace(self):
        cases = {"ultra-lean": (800, 4), "balanced": (1500, 8), "deep": (2500, 12), }
        for mode, (budget, results) in cases.items():
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TOKEN_BUDGET": mode}):
                explain = self.retrieve.classify_scope("explain the module")
                history = self.retrieve.classify_scope("why did we decide the palace layout")
            self.assertEqual(budget, explain.get("budget"), mode)
            self.assertEqual(results, history.get("results"), mode)

    def test_fts_returns_duplicate_basenames_without_the_cli(self):
        import sqlite3
        import tempfile

        with _TD() as temporary:
            root = Path(temporary)
            database = root / "sqlite_exact.sqlite3"
            connection = sqlite3.connect(database)
            connection.execute("create table documents (id integer primary key, collection_id integer, metadata_json text)")
            connection.execute("create virtual table docs_fts using fts5(doc_id, document)")
            for doc_id, source in ((1, str(root / "a" / "SKILL.md")), (2, str(root / "b" / "SKILL.md"))):
                connection.execute("insert into documents (id, collection_id, metadata_json) values (?, 1, ?)", (doc_id, json.dumps({"source_file": source})))
                connection.execute("insert into docs_fts (doc_id, document) values (?, ?)", (str(doc_id), "shared skill text"))
            connection.commit()
            connection.close()
            with mock.patch.object(self.retrieve.subprocess, "run", side_effect=AssertionError("cli")):
                hits = self.retrieve.fts_source_hits(database, "skill", root)
            self.assertEqual(["a/SKILL.md", "b/SKILL.md"], hits)

    def test_fts_drops_paths_outside_the_repository(self):
        import sqlite3
        import tempfile

        with _TD() as temporary:
            root = Path(temporary)
            database = root / "sqlite_exact.sqlite3"
            connection = sqlite3.connect(database)
            connection.execute("create table documents (id integer primary key, collection_id integer, metadata_json text)")
            connection.execute("create virtual table docs_fts using fts5(doc_id, document)")
            snapshot = root / ".git" / "chaos-engine" / "store-snapshot" / "runtime" / "stores.py"
            rows = ((1, str(snapshot)), (2, "/other/checkout/not-here.py"))
            for doc_id, source in rows:
                connection.execute("insert into documents (id, collection_id, metadata_json) values (?, 1, ?)", (doc_id, json.dumps({"source_file": source})))
                connection.execute("insert into docs_fts (doc_id, document) values (?, ?)", (str(doc_id), "stores refresh"))
            connection.commit()
            connection.close()
            hits = self.retrieve.fts_source_hits(database, "stores", root)
        self.assertEqual(["runtime/stores.py"], hits)

    def test_natural_language_uses_docs_instead_of_no_rare_token(self):
        import tempfile

        with _TD() as temporary:
            project = Path(temporary)
            (project / "chaos-engine").mkdir()
            (project / "chaos-engine" / "tool.py").write_text("# tool\n", encoding="utf-8")
            overview = project / "guides" / "overview.md"
            overview.parent.mkdir(parents=True)
            overview.write_text("the palace stores shared memory\n", encoding="utf-8")
            graph = project / "graphify-out"
            graph.mkdir()
            (graph / "documentation-pages.json").write_text(json.dumps({"pages": [{"path": "guides/overview.md", "text": "the palace stores shared memory", "headings": ["Palace"]}]}), encoding="utf-8")
            with mock.patch.object(self.retrieve.subprocess, "run", side_effect=AssertionError("cli")):
                receipt = self.retrieve.retrieve("how does the palace work", project=project, store="graphify")
        self.assertNotEqual("no-rare-token", receipt.get("reason"))
        self.assertEqual("used", receipt["status"])
        self.assertEqual("docs", receipt["reason"])
        self.assertTrue(receipt["hits"])

    def test_docs_hits_follow_the_token_budget_and_live_files(self):
        import tempfile

        with _TD() as temporary:
            project = Path(temporary)
            (project / "chaos-engine").mkdir()
            (project / "chaos-engine" / "tool.py").write_text("# tool\n", encoding="utf-8")
            pages = [{"path": "guides/missing.md", "text": "the palace stores shared memory", "headings": ["Gone"]}]
            for index in range(15):
                relative = f"guides/palace-{index}.md"
                path = project / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("the palace stores shared memory\n", encoding="utf-8")
                pages.append({"path": relative, "text": "the palace stores shared memory", "headings": ["Palace"]})
            graph = project / "graphify-out"
            graph.mkdir()
            (graph / "documentation-pages.json").write_text(json.dumps({"pages": pages}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TOKEN_BUDGET": "ultra-lean"}):
                with mock.patch.object(self.retrieve.subprocess, "run", side_effect=AssertionError("cli")):
                    lean = self.retrieve.retrieve("how does the palace work", project=project, store="graphify")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TOKEN_BUDGET": "deep"}):
                with mock.patch.object(self.retrieve.subprocess, "run", side_effect=AssertionError("cli")):
                    deep = self.retrieve.retrieve("how does the palace work", project=project, store="graphify")
            self.assertEqual("docs", lean["reason"])
            self.assertEqual(4, len(lean["hits"]))
            self.assertEqual("docs", deep["reason"])
            self.assertEqual(12, len(deep["hits"]))
            self.assertTrue(all((project / hit["path"]).is_file() for hit in deep["hits"]))
            self.assertNotIn("guides/missing.md", [hit["path"] for hit in deep["hits"]])

    def test_punctuated_symbol_is_not_answered_from_every_doc_page(self):
        import tempfile

        with _TD() as temporary:
            project = Path(temporary)
            (project / "chaos-engine").mkdir()
            (project / "chaos-engine" / "tool.py").write_text("# tool\n", encoding="utf-8")
            pages = []
            for index in range(6):
                relative = f"src/order-{index}.md"
                path = project / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("OrderService handles checkout\n", encoding="utf-8")
                pages.append({"path": relative, "text": "OrderService handles checkout", "headings": ["OrderService"]})
            graph = project / "graphify-out"
            graph.mkdir()
            (graph / "documentation-pages.json").write_text(json.dumps({"pages": pages}), encoding="utf-8")
            self.assertEqual(["OrderService"], self.retrieve.question_rare_tokens("OrderService?"))
            with mock.patch.object(self.retrieve.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="No results found\n", stderr="")):
                receipt = self.retrieve.retrieve("OrderService?", project=project, store="graphify", account=False)
        self.assertNotEqual("docs", receipt.get("reason"))
        self.assertLessEqual(len(receipt.get("hits") or []), self.retrieve._token_budget()[1])
        self.assertNotEqual(6, len(receipt.get("hits") or []))

    def test_hit_receipt_drops_duplicate_paths(self):
        import tempfile

        with _TD() as temporary:
            project = Path(temporary)
            (project / "runtime").mkdir()
            paths = [f"runtime/f{index}.py" for index in range(6)]
            for path in paths:
                (project / path).write_text("def item():\n    return 1\n", encoding="utf-8")
            body = "\n".join(f"{path}:1:def item" for path in paths)
            duplicate = body + "\n" + body
            completed = mock.Mock(returncode=0, stdout=duplicate, stderr="")
            receipt = self.retrieve._store_hit_receipt(project, "memory", "def item", completed, False)
        self.assertTrue(receipt["hits"])
        self.assertLessEqual(receipt["bytes"] * 2, len(duplicate.encode("utf-8")))

    def test_live_store_reports_freshness_and_delta(self):
        import subprocess
        import tempfile

        with _TD() as temporary:
            project = Path(temporary)
            (project / "chaos-engine").mkdir()
            (project / "chaos-engine" / "tool.py").write_text("# tool\n", encoding="utf-8")
            subprocess.run(["git", "init", "-b", "main"], cwd=project, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=project, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=project, check=True)
            (project / "base.py").write_text("base\n", encoding="utf-8")
            subprocess.run(["git", "add", "base.py"], cwd=project, check=True)
            subprocess.run(["git", "commit", "-m", "base"], cwd=project, check=True, capture_output=True)
            subprocess.run(["git", "checkout", "-b", "feature"], cwd=project, check=True, capture_output=True)
            (project / "café.py").write_text("token palace\n", encoding="utf-8")
            subprocess.run(["git", "add", "café.py"], cwd=project, check=True)
            subprocess.run(["git", "commit", "-m", "cafe"], cwd=project, check=True, capture_output=True)
            receipt = self.retrieve.retrieve("palace", project=project, store="live", account=False)
        self.assertEqual("used", receipt["status"])
        freshness = receipt["freshness"]
        self.assertEqual("main", freshness["base"])
        self.assertIn("mergeBase", freshness)
        self.assertIn("baseLag", freshness)
        self.assertIn("café.py", freshness["branchDelta"])
        self.assertTrue(any(hit.get("branchModified") for hit in receipt["hits"]))

    def test_retrieve_sets_mempalace_config_and_disables_graphify_log(self):
        project = _project()
        seen = {}

        def responder(args, **kwargs):
            seen.update(kwargs.get("env") or {})
            return mock.Mock(returncode=0, stdout="No results found\n", stderr="")

        with (
            mock.patch.object(self.retrieve.subprocess, "run", side_effect=responder),
            mock.patch.object(self.retrieve, "_tool_py", return_value=project / "chaos-engine" / "tool.py"),
            mock.patch.object(self.retrieve, "_record_store_outcome"),
        ):
            self.retrieve.retrieve("why did we decide the palace layout", project=project, store="mempalace")
        self.assertEqual("1", seen.get("GRAPHIFY_QUERY_LOG_DISABLE"))
        self.assertTrue(str(seen.get("MEMPALACE_CONFIG_DIR", "")).endswith("chaos-engine/mempalace-config"))

    def test_stores_module_is_cached(self):
        first = self.retrieve._load_stores()
        second = self.retrieve._load_stores()
        self.assertIs(first, second)

    def test_comment_shift_still_finds_occurrence(self):
        import shutil

        source = runtime_root(ROOT) / "stores_parts" / "00.py"
        expect_text = "def inject_graphify_arguments"

        with _TD() as temporary:
            tmp_path = Path(temporary) / "00.py"
            shutil.copy2(source, tmp_path)
            original = tmp_path.read_text(encoding="utf-8")
            lines = original.splitlines()
            shifted = []
            found = False
            for line in lines:
                if expect_text in line and not found:
                    shifted.append("# CHAOS-ENGINE: inserted comment shift")
                    shifted.append(line)
                    found = True
                else:
                    shifted.append(line)
            modified = "\n".join(shifted) + "\n"
            self.assertIn(expect_text, modified)
            occurrence = 1
            hit = 0
            resolved_line = None
            for line in modified.splitlines():
                if expect_text in line:
                    hit += 1
                    if hit == occurrence:
                        resolved_line = line
                        break
            self.assertIn(expect_text, resolved_line)
            self.assertNotEqual(original, modified)

    def test_dry_run_records_route_reason(self):
        receipt = self.retrieve.retrieve("has this constraint bitten us", dry_run=True)
        self.assertEqual("memory", receipt["store"])
        self.assertEqual("gotcha", receipt["route"]["reason"])
        self.assertEqual("two-store-on-miss", receipt["policy"])

    def test_offline_local_lexical_bm25_fallback_for_l2_and_wiki(self):
        import time

        with _TD() as td:
            project = Path(td)
            wiki_rule = project / ".chaos-engine-user" / "wiki" / "rules" / "pricing.md"
            wiki_rule.parent.mkdir(parents=True, exist_ok=True)
            wiki_rule.write_text("# Tiered Enterprise Pricing Rule\nDiscount caps at 25 percent.\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": "", "CHAOS_ENGINE_GRAPHIFY_OUT": "", "CHAOS_ENGINE_MEMORY": ""}):
                for query, expected_substr in (
                    ("selenium bidi", "selenium-bidi.md"),
                    ("testng parallel", "testng.md"),
                    ("tiered enterprise pricing", "pricing.md"),
                    ("wcag contrast axe", "accessibility-wcag.md"),
                    ("toxiproxy fault injection", "chaos-and-fault-injection.md"),
                    ("pact consumer async", "consumer-contracts-and-async.md"),
                ):
                    t0 = time.perf_counter()
                    receipt = self.retrieve.retrieve(query, project=project, account=False)
                    elapsed_ms = (time.perf_counter() - t0) * 1000
                    self.assertEqual("used", receipt["status"], query)
                    self.assertEqual("local-index", receipt["store"], query)
                    self.assertTrue(receipt.get("degraded_external"), query)
                    top3 = [str(h.get("path") or "") for h in (receipt.get("hits") or [])[:3]]
                    self.assertTrue(any(expected_substr in p for p in top3), (query, top3))
                    self.assertLess(elapsed_ms, 150.0, query)


def _store_calls(calls: list[list[str]]) -> list[list[str]]:
    return [call for call in calls if _store_name(call)]


def _store_name(argv: list[str]) -> str:
    for name in ("memory", "mempalace", "graphify"):
        if name in argv:
            return name
    return ""


class FrozenRetrieveP0Test(unittest.TestCase):
    """Consolidated P0 retrieve eval: 60 frozen path:line questions and K1/K2/K3 arms."""

    def test_sixty_real_questions_and_k_arms(self):
        import hashlib

        score = _load("ce_retrieve_router_p0_score", str((EXPERIMENTS_ROOT / "retrieve-router" / "score.py").relative_to(ROOT)))
        retrieve = score.RETRIEVE
        payload = json.loads(QUESTIONS.read_text(encoding="utf-8"))
        questions = payload["questions"]
        self.assertEqual(60, len(questions))
        counts: dict[str, int] = {}
        no_rare = 0
        seen: set[str] = set()
        for item in questions:
            golds = item.get("gold") if isinstance(item.get("gold"), list) else []
            self.assertTrue(golds and item.get("id") not in seen)
            seen.add(item["id"])
            gold = golds[0]
            rel = str(gold.get("path") or "")
            expect = str(gold.get("expect") or item.get("expect") or "")
            self.assertFalse(not rel or rel.startswith(("/", "../")) or ".." in Path(rel).parts or not expect)
            if rel.startswith("runtime/"):
                fp = runtime_root(ROOT) / rel.removeprefix("runtime/")
            elif rel.startswith("references/"):
                fp = references_root(ROOT) / rel.removeprefix("references/")
            elif rel == "identity.md":
                fp = harness_root(ROOT) / "identity.md"
            else:
                fp = ROOT / rel
            self.assertTrue(fp.is_file(), rel)
            occ, hit, resolved = gold.get("occurrence", 1), 0, None
            for line in fp.read_text(encoding="utf-8", errors="replace").splitlines():
                if expect in line:
                    hit += 1
                    if hit == occ:
                        resolved = line
                        break
            self.assertIsNotNone(resolved, (rel, expect))
            counts[item["kind"]] = counts.get(item["kind"], 0) + 1
            self.assertEqual(item["gold_route"], retrieve.classify_scope(item["question"])["reason"], item["id"])
            self.assertEqual(bool(item["implicit"]), retrieve.implicit_clue(item["question"], f"{rel} {resolved}"), item["id"])
            if not retrieve.question_rare_tokens(item["question"]):
                no_rare += 1
                self.assertTrue(item["implicit"], item["id"])
        self.assertEqual({"structural": 20, "history": 15, "gotcha": 10, "conceptual": 15}, counts)
        self.assertGreaterEqual(no_rare, 10)
        self.assertEqual(hashlib.sha256(json.dumps(questions, indent=2, sort_keys=True).encode("utf-8")).hexdigest(), payload["frozen_questions_sha256"])
        before = QUESTIONS.read_bytes()
        result = score.evaluate()
        self.assertEqual(before, QUESTIONS.read_bytes())
        self.assertEqual(60, result["questions"])
        self.assertGreaterEqual(result["implicit_questions"], 10)
        recall = result["recall_at_5"]
        self.assertEqual((0.0, 1.0), (recall["no_retrieve"], recall["oracle"]))
        for name in ("retrieve_py", "router_v2"):
            arm = result["arms"][name]
            self.assertAlmostEqual((arm["recall_at_5"] - recall["no_retrieve"]) / (recall["oracle"] - recall["no_retrieve"]), arm["gap_closed"])
            self.assertEqual(((arm["recall_at_5"] - arm["implicit_recall_at_5"]) * 100) >= 15, arm["k2_follow_up"])
            for store in ("memory", "mempalace"):
                scale = arm["scale"][store]
                sizes = [scale[f]["bytes"] for f in ("N", "4N", "16N")]
                self.assertGreaterEqual(sizes[0], sizes[1])
                self.assertGreaterEqual(sizes[1], sizes[2])
                self.assertTrue(all(scale[f]["within_budget"] for f in ("N", "4N", "16N")))


if __name__ == "__main__":
    unittest.main()
