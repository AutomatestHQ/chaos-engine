"""Verification suite for Wave 1C: #897 (3-Arm ChaosBrain Domain Wiki) & #892 Wave 3 (4-Pillar Self-Heal + Write-Back)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, hooks_root, tool_entry  # noqa: E402

ensure_import_path(ROOT)
import runtime.brain_bridge as brain_bridge  # noqa: E402
import runtime.chaosbrain_heal as chaosbrain_heal  # noqa: E402
import runtime.domain_dsl as domain_dsl  # noqa: E402
import runtime.domain_layers as domain_layers  # noqa: E402
import runtime.domain_technology as domain_technology  # noqa: E402
import runtime.domain_vault as domain_vault  # noqa: E402
import runtime.explore as explore  # noqa: E402
import runtime.stores as stores  # noqa: E402
import runtime.user_overlay as user_overlay  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _init_git_repo(repo: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo, check=True, capture_output=True)


def _xml_dep(group: str, artifact: str, version: str, scope: str = "") -> str:
    parts = [
        "    <dependency>",
        f"      <groupId>{group}</groupId>",
        f"      <artifactId>{artifact}</artifactId>",
        f"      <version>{version}</version>",
    ]
    if scope:
        parts.append(f"      <scope>{scope}</scope>")
    parts.append("    </dependency>")
    return "\n".join(parts)


def _create_multi_ecosystem_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _init_git_repo(repo)
    (repo / ".gitignore").write_text(".venv/\nnode_modules/\ntarget/\n", encoding="utf-8")
    (repo / "package.json").write_text(
        json.dumps({"name": "polyglot-mono", "workspaces": ["services/*"]}),
        encoding="utf-8",
    )
    (repo / "Dockerfile").write_text("FROM python:3.14-slim\n", encoding="utf-8")
    wf = repo / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text(
        "jobs:\n  test:\n    steps:\n      - uses: actions/checkout@v4\n",
        encoding="utf-8",
    )

    # Subproject 1: Python API + pytest + playwright
    py_svc = repo / "services" / "api"
    (py_svc / "src").mkdir(parents=True)
    (py_svc / "tests").mkdir(parents=True)
    (py_svc / "pyproject.toml").write_text(
        '[project]\nname = "api"\nrequires-python = ">=3.14"\ndependencies = ["fastapi==0.115.6", "pydantic>=2.9"]\n'
        '[dependency-groups]\ntest = ["pytest==8.3.4", "playwright==1.49.0"]\n',
        encoding="utf-8",
    )
    (py_svc / "src" / "app.py").write_text(
        "class PaymentOrder(BaseModel):\n    pass\n\n@app.post('/api/orders')\ndef submit_order(amount: int) -> dict:\n    if amount <= 0:\n        raise ValueError('positive amount required')\n    return {'ok': True}\n",
        encoding="utf-8",
    )
    (py_svc / "tests" / "test_orders.py").write_text(
        "def test_submit_order():\n    result = 1 + 1\n    assert result == 2\n",
        encoding="utf-8",
    )

    # Subproject 2: Node Web + lockfile + @playwright/test
    web_svc = repo / "services" / "web"
    (web_svc / "src").mkdir(parents=True)
    (web_svc / "e2e").mkdir(parents=True)
    (web_svc / "package.json").write_text(
        json.dumps({
            "name": "@mono/web",
            "description": "Web frontend",
            "dependencies": {"react": "^19.0.0"},
            "devDependencies": {"typescript": "^5.7.0", "@playwright/test": "^1.49.0", "vitest": "^2.1.0"},
        }),
        encoding="utf-8",
    )
    (web_svc / "package-lock.json").write_text(
        json.dumps({
            "lockfileVersion": 3,
            "packages": {
                "node_modules/react": {"version": "19.0.2"},
                "node_modules/typescript": {"version": "5.7.3"},
                "node_modules/@playwright/test": {"version": "1.49.1"},
            },
        }),
        encoding="utf-8",
    )
    (web_svc / "src" / "index.ts").write_text("export function renderHome() { return 'home'; }\n", encoding="utf-8")
    (web_svc / "e2e" / "home.spec.ts").write_text("test('home renders', () => {});\n", encoding="utf-8")

    # Subproject 3: Java Maven + JUnit + Selenium
    jvm_svc = repo / "services" / "billing-jvm"
    (jvm_svc / "src" / "main").mkdir(parents=True)
    (jvm_svc / "src" / "test").mkdir(parents=True)
    pom_deps = "\n".join([
        _xml_dep("org.springframework.boot", "spring-boot-starter-web", "3.4.0"),
        _xml_dep("org.seleniumhq.selenium", "selenium-java", "${selenium.version}", "test"),
        _xml_dep("org.junit.jupiter", "junit-jupiter", "5.11.3", "test"),
    ])
    (jvm_svc / "pom.xml").write_text(
        "<project>\n"
        "  <properties>\n"
        "    <selenium.version>4.27.0</selenium.version>\n"
        "  </properties>\n"
        "  <dependencies>\n"
        f"{pom_deps}\n"
        "  </dependencies>\n"
        "</project>\n",
        encoding="utf-8",
    )
    (jvm_svc / "src" / "main" / "Billing.java").write_text(
        "public class Billing { public void settleInvoice() {} }\n",
        encoding="utf-8",
    )
    (jvm_svc / "src" / "test" / "BillingTest.java").write_text(
        '@DisplayName("Settle invoice")\nclass BillingTest {}\n',
        encoding="utf-8",
    )

    # Subproject 4: Go service
    go_svc = repo / "services" / "gateway"
    go_svc.mkdir(parents=True)
    (go_svc / "go.mod").write_text(
        "module example.com/gateway\n\ngo 1.23.4\n\nrequire (\n\tgithub.com/gin-gonic/gin v1.10.0\n\tgithub.com/stretchr/testify v1.9.0\n)\n",
        encoding="utf-8",
    )
    (go_svc / "main.go").write_text("package main\nfunc routeTraffic() {}\n", encoding="utf-8")

    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "init polyglot repo"], cwd=repo, check=True, capture_output=True)


def test_897_discovery_curriculum_lint_bidirectional_and_untracked_hygiene(tmp_path: Path) -> None:
    repo = tmp_path / "polyglot"
    _create_multi_ecosystem_repo(repo)
    tracked_gi_before = (repo / ".gitignore").read_bytes()

    inv = domain_technology.discover_technology(repo)
    by_dep = {d["dependency"]: d for d in inv["dependencies"]}

    # Dev vs test-automation separation + lockfile & property pinning
    assert by_dep["fastapi"]["category"] == "dev" and by_dep["fastapi"]["version"] == "0.115.6"
    assert by_dep["typescript"]["category"] == "dev" and by_dep["typescript"]["version"] == "5.7.3"
    assert by_dep["react"]["category"] == "dev" and by_dep["react"]["version"] == "19.0.2"
    assert by_dep["org.springframework.boot:spring-boot-starter-web"]["category"] == "dev"
    assert by_dep["github.com/gin-gonic/gin"]["category"] == "dev"

    assert by_dep["pytest"]["category"] == "test-automation" and by_dep["pytest"]["version"] == "8.3.4"
    assert by_dep["@playwright/test"]["category"] == "test-automation" and by_dep["@playwright/test"]["version"] == "1.49.1"
    assert by_dep["org.seleniumhq.selenium:selenium-java"]["category"] == "test-automation"
    assert by_dep["org.seleniumhq.selenium:selenium-java"]["version"] == "4.27.0"
    assert by_dep["org.junit.jupiter:junit-jupiter"]["category"] == "test-automation"
    assert by_dep["github.com/stretchr/testify"]["category"] == "test-automation"
    assert by_dep["fastapi"]["subprojects"] == ["api"]

    # Untracked hygiene: build_technology_kb & bootstrap_layers keep wiki/technology & stores ignored in git status
    domain_technology.build_technology_kb(repo, sync_stores=False)
    gst_tech = subprocess.run(["git", "status", "--short"], cwd=repo, check=True, capture_output=True, text=True)
    assert gst_tech.stdout.strip() == ""

    # Full 3-arm bootstrap
    boot = domain_layers.bootstrap_layers(repo, seed_scouts=True)
    assert boot["ok"] is True
    assert boot["technology_kb"]["counts"]["dev"] >= 5
    assert boot["technology_kb"]["counts"]["test-automation"] >= 5

    # Untracked hygiene: .gitignore untouched and zero wiki/technology/store paths dirty git status
    assert (repo / ".gitignore").read_bytes() == tracked_gi_before
    gst = subprocess.run(["git", "status", "--short"], cwd=repo, check=True, capture_output=True, text=True)
    dirty_lines = [ln for ln in gst.stdout.splitlines() if ln.strip() and not ln.strip().endswith(".agents/")]
    assert dirty_lines == []

    # Frontmatter schema + vault lint clean
    wiki = domain_vault._kb_wiki_dir(repo)
    assert domain_vault.lint(repo) == []
    pytest_note = wiki / "technology" / "test-automation" / "pytest.md"
    assert pytest_note.is_file()
    meta, body = domain_vault._parse_frontmatter(pytest_note.read_text(encoding="utf-8"))
    for req_key in ("dependency", "version", "category", "subprojects", "code_areas", "official_sources", "last_verified"):
        assert req_key in meta
    assert meta["category"] == "test-automation"
    assert "Domain Mastery Curriculum" in body

    # Taint-isolated scout verification + ingest
    tech_syl = json.loads((wiki / "technology" / "learning-syllabus.json").read_text(encoding="utf-8"))
    assert tech_syl["scoutPolicy"]["taintIsolation"] == "scout-web-only"
    assert tech_syl["scoutPolicy"]["officialSourcesOnly"] is True
    with pytest.raises(ValueError):
        domain_technology.ingest_technology_scout_report(
            repo,
            track_id="tech-test-automation-pytest",
            url="https://docs.pytest.org/",
            content="This run has not verified an answer for: pytest",
        )
    ing = domain_technology.ingest_technology_scout_report(
        repo,
        track_id="tech-test-automation-pytest",
        url="https://docs.pytest.org/en/8.3.x/",
        content="Verified pytest 8.3.4 fixture scope rules and tmp_path isolation from docs.pytest.org.",
    )
    assert ing["status"] == "verified"

    # Bidirectional mapping round-trip (forward + reverse + pre_code_brief + kb_impact + skill)
    fwd_api = domain_technology.resolve_technology_for_path(repo, "services/api/src")
    assert any(h["dependency"] == "fastapi" for h in fwd_api)
    assert any(h["dependency"] == "pytest" for h in fwd_api)

    rev_pw = domain_technology.trace_technology_blast_radius(repo, "playwright")
    assert "api" in rev_pw["affected_subprojects"] and "web" in rev_pw["affected_subprojects"]

    brief = domain_dsl.pre_code_brief(repo, "services/api/src")
    assert brief["technology_knowledge"] and brief["product_knowledge"] and brief["business_knowledge"]
    impact = domain_vault.kb_impact(repo, "services/api")
    assert impact["touched_technology"]

    skill_txt = Path(boot["resident_skill"]["skill_path"]).read_text(encoding="utf-8")
    assert "technology/l0-technology-landscape.md" in skill_txt
    assert "product/l0-product-map.md" in skill_txt
    assert "business/l0-domain-landscape.md" in skill_txt

    # MemPalace + Graphify unified query
    ov_hits = explore.retrieve_overlay(repo, "pytest fixture scope")
    assert any("technology/test-automation/pytest.md" in h["path"] for h in ov_hits["hits"])
    kg_hits = brain_bridge.kg_query(repo, "pytest")
    assert kg_hits["triples"]
    explained = brain_bridge.explain_with_context(repo, "services/api/src/app.py::PaymentOrder")
    assert any("wiki/product/" in n["path"] for n in explained["vault_notes"])
    assert any("wiki/technology/" in n["path"] for n in explained["vault_notes"])

    # CLI wiring
    cli = subprocess.run(
        [sys.executable, str(tool_entry(ROOT)), "kb", "tech-impact", "selenium", "--project", str(repo)],
        cwd=str(ROOT), capture_output=True, text=True, check=False,
    )
    assert cli.returncode == 0 and "billing-jvm" in cli.stdout


def test_897_and_892_first_prompt_4pillar_and_stale_technology_self_heal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "heal-repo"
    repo.mkdir()
    _init_git_repo(repo)
    (repo / "pyproject.toml").write_text('[project]\nname = "svc"\ndependencies = ["httpx==0.28.0"]\n', encoding="utf-8")
    (repo / "app.py").write_text("class SessionToken:\n    pass\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True, capture_output=True)

    entry_gate = _load("wave1c_entry_gate", hooks_root(ROOT) / "entry_gate.py")
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(tmp_path / "ce-user-state"))
    monkeypatch.setenv("CHAOS_ENGINE_HOOK_LAYER", "user")

    # 1. First prompt in repo with NO --build-dsl auto-heals all 4 pillars + 3 arms
    state = entry_gate.mark_session_injected("sess-1c-first", root=repo, now=100.0)
    assert state["injected"] is True
    assert (repo / ".memory" / "config.json").is_file()
    assert (stores.resolve_palace(repo) / "sqlite_exact.sqlite3").is_file()
    assert (stores.resolve_graph_out(repo) / "graph.json").is_file()
    wiki = domain_vault._kb_wiki_dir(repo)
    assert (wiki / "product" / "l0-product-map.md").is_file()
    assert (wiki / "business" / "l0-domain-landscape.md").is_file()
    assert (wiki / "technology" / "dev" / "httpx.md").is_file()
    assert (wiki / "technology" / "INDEX.md").is_file()

    # Warm probe stays sub-50ms and cached
    t0 = time.perf_counter()
    warm = chaosbrain_heal.probe_and_heal_pillars(repo, auto_heal=True)
    assert (time.perf_counter() - t0) * 1000.0 < 50.0
    assert warm["cached"] is True and warm["status"] == "healthy"

    # 2. Removing any single pillar heals ONLY the missing pillar(s) on first prompt
    (repo / ".memory" / "config.json").unlink()
    rep_mem = entry_gate.ensure_first_prompt_chaosbrain(repo, auto_heal=True, post_pillar_heal=lambda _p, r: f"healed:{','.join(r['healed'])}")
    assert "memory" in rep_mem["healed"]
    assert rep_mem["postPillarHeal"] == "healed:memory"
    assert (repo / ".memory" / "config.json").is_file()

    (stores.resolve_palace(repo) / "sqlite_exact.sqlite3").unlink()
    rep_mp = entry_gate.ensure_first_prompt_chaosbrain(repo, auto_heal=True)
    assert rep_mp["healed"] == ["mempalace"] and (stores.resolve_palace(repo) / "sqlite_exact.sqlite3").is_file()

    (stores.resolve_graph_out(repo) / "graph.json").unlink()
    rep_gr = entry_gate.ensure_first_prompt_chaosbrain(repo, auto_heal=True)
    assert rep_gr["healed"] == ["graphify"] and (stores.resolve_graph_out(repo) / "graph.json").is_file()

    # 3. Removing or drifting technology/ arm triggers automatic self-heal
    (repo / "pyproject.toml").write_text('[project]\nname = "svc"\ndependencies = ["httpx==0.28.0", "pytest==8.3.4"]\n', encoding="utf-8")
    assert domain_technology.technology_drift_status(repo)["stale"] is True
    rep_drift = chaosbrain_heal.probe_and_heal_pillars(repo, auto_heal=True)
    assert "dsl" in rep_drift["healed"]
    assert (wiki / "technology" / "test-automation" / "pytest.md").is_file()
    assert domain_technology.technology_drift_status(repo)["needs_heal"] is False


def test_892_transactional_chaosbrain_writeback_dedupe_and_rollback(tmp_path: Path) -> None:
    repo = tmp_path / "wb-repo"
    repo.mkdir()
    _init_git_repo(repo)
    (repo / "pyproject.toml").write_text('[project]\nname = "billing"\ndependencies = ["fastapi==0.115.0", "pytest==8.3.4"]\n', encoding="utf-8")
    (repo / "billing.py").write_text("class Invoice:\n    pass\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True, capture_output=True)

    summary = {
        "episode_id": "EP-20261216-01",
        "title": "FastAPI lifespan dependency cleanup and pytest tmp_path isolation",
        "lessons": ["Always close async client pools in FastAPI lifespan shutdown."],
        "gotchas": ["Sharing SQLite connections across pytest workers causes lock contention."],
        "domain_rules": ["Invoice totals remain immutable after settlement."],
        "technology_gotchas": [
            {
                "dependency": "pytest",
                "title": "SQLite WAL lock with xdist workers",
                "body": "Use per-worker tmp_path databases instead of a shared sqlite file.",
            }
        ],
        "changed_files": ["billing.py"],
        "subprojects": ["billing"],
        "dependencies": ["pytest", "fastapi"],
    }

    res1 = brain_bridge.chaosbrain_writeback(repo, summary)
    assert res1["ok"] is True and res1["deduplicated"] is False
    assert res1["pillars"]["memory"]["written"] == 1
    assert res1["pillars"]["mempalace"]["kg_triples"] >= 2
    assert res1["pillars"]["mempalace"]["tunnels"] >= 2

    # 1. Memory deduplication on repeat writeback
    events_before = (repo / ".memory" / "events.jsonl").read_text(encoding="utf-8").splitlines()
    res2 = chaosbrain_heal.chaosbrain_writeback(repo, summary)
    assert res2["ok"] is True and res2["deduplicated"] is True
    events_after = (repo / ".memory" / "events.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(events_before) == len(events_after)

    # 2. MemPalace KG + tunnels
    kg_res = brain_bridge.kg_query(repo, "pytest")
    assert any(t["predicate"] == "has_gotcha" for t in kg_res["triples"])

    # 3. Graphify staleness / diff-scoped delta
    assert (repo / ".chaos-engine-state" / "graph-staleness.json").is_file()
    delta_doc = json.loads((repo / ".chaos-engine-state" / "graph-delta.json").read_text(encoding="utf-8"))
    assert "billing.py" in delta_doc["files"]

    # 4. Wiki/DSL filed note + technology gotcha appended
    wiki = domain_vault._kb_wiki_dir(repo)
    assert Path(res1["pillars"]["wiki_dsl"]["filed_note"]).is_file()
    pytest_txt = (wiki / "technology" / "test-automation" / "pytest.md").read_text(encoding="utf-8")
    assert "SQLite WAL lock with xdist workers" in pytest_txt
    assert domain_vault.lint(repo) == []

    # Transactional rollback on mid-writeback failure
    events_snap = (repo / ".memory" / "events.jsonl").read_bytes()
    with mock.patch("runtime.domain_vault.file_back", side_effect=OSError("simulated disk error")):
        with pytest.raises(RuntimeError, match="rolled back"):
            chaosbrain_heal.chaosbrain_writeback(repo, {**summary, "episode_id": "EP-FAIL", "title": "Should roll back"})
    assert (repo / ".memory" / "events.jsonl").read_bytes() == events_snap

    # CLI wiring for chaosbrain-writeback
    wb_cli = subprocess.run(
        [sys.executable, str(tool_entry(ROOT)), "kb", "chaosbrain-writeback", "--project", str(repo), "--summary", "CLI retro lesson: keep fixtures isolated"],
        cwd=str(ROOT), capture_output=True, text=True, check=False,
    )
    assert wb_cli.returncode == 0 and json.loads(wb_cli.stdout)["ok"] is True


def test_897_additional_ecosystems_and_stubbed_scout_transport(tmp_path: Path) -> None:
    repo = tmp_path / "extra-eco"
    (repo / "rust-svc").mkdir(parents=True)
    (repo / "rust-svc" / "Cargo.toml").write_text('[package]\nname = "rsvc"\n[dependencies]\ntokio = "1.0"\n[dev-dependencies]\ncriterion = "0.5"\n', encoding="utf-8")
    (repo / "rust-svc" / "Cargo.lock").write_text('[[package]]\nname = "tokio"\nversion = "1.42.0"\n[[package]]\nname = "criterion"\nversion = "0.5.1"\n', encoding="utf-8")
    (repo / "gradle-svc").mkdir(parents=True)
    (repo / "gradle-svc" / "build.gradle.kts").write_text('dependencies {\n  implementation("io.ktor:ktor-server-core:3.0.1")\n  testImplementation("io.mockk:mockk:1.13.13")\n}\n', encoding="utf-8")
    (repo / "dotnet-svc").mkdir(parents=True)
    (repo / "dotnet-svc" / "App.csproj").write_text('<Project><PropertyGroup><TargetFramework>net9.0</TargetFramework></PropertyGroup><ItemGroup><PackageReference Include="xunit" Version="2.9.2" /></ItemGroup></Project>\n', encoding="utf-8")
    (repo / "ruby-svc").mkdir(parents=True)
    (repo / "ruby-svc" / "Gemfile").write_text("gem 'rspec', '~> 3.13'\n", encoding="utf-8")
    (repo / "php-svc").mkdir(parents=True)
    (repo / "php-svc" / "composer.json").write_text('{"require":{"laravel/framework":"^11.0"},"require-dev":{"phpunit/phpunit":"^11.4"}}', encoding="utf-8")

    inv = domain_technology.discover_technology(repo)
    by_dep = {d["dependency"]: d for d in inv["dependencies"]}
    assert by_dep["tokio"]["version"] == "1.42.0" and by_dep["tokio"]["category"] == "dev"
    assert by_dep["criterion"]["version"] == "0.5.1" and by_dep["criterion"]["category"] == "test-automation"
    assert by_dep["io.mockk:mockk"]["category"] == "test-automation"
    assert by_dep["xunit"]["category"] == "test-automation"
    assert by_dep["rspec"]["category"] == "test-automation"
    assert by_dep["phpunit/phpunit"]["category"] == "test-automation"

    res = domain_technology.build_technology_kb(
        repo,
        scout_transport=lambda dep: f"Official guide verified for {dep['dependency']}@{dep['version']}.",
        sync_stores=False,
    )
    assert res["counts"]["total"] >= 7
    tokio_txt = (domain_vault._kb_wiki_dir(repo) / "technology" / "dev" / "tokio.md").read_text(encoding="utf-8")
    assert "Official guide verified for tokio@1.42.0." in tokio_txt
    assert domain_vault.lint(repo) == []


def test_6239_chaosbrain_heal_skips_protected_checkout(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "protected-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", str(repo))
    res = chaosbrain_heal.probe_and_heal_pillars(repo, auto_heal=True)
    assert res["protected"] is True
    assert res["healed"] == []
    assert not (repo / ".agents").exists()
    assert not (repo / ".chaos-engine-user").exists()
    hooks_res = chaosbrain_heal.ensure_user_scope_project_hooks(repo)
    assert hooks_res["status"] == "skipped-protected"


def test_retro_stage_only_and_external_brain_firewall(tmp_path: Path, monkeypatch) -> None:
    ext = tmp_path / "ext-brain"
    (ext / "knowledge").mkdir(parents=True)
    client_excl = tmp_path / "excluded-ws"
    client_excl.mkdir()
    (ext / "manifest.json").write_text(json.dumps({"excludedPaths": [str(client_excl)]}), encoding="utf-8")
    monkeypatch.setenv("CHAOS_ENGINE_EXTERNAL_BRAIN", str(ext))

    repo = tmp_path / "chaos-engine-ws"
    repo.mkdir()
    _init_git_repo(repo)
    (repo / "app.py").write_text("def ok():\n    return 1\n", encoding="utf-8")

    # 1. post_task_knowledge_refresh(allow_writeback=False default) refreshes graph delta only; zero .memory/ write
    ref = chaosbrain_heal.post_task_knowledge_refresh(repo, session_id="s-ro", changed_files=["app.py"], message="KEEP: validate path inputs")
    assert ref["ok"] is True and ref["writeback"]["skipped"] is True and ref["writeback"]["reason"] == "stage-only"
    assert not (repo / ".memory" / "events.jsonl").exists()
    assert chaosbrain_heal.chaosbrain_writeback(repo, {"title": "unconfirmed", "lessons": ["Never skip confirmation"]}, confirmed=False)["skipped"] is True

    # 2. Firewall blocks hrsd-* and manifest excludedPaths
    hrsd = tmp_path / "hrsd-mobile"
    hrsd.mkdir()
    assert chaosbrain_heal.resolve_external_brain(hrsd) is None
    assert chaosbrain_heal.resolve_external_brain(client_excl) is None
    assert chaosbrain_heal.resolve_external_brain(repo) == ext.resolve()

    # 3. Confirmed write_external_brain_lesson writes + deduplicates; unconfirmed refuses
    assert chaosbrain_heal.write_external_brain_lesson(repo, {"text": "Unconfirmed rule"}, confirmed=False)["skipped"] is True
    w1 = chaosbrain_heal.write_external_brain_lesson(repo, {"text": "Always run CI gates across repos", "polarity": "KEEP"}, confirmed=True, refresh_stores=False)
    assert w1["ok"] is True and w1["deduplicated"] is False
    w2 = chaosbrain_heal.write_external_brain_lesson(repo, {"text": "Always run CI gates across repos", "polarity": "KEEP"}, confirmed=True, refresh_stores=False)
    assert w2["deduplicated"] is True
