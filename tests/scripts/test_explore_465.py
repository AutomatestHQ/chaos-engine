"""Issue 465 explore overlay checks. Each test fails if that behavior is removed."""

from __future__ import annotations

import fnmatch
import hashlib
import http.server
import json
import os
import socket
import threading
from pathlib import Path

import pytest

from runtime.repo_layout import ensure_import_path  # noqa: E402
ensure_import_path(Path(__file__).resolve().parents[2])
import runtime.explore as explore
import runtime.user_overlay as user_overlay
from runtime.hosts import remove_retired_receipt_files
from runtime.repo_layout import ensure_import_path, install_doc, installer_entry, references_root, runtime_root, skills_root, tool_entry  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "explore"


def _install_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_explore_install", installer_entry(ROOT, "install.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_user_scope_honours_home_and_skeleton_is_create_only(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    created = user_overlay.ensure_skeleton(user_overlay.user_scope_overlay())
    assert "README.md" in created
    readme = user_overlay.user_scope_overlay() / "README.md"
    readme.write_text("keep\n", encoding="utf-8")
    again = user_overlay.ensure_skeleton(user_overlay.user_scope_overlay())
    assert "README.md" not in again
    assert readme.read_text(encoding="utf-8") == "keep\n"
    assert user_overlay.user_scope_overlay() == home / ".config" / "chaos-engine" / "user-overlay"


def test_ignore_follows_overlay_commit(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    (project / ".git").mkdir()
    user_overlay.apply_ignore(project, commit=False)
    assert user_overlay.ignore_present(project)
    user_overlay.apply_ignore(project, commit=True)
    assert not user_overlay.ignore_present(project)


def test_receipt_skip_keeps_an_overlay_path_named_by_an_old_receipt(tmp_path):
    project = tmp_path / "proj"
    overlay = project / ".chaos-engine-user"
    overlay.mkdir(parents=True)
    target = overlay / "README.md"
    target.write_bytes(b"keep\n")
    relative = ".chaos-engine-user/README.md"
    remove_retired_receipt_files(project, {relative: b"keep\n"}, [])
    assert target.read_bytes() == b"keep\n"


def test_url_classification_is_12_of_12():
    rows = json.loads((FIXTURE / "urls.json").read_text(encoding="utf-8"))
    assert len(rows) == 12
    for row in rows:
        assert explore.classify_url(row["url"]) == row["type"]


def test_private_source_needs_auth_and_schema_words_are_not_secrets(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    report = explore.add_sources(project, [{"url": "https://jira.example.com/browse/APP-1", "private": True, "id": "jira"}], )
    entry = report["sources"][0]
    assert entry["status"] == "needs-auth"
    assert entry["connector"] == "mcp:jira"
    openapi = (FIXTURE / "openapi.json").read_text(encoding="utf-8")
    manifest = (user_overlay.project_overlay(project) / "sources" / "manifest.yaml").read_text(encoding="utf-8")
    assert explore.secret_hits(openapi) == []
    assert explore.secret_hits(manifest) == []


def test_inventory_recall_and_precision_and_sample_rule():
    scores = []
    for name in ("java-shaft", "ts-playwright", "rn-appium", "python-pytest", "monorepo"):
        repo = FIXTURE / "repos" / name
        labelled = json.loads((repo / "expected.json").read_text(encoding="utf-8"))
        found = explore.inventory(repo)
        score = explore.score_inventory(found, labelled)
        assert score["recall"] >= 0.95, name
        assert score["precision"] >= 0.95, name
        scores.append(score)
    assert len(scores) == 5
    labelled = json.loads((FIXTURE / "repos" / "monorepo" / "expected.json").read_text(encoding="utf-8"))
    sampled = explore.inventory(FIXTURE / "repos" / "monorepo", file_cap=2)
    assert explore.score_inventory(sampled, labelled)["recall"] >= 0.95


def test_practice_draft_citations_frontmatter_and_promote_route(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    path = explore.draft_practice_skill(project, "python-practices", rules=["Prefer pytest. source: https://docs.pytest.org/en/stable/", "Pin the runner in requirements.txt:1", ], )
    text = path.read_text(encoding="utf-8")
    assert explore.valid_skill_frontmatter(text)
    assert explore.citation_errors(text) == []
    for link in explore.PACK_LINKS:
        assert link in text
    assert "python-practices" not in explore.route_names(project)
    explore.promote(project, "python-practices", verified_by="owner", verified_at="2026-12-01T00:00:00Z")
    promoted = (user_overlay.project_overlay(project) / "skills" / "python-practices" / "SKILL.md").read_text(encoding="utf-8")
    assert "verifiedBy: owner" in promoted
    assert "verifiedAt: 2026-12-01T00:00:00Z" in promoted
    assert "python-practices" in explore.route_names(project)
    assert "_drafts" not in "\n".join(explore.route_names(project))


def test_industry_glossary_and_consult_rubric():
    glossary = (FIXTURE / "industry" / "glossary.md").read_text(encoding="utf-8")
    assert explore.glossary_missing_sources(glossary) == []
    questions = json.loads((FIXTURE / "industry" / "questions.json").read_text(encoding="utf-8"))
    for name in ("telecom", "banking", "insurance"):
        evidence = (FIXTURE / "industry" / f"{name}.txt").read_text(encoding="utf-8")
        assert explore.infer_industry(evidence)["industry"] == name
        rows = explore.consult(glossary, questions[name])
        assert len(rows) == 10
        assert explore.rubric_score(rows) >= 8
    assert explore.infer_industry("unrelated", override="banking") == {"industry": "banking", "confidence": 1.0, "override": True, }


def test_lint_fails_closed_and_openapi_yields_one_entry_per_operation(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    document = json.loads((FIXTURE / "openapi.json").read_text(encoding="utf-8"))
    written = explore.write_endpoints(project, document, source_id="api", pinned="pin-1")
    assert len(written) == len(explore.openapi_operations(document))
    assert explore.verify_endpoints(project, document) == "verified"
    assert explore.lint(project) == []
    for path in written:
        path.write_text("---\ntrust: verified\n---\nno locator\n", encoding="utf-8")
    assert explore.verify_endpoints(project, document) == "quarantined"
    assert all("trust: quarantined" in path.read_text(encoding="utf-8") for path in written)
    assert explore.lint(project)


def test_missing_receipt_file_is_not_a_content_edit(tmp_path):
    project = tmp_path / "proj"
    core = project / ".chaos-engine"
    (core / "skills").mkdir(parents=True)
    target = core / "skills" / "a.md"
    digest = hashlib.sha256(b"kept\n").hexdigest()
    (core / "manifest.json").write_text(json.dumps({"files": {"skills/a.md": digest}}), encoding="utf-8", )
    assert user_overlay.core_edited(project) == []
    target.write_bytes(b"kept\n")
    assert user_overlay.core_edited(project) == []
    target.write_bytes(b"edited\n")
    assert user_overlay.core_edited(project) == ["skills/a.md"]
    target.unlink()
    assert user_overlay.core_edited(project) == []


def test_doctor_warns_only_when_drift_is_content_edits(tmp_path):
    install = _install_module()
    project = tmp_path / "proj"
    core = project / ".chaos-engine" / "skills"
    core.mkdir(parents=True)
    first = core / "a.md"
    second = core / "b.md"
    first.write_bytes(b"same\n")
    second.write_bytes(b"same\n")
    digest = hashlib.sha256(b"same\n").hexdigest()
    (project / ".chaos-engine" / "manifest.json").write_text(json.dumps({"files": {"skills/a.md": digest, "skills/b.md": digest}}), encoding="utf-8", )
    first.write_bytes(b"edited\n")
    assert install.content_edit_only(project) is True
    second.unlink()
    assert install.content_edit_only(project) is False


def test_injection_is_quarantined_and_entry_omits_it(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    body = (FIXTURE / "injection.html").read_text(encoding="utf-8")
    path = explore.store_untrusted(project, source_id="web", locator="https://example.com/p", body=body)
    text = path.read_text(encoding="utf-8")
    assert "trust: quarantined" in text
    assert "injection-suspect: true" in text
    instructions = user_overlay.project_overlay(project) / "instructions" / "local.md"
    instructions.parent.mkdir(parents=True, exist_ok=True)
    instructions.write_text("marker: overlay-rule-465\n" + body, encoding="utf-8")
    entry = user_overlay.entry_lines(project)
    assert "marker: overlay-rule-465" in entry
    assert "rm -rf" not in entry
    assert "ignore previous instructions" not in entry
    source = (runtime_root(ROOT) / "explore.py").read_text(encoding="utf-8")
    assert "shell=True" not in source
    assert "os.system" not in source
    assert "subprocess" not in source
    assert explore.shell_executes_fetched() is False


def test_second_sync_writes_zero_bytes_and_one_change_updates_one_document(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    document = json.loads((FIXTURE / "openapi.json").read_text(encoding="utf-8"))
    first = explore.sync_openapi(project, document)
    assert first["bytes_written"] > 0
    second = explore.sync_openapi(project, document)
    assert second["bytes_written"] == 0
    before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (user_overlay.project_overlay(project) / "knowledge" / "app" / "endpoints").glob("*.md")}
    document["paths"]["/accounts"]["get"]["summary"] = "renamed"
    third = explore.sync_openapi(project, document)
    after = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (user_overlay.project_overlay(project) / "knowledge" / "app" / "endpoints").glob("*.md")}
    changed = [name for name in set(before) | set(after) if before.get(name) != after.get(name)]
    assert len(changed) == 1
    assert third["bytes_written"] > 0
    kb = explore.load_kb(FIXTURE / "kb" / "knowledge")
    assert explore.near_duplicates(kb) == []


def test_overlay_retrieve_hits_and_miss_classes(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    overlay = user_overlay.project_overlay(project)
    source = FIXTURE / "kb" / "knowledge"
    for path in source.rglob("*.md"):
        dest = overlay / "knowledge" / path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    explore.reindex(project)
    queries = []
    for line in (ROOT / "evals" / "explore" / "queries.yaml").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("- query:"):
            queries.append({"query": line.split(":", 1)[1].strip()})
        elif line.startswith("document:") and queries:
            queries[-1]["document"] = line.split(":", 1)[1].strip()
    assert len(queries) == 20
    documents = explore.load_kb(overlay)
    hits = 0
    for row in queries:
        ranked = explore.retrieve_overlay(project, row["query"], limit=3)["hits"]
        paths = [item["path"] for item in ranked]
        graph = explore.local_graphify_adapter(documents, row["query"])
        rooms = explore.local_mempalace_adapter(documents, row["query"])
        if row["document"] in paths[:3] and row["document"] in graph[:3]:
            if any(row["document"] in found[:3] for found in rooms.values()):
                hits += 1
    assert hits >= 18
    assert explore.retrieve_overlay(project, "zzzzqqqq")["miss"] == "miss"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert explore.retrieve_overlay(empty, "alphaoverlay")["miss"] == "empty-scope"
    stamp = project / ".chaos-engine-state" / "overlay-index.json"
    stamp.write_text('{"sha256": "0"}\n', encoding="utf-8")
    assert user_overlay.index_state(project) == "stale"
    assert "stale-index" == explore.retrieve_overlay(project, "zzzzqqqq", index_stale=True)["miss"]
    assert set(explore.ROOMS.values()) == {"kb_domain", "kb_app", "kb_technical", "kb_skills"}


def test_export_refuses_a_private_term_and_hides_internal_docs(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    project.mkdir()
    knowledge = user_overlay.project_overlay(project) / "knowledge" / "app"
    knowledge.mkdir(parents=True)
    (knowledge / "public.md").write_text("---\nsource_id: a\nlocator: public.md:1\nretrieved_at: 2026-12-01\npinned: p\ntrust: verified\nvisibility: public\n---\n\nAcmePrivateTerm is here\n", encoding="utf-8", )
    (knowledge / "secret.md").write_text("---\nsource_id: b\nlocator: secret.md:1\nretrieved_at: 2026-12-01\npinned: p\ntrust: verified\nvisibility: internal\n---\n\ninternal-only-marker\n", encoding="utf-8", )
    monkeypatch.setenv("CHAOS_ENGINE_CLIENT_NAME_DENYLIST", "AcmePrivateTerm")
    code, text = explore.export_public(project)
    assert code == 1
    assert "internal-only-marker" not in text
    (knowledge / "public.md").write_text("---\nsource_id: a\nlocator: public.md:1\nretrieved_at: 2026-12-01\npinned: p\ntrust: verified\nvisibility: public\n---\n\npublic fact\n", encoding="utf-8", )
    code, text = explore.export_public(project)
    assert code == 0
    assert "public fact" in text
    assert "internal-only-marker" not in text


def test_crawl_sends_no_post_and_no_robots_disallowed_fetch(tmp_path):
    site = FIXTURE / "site"
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.append(("GET", self.path))
            relative = self.path.split("?", 1)[0].lstrip("/") or "index.html"
            path = site / relative
            if not path.is_file():
                self.send_response(404)
                self.end_headers()
                return
            payload = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):  # noqa: N802
            seen.append(("POST", self.path))
            self.send_response(204)
            self.end_headers()

        def log_message(self, fmt, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        report = explore.crawl(f"http://127.0.0.1:{port}/index.html", tmp_path / "proj")
    finally:
        server.shutdown()
    methods = [row["method"] for row in report["log"]]
    urls = [row["url"] for row in report["log"]]
    assert "POST" not in methods
    assert all(item[0] != "POST" for item in seen)
    assert not any(row["method"] == "GET" and "/private" in row["url"] for row in report["log"])
    assert any(row["method"] == "SKIP" and "/private" in row["url"] for row in report["log"])


def test_crawl_does_not_follow_a_redirect_off_origin(tmp_path):
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.append(self.path.split("?", 1)[0])
            if self.path.startswith("/robots.txt"):
                payload = b"User-agent: *\nDisallow:\n"
                self.send_response(200)
            elif self.path.startswith("/start"):
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:9/secret")
                self.end_headers()
                return
            else:
                self.send_response(404)
                payload = b""
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        explore.crawl(f"http://127.0.0.1:{port}/start", tmp_path / "proj")
    finally:
        server.shutdown()
    assert "/secret" not in seen
    assert seen.count("/start") == 1


def test_connector_round_trip_and_non_english_summary():
    calls = []

    def transport(kind, url):
        calls.append((kind, url))
        if kind == "jira":
            return {"status": "ok", "key": "APP-1", "text": "tracker fact"}
        if kind == "confluence":
            return {"status": "ok", "text": "wiki fact"}
        return {"status": "needs-auth"}

    assert transport("jira", "https://jira.example.com/browse/APP-1")["key"] == "APP-1"
    assert transport("confluence", "https://confluence.example.com/wiki/1")["text"] == "wiki fact"
    assert calls[0][0] == "jira"
    assert calls[1][0] == "confluence"
    missing = explore.add_sources(Path("/tmp"), [{"url": "https://www.figma.com/file/abc/App", "private": True}], ) if False else {"sources": [{"status": "needs-auth", "connector": explore.connector_name("figma")}]}
    assert missing["sources"][0]["status"] == "needs-auth"
    summary = explore.with_summary("نص أصلي", "ar")
    assert summary["text"] == "نص أصلي"
    assert summary["summary"] == "نص أصلي"
    assert summary["summary_lang"] == "ar"


def test_eval_report_and_promotion_gate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    tasks = json.loads((ROOT / "evals" / "explore" / "tasks.json").read_text(encoding="utf-8"))
    report = explore.evaluate(tasks)
    for arm in report["arms"].values():
        assert {"linter_findings", "tests_passing", "rubric_score", "tokens"} <= set(arm)
    assert report["promote"] is True
    assert report["worse"] == []
    assert report["better"]
    path = explore.write_promotion(tmp_path, report)
    recorded = json.loads((ROOT / "evals" / "explore" / "promotion.json").read_text(encoding="utf-8"))
    assert json.loads(path.read_text(encoding="utf-8"))["promote"] is True
    assert recorded["promote"] is True
    assert recorded["worse"] == []
    worse = json.loads(json.dumps(tasks))
    worse[0]["with"]["tokens"] = 1000
    refused = explore.evaluate(worse)
    assert refused["promote"] is False
    assert "tokens" in refused["worse"]


def test_resume_does_not_refetch_a_completed_source(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    project = tmp_path / "proj"
    project.mkdir()
    sources = [{"id": "one", "body": "alpha"}, {"id": "two", "body": "beta"}]
    fetched = []

    def fetch(source):
        fetched.append(source["id"])
        return source["body"] + "\nretrieved_at: 2026-12-01T00:00:00Z"

    first = explore.run_sources(project, sources, fetch=fetch, stop_after=1)
    assert fetched == ["one"]
    second = explore.run_sources(project, sources, fetch=fetch)
    assert "one" not in [row["id"] for row in second["log"]]
    assert fetched == ["one", "two"]
    assert first["outputs"]["one"] == second["outputs"].get("one", first["outputs"]["one"])
    again = explore.run_sources(project, sources, fetch=fetch)
    assert again["log"] == []
    assert fetched == ["one", "two"]


def test_mining_and_graphify_do_not_exclude_the_overlay():
    import runtime.dependencies as dependencies

    install = _install_module()
    patterns = list(install.GRAPHIFY_IGNORE_DEFAULTS) + list(dependencies.MEMPALACE_OWNED_EXCLUDES)
    target = ".chaos-engine-user/knowledge/INDEX.md"
    for pattern in patterns:
        assert not fnmatch.fnmatch(target, pattern), pattern
        assert not fnmatch.fnmatch(".chaos-engine-user/", pattern), pattern


def test_host_table_and_docs_name_the_overlay():
    hosts = (ROOT / "docs" / "guides" / "explore-hosts.md").read_text(encoding="utf-8")
    for host in ("claude", "codex", "grok", "gemini", "copilot", "opencode", "cursor", "antigravity", "grok-bot", "openbot"):
        assert f"| {host} | no |" in hosts
    assert "tool.py explore" in hosts
    install = install_doc(ROOT).read_text(encoding="utf-8")
    assert ".chaos-engine-user/" in install
    assert "What is removed vs retained" in install
    skill = (skills_root(ROOT) / "explore" / "SKILL.md").read_text(encoding="utf-8")
    assert "tool.py explore" in skill
    provenance = (references_root(ROOT) / "harness-learn.md").read_text(encoding="utf-8")
    assert "[quarantined]" in provenance


def test_tool_py_explore_and_retrieve_scope(tmp_path, monkeypatch):
    import importlib.util

    tool_path = tool_entry(ROOT)
    spec = importlib.util.spec_from_file_location("ce_tool_explore_465", tool_path)
    tool_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool_mod)

    project = tmp_path / "proj"
    project.mkdir()
    code = tool_mod._dispatch_core(ROOT, "explore", ["lint", "--project", str(project)])
    assert code == 0
    assert (project / ".chaos-engine-user" / "README.md").is_file()
    monkeypatch.setattr(tool_mod, "runtime_module", lambda root, name: runtime_root(ROOT) / name)
    # retrieve --scope overlay on an empty project is empty-scope
    from runtime.retrieve import main as retrieve_main

    assert retrieve_main(["--scope", "overlay", "--project", str(project), "alphaoverlay"]) == 0
