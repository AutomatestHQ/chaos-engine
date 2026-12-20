"""Offline epic verification suite for #635: Obsidian-compatible raw/ + wiki/ domain vault."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, hooks_root, runtime_root, tool_entry  # noqa: E402

ensure_import_path(ROOT)
import runtime.brain_bridge as brain_bridge  # noqa: E402
import runtime.domain_vault as domain_vault  # noqa: E402
import runtime.explore as explore  # noqa: E402
import runtime.intake as intake  # noqa: E402
import runtime.plan_model as plan_model  # noqa: E402
import runtime.pre_done_review as pre_done_review  # noqa: E402
import runtime.user_overlay as user_overlay  # noqa: E402


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_vault_skeleton_external_path_and_non_destructive_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    overlay = user_overlay.project_overlay(proj)
    created = user_overlay.ensure_skeleton(overlay)
    for expected in ("raw/", "raw/assets/", "wiki/", "wiki/domain/", "wiki/entities/", "wiki/concepts/", "wiki/decisions/", "wiki/index.md", "wiki/log.md"):
        assert expected in created
    (overlay / "wiki" / "index.md").write_text("# Custom Index\n", encoding="utf-8")
    assert "wiki/index.md" not in user_overlay.ensure_skeleton(overlay)
    assert (overlay / "wiki" / "index.md").read_text(encoding="utf-8") == "# Custom Index\n"

    # External Obsidian vault path (~ / abs) in .chaos-engine.toml
    ext_vault = tmp_path / "ext-obsidian-vault"
    monkeypatch.setenv("HOME", str(tmp_path))
    (proj / ".chaos-engine.toml").write_text('[overlay]\npath = "~/ext-obsidian-vault"\nvault_mode = true\n', encoding="utf-8")
    assert user_overlay.project_overlay(proj) == ext_vault.resolve()
    assert user_overlay.vault_mode(proj) is True
    user_overlay.ensure_skeleton(ext_vault)
    assert (ext_vault / "raw" / "assets").is_dir() and (ext_vault / "wiki" / "domain").is_dir()


def test_raw_immutability_guard_blocks_edits_and_allows_reads_and_new_ingest(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    overlay = user_overlay.project_overlay(proj)
    user_overlay.ensure_skeleton(overlay)
    raw_doc = overlay / "raw" / "prd.md"
    raw_doc.write_text("# Immutable PRD\n", encoding="utf-8")

    guard = _load(hooks_root(ROOT) / "guard.py", "ce_guard_635")
    for tool_name, tool_input, cmds in (
        ("Edit", {"file_path": str(raw_doc)}, ()),
        ("Write", {"file_path": str(raw_doc)}, ()),
        ("MultiEdit", {"file_path": ".chaos-engine-user/raw/prd.md"}, ()),
        ("Edit", {"patch": f"--- a/{raw_doc}\n+++ b/{raw_doc}\n"}, ()),
        ("Bash", {}, (f"rm -f {raw_doc}",)),
        ("Bash", {}, (f"echo hack > {raw_doc}",)),
    ):
        reason = guard.raw_vault_immutable_reason(tool_name, tool_input, cmds, root=proj)
        assert "raw/ sources are immutable" in reason

    # Reads and brand-new target writes are allowed; second overwrite is refused by ingest
    assert guard.raw_vault_immutable_reason("Read", {"file_path": str(raw_doc)}, (), root=proj) == ""
    new_clip = overlay / "raw" / "new-clip.md"
    assert guard.raw_vault_immutable_reason("Write", {"file_path": str(new_clip)}, (), root=proj) == ""
    res = domain_vault.ingest(proj, name="clip.md", content="# Clipped spec\n")
    assert Path(res["path"]).is_file()
    with pytest.raises(FileExistsError):
        domain_vault.ingest(proj, name="clip.md", content="# Overwrite attempt\n")


def test_vault_engine_lint_file_back_retrieval_and_sessionstart_indicator(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    overlay = user_overlay.project_overlay(proj)
    user_overlay.ensure_skeleton(overlay)
    (overlay / "raw" / "pricing.md").write_text("# Raw Pricing PRD\n", encoding="utf-8")

    # scan-raw detects unprocessed drop; file-back compiles domain note + updates log.md + index.md
    assert domain_vault.scan_raw(proj)["unprocessed"] == ["raw/pricing.md"]
    fb = domain_vault.file_back(
        proj,
        title="Checkout Pricing Rules",
        kind="domain",
        body="Minimum basket uses harness/runtime/user_overlay.py::project_overlay for vault lookup. Links [[pricing.md]] and [[pricing-glossary]].",
        sources=["raw/pricing.md"],
        tags=["pricing", "domain"],
        links=["pricing-glossary"],
    )
    assert Path(fb["path"]).is_file()
    assert domain_vault.scan_raw(proj)["unprocessed"] == []
    index_text = (overlay / "wiki" / "index.md").read_text(encoding="utf-8")
    assert "[[domain/checkout-pricing-rules]]" in index_text
    assert "file-back" in (overlay / "wiki" / "log.md").read_text(encoding="utf-8")

    # MemPalace kb_domain room mapping, auto-synced KG triples, retrieve_overlay, brain explain, SessionStart 1-liner
    assert explore.ROOMS["wiki/domain"] == "kb_domain" and explore.ROOMS["wiki/decisions"] == "kb_app"
    assert (proj / ".chaos-engine-state" / "overlay-index.json").is_file()
    kg_page = brain_bridge.kg_query(proj, "checkout-pricing-rules")
    assert kg_page["degraded"] is False and any(t["predicate"] == "anchors" for t in kg_page["triples"])
    synced = explore.reindex(proj)
    assert "kb_domain" in synced["rooms"] and synced["count"] >= 1
    hit = explore.retrieve_overlay(proj, "Checkout Pricing Rules")
    assert any("wiki/domain/checkout-pricing-rules.md" in h["path"] for h in hit["hits"])
    explained = brain_bridge.explain_with_context(proj, "harness/runtime/user_overlay.py::project_overlay")
    assert any("checkout-pricing-rules.md" in row["path"] for row in explained["vault_notes"])
    assert any(t["predicate"] == "anchors" for t in explained["decisions"]["triples"])
    entry = user_overlay.entry_lines(proj)
    assert "Domain vault: 1 wiki pages (0 unprocessed in raw/)" in entry

    # Lint catches all 6 fault classes
    fake_tok = "eyJ" + ("a" * 12) + ".eyJ" + ("b" * 12)
    (overlay / "wiki" / "concepts" / "pricing-glossary.md").write_text(
        "---\ntitle: Pricing Glossary\ntype: concept\ntags: [\"pricing\"]\nsources: [\"raw/pricing.md\"]\nupdated_at: 2020-01-01\nverified_by: tester\nstatus: active\n---\n\nSee [[checkout-pricing-rules]] and [[missing-note]]. Token: "
        + fake_tok
        + "\n",
        encoding="utf-8",
    )
    (overlay / "wiki" / "entities" / "bad.md").write_text("# No frontmatter and one word.\nMinimum basket uses project overlay vault lookup.\n", encoding="utf-8")
    (overlay / "wiki" / "entities" / "dup.md").write_text(
        "---\ntitle: Dup\ntype: entity\ntags: []\nsources: []\nupdated_at: 2026-12-08\nverified_by: x\nstatus: active\n---\nMinimum basket uses project overlay vault lookup for domain pricing rules and notes today.\n[[index]] [[pricing-glossary]]\n",
        encoding="utf-8",
    )
    (overlay / "wiki" / "entities" / "dup2.md").write_text(
        "---\ntitle: Dup2\ntype: entity\ntags: []\nsources: []\nupdated_at: 2026-12-08\nverified_by: x\nstatus: active\n---\nMinimum basket uses project overlay vault lookup for domain pricing rules and notes today.\n[[index]] [[pricing-glossary]]\n",
        encoding="utf-8",
    )
    codes = {f["code"] for f in domain_vault.lint(proj)}
    assert {"broken-wikilink", "orphan", "missing-frontmatter", "stale", "near-duplicate", "secret-leak"} <= codes

    # CLI wiring via tool.py vault status
    cli = subprocess.run([sys.executable, str(tool_entry(ROOT)), "vault", "status", "--project", str(proj)], cwd=str(ROOT), capture_output=True, text=True, check=False)
    assert cli.returncode == 0 and json.loads(cli.stdout)["wiki_pages"] >= 4


def test_issue_698_intake_business_kb_impact_lint_and_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "app"
    (proj / "src").mkdir(parents=True)
    (proj / "tests").mkdir(parents=True)
    (proj / ".chaos-engine").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_ROOT", str(tmp_path / "ce-state"))
    monkeypatch.chdir(proj)

    (proj / "src" / "pricing.py").write_text(
        "@app.get('/api/pricing/quote')\n"
        "class OrderQuote:\n"
        "    pass\n"
        "def quote_total(total: int) -> int:\n"
        "    if total < 50:  # minimum basket threshold\n"
        "        raise ValueError('minimum basket')\n"
        "    return total\n",
        encoding="utf-8",
    )
    (proj / "tests" / "test_pricing.py").write_text("def test_quote_total():\n    assert True\n", encoding="utf-8")

    # 1. Ref parsing + needs-auth fail-safe without tokens
    assert intake.parse_work_item_ref("https://acme.atlassian.net/browse/PAY-42")["provider"] == "jira"
    assert intake.parse_work_item_ref("AB#99")["provider"] == "azure-boards"
    assert intake.parse_work_item_ref("ShaftHQ/chaos-engine#698")["provider"] == "github"
    assert intake.parse_work_item_ref("gl#17")["provider"] == "gitlab"
    for var in ("JIRA_API_TOKEN", "JIRA_BASE_URL", "AZURE_DEVOPS_EXT_PAT", "ADO_PAT", "GITLAB_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    blocked = intake.hydrate_work_item(proj, "PAY-42", transport=lambda p: intake._default_transport({"provider": "jira", "id": "PAY-42", "url": "PAY-42"}))
    assert blocked["status"] == "needs-auth"

    # 2. Jira ADF + Azure HTML + GitHub --seed-plan hydration with secret scrubbing
    fake_tok = "ghp_" + ("A" * 24)
    jira_res = intake.hydrate_work_item(
        proj,
        "https://acme.atlassian.net/browse/PAY-42",
        transport=lambda p: {
            "status": "ok",
            "source": "mock:jira",
            "payload": {
                "key": "PAY-42",
                "fields": {
                    "summary": "Checkout minimum basket quote",
                    "status": {"name": "Ready"},
                    "description": {
                        "type": "doc",
                        "content": [
                            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Acceptance Criteria"}]},
                            {"type": "bulletList", "content": [{"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": f"Return quote under 200ms token {fake_tok}"}]}]}]},
                            {"type": "paragraph", "content": [{"type": "text", "text": "Should provide clean UX."}]},
                        ],
                    },
                },
            },
        },
        seed_plan=True,
        plan_task="pay-42",
    )
    assert jira_res["status"] == "ok" and jira_res["seeded_plan"] == "pay-42"
    assert fake_tok not in Path(jira_res["raw_path"]).read_text(encoding="utf-8")
    assert any("AC-1" == ac["id"] for ac in jira_res["acceptance_criteria"])
    assert any("ambiguous" in q.casefold() or "clean" in q.casefold() for q in jira_res["open_questions"])
    assert (proj / ".chaos-engine-state" / "plans" / "pay-42.json").is_file() or plan_model.load("pay-42") is not None

    ado_res = intake.hydrate_work_item(
        proj,
        "AB#77",
        transport=lambda p: {
            "status": "ok",
            "source": "mock:ado",
            "payload": {
                "id": 77,
                "fields": {
                    "System.Title": "Quote endpoint HTML spec",
                    "System.State": "Active",
                    "System.Description": "<p>Compute <strong>order</strong> quote &amp; validate.</p>",
                    "Microsoft.VSTS.Common.AcceptanceCriteria": "<ul><li>Reject total &lt; 50 with HTTP 400</li></ul>",
                },
            },
        },
    )
    assert ado_res["id"] == "AB#77" and any("Reject total < 50" in ac["text"] for ac in ado_res["acceptance_criteria"])

    # 3. build_kb + kb_impact + new lint codes
    kb = domain_vault.build_kb(proj)
    assert kb["counts"]["routes"] >= 1 and any("capabilities/" in p for p in kb["written"])
    assert any("rules/" in p for p in kb["written"])
    impact = domain_vault.kb_impact(proj, "/api/pricing/quote")
    assert impact["query"] == "/api/pricing/quote" and impact["touched_capabilities"] and impact["code_entrypoints"]

    overlay = user_overlay.project_overlay(proj)
    (overlay / "wiki" / "rules" / "bad-rule.md").write_text(
        "---\ntitle: Bad Rule\ntype: rule\ntags: []\nsources: []\nupdated_at: 2026-12-08\nverified_by: x\nstatus: active\n---\nMissing file `src/missing.py:99`.\n[[index]] [[traceability-matrix]]\n",
        encoding="utf-8",
    )
    (overlay / "wiki" / "rules" / "orphan-rule.md").write_text(
        "---\ntitle: Orphan Rule\ntype: rule\ntags: []\nsources: []\nupdated_at: 2026-12-08\nverified_by: x\nstatus: active\n---\nUnanchored invariant prose without citation.\n[[index]] [[traceability-matrix]]\n",
        encoding="utf-8",
    )
    codes = {f["code"] for f in domain_vault.lint(proj)}
    assert {"broken-code-citation", "orphan-rule"} <= codes

    # 4. Pre-done mechanical gate + CLI wiring
    problems = pre_done_review.mechanical_problems({"project_root": str(proj), "product_domain_changed": True, "kb_synced": False, "kb_lint_clean": False})
    assert any("business-kb:" in p for p in problems) and any("vault lint" in p for p in problems)
    cli_kb = subprocess.run([sys.executable, str(tool_entry(ROOT)), "kb", "impact", "/api/pricing/quote", "--project", str(proj)], cwd=str(ROOT), capture_output=True, text=True, check=False)
    assert cli_kb.returncode == 0 and "src/pricing.py" in cli_kb.stdout


def test_builtin_dsl_product_business_layers_and_scout_syllabus_e2e(tmp_path: Path) -> None:
    """Verify 7-story built-in DSL, Product/Business L0-L2, 6-state Reconciler, Scout Syllabus, Store Folding & BAU loop."""
    import runtime.domain_layers as domain_layers

    mono = tmp_path / "acme-monorepo"
    mono.mkdir()
    subprocess.run(["git", "init"], cwd=mono, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=mono, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=mono, check=True)
    (mono / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    (mono / "package.json").write_text(
        json.dumps({"name": "acme-monorepo", "workspaces": ["packages/*"]}),
        encoding="utf-8",
    )

    billing = mono / "packages" / "billing"
    billing.mkdir(parents=True)
    (billing / "package.json").write_text(
        json.dumps({"name": "@acme/billing", "description": "Invoicing and ledger settlement bounded context"}),
        encoding="utf-8",
    )
    (billing / "settlement.py").write_text(
        "class Invoice(BaseModel):\n"
        "    pass\n\n"
        "class CreditNote(BaseModel):\n"
        "    pass\n\n"
        "@app.post('/billing/settle')\n"
        "def settle_invoice(amount: int) -> dict:\n"
        "    if amount <= 0:\n"
        "        raise ValueError('Settlement amount must be positive')\n"
        "    return {'ok': True}\n",
        encoding="utf-8",
    )
    (billing / "test_settlement.py").write_text(
        "def test_settle_invoice_positive_amount():\n    assert True\n",
        encoding="utf-8",
    )

    fulfill = mono / "packages" / "fulfillment"
    fulfill.mkdir(parents=True)
    (fulfill / "package.json").write_text(
        json.dumps({"name": "@acme/fulfillment", "description": "Warehouse dispatch and consignee shipment context"}),
        encoding="utf-8",
    )
    (fulfill / "dispatch.py").write_text(
        "class ConsigneeShipment(BaseModel):\n"
        "    pass\n\n"
        "@app.post('/fulfillment/dispatch')\n"
        "def dispatch_parcel(weight: int) -> dict:\n"
        "    if weight <= 0:\n"
        "        raise ValueError('Parcel weight must be positive')\n"
        "    return {'dispatched': True}\n",
        encoding="utf-8",
    )
    (fulfill / "test_dispatch.py").write_text(
        "def test_dispatch_parcel_consignee():\n    assert True\n",
        encoding="utf-8",
    )

    subprocess.run(["git", "add", "."], cwd=mono, check=True)
    subprocess.run(
        ["git", "commit", "-m", "feat(billing): implement #101 Invoice settlement and supersede #99"],
        cwd=mono,
        check=True,
        capture_output=True,
    )
    tracked_gitignore_before = (mono / ".gitignore").read_bytes()

    bundle = tmp_path / "backlog.json"
    bundle.write_text(
        json.dumps([
            {
                "id": "GH-101",
                "number": 101,
                "title": "Settle Invoice positive amount validation",
                "state": "closed",
                "labels": ["billing"],
                "body": "- Must settle Invoice with positive amount",
                "updatedAt": "2025-01-01T00:00:00Z",
                "url": "https://github.com/acme/mono/issues/101",
            },
            {
                "id": "GH-99",
                "number": 99,
                "title": "Legacy Invoice batch settlement v1",
                "state": "closed",
                "labels": ["billing"],
                "body": "- Settle Invoice via batch file",
                "updatedAt": "2024-01-01T00:00:00Z",
                "url": "https://github.com/acme/mono/issues/99",
            },
            {
                "id": "GH-105",
                "number": 105,
                "title": "Multi-carrier customs declaration split",
                "state": "open",
                "labels": ["fulfillment"],
                "body": "- Support seamless customs tariff declaration TBD",
                "updatedAt": "2026-12-01T00:00:00Z",
                "url": "https://github.com/acme/mono/issues/105",
            },
        ]),
        encoding="utf-8",
    )
    crawl_res = intake.crawl_backlog(mono, str(bundle))
    assert crawl_res["status"] == "ok" and crawl_res["count"] == 3

    boot = domain_layers.bootstrap_layers(mono, seed_scouts=True)
    assert boot["ok"] is True
    assert (mono / ".gitignore").read_bytes() == tracked_gitignore_before
    assert boot["product_kb"]["contexts"] == 2
    assert boot["reconciliation"]["implemented"] >= 1
    assert boot["reconciliation"]["superseded-by-code"] >= 1
    assert boot["reconciliation"]["planned-unimplemented"] >= 1

    overlay = user_overlay.project_overlay(mono)
    syl_path = overlay / "wiki" / "business" / "learning-syllabus.json"
    syl_doc = json.loads(syl_path.read_text(encoding="utf-8"))
    assert syl_doc["schema"] == "ce-learning-syllabus/v1"
    assert syl_doc["scoutPolicy"]["taintIsolation"] == "scout-web-only"
    first_track = syl_doc["domains"][0]["tracks"][0]["track_id"]
    scout_prompt = overlay / "raw" / "research-runs" / first_track / "scout-prompt.md"
    assert scout_prompt.is_file() and "Scout taint firewall" in scout_prompt.read_text(encoding="utf-8")

    try:
        domain_layers.ingest_scout_report(
            mono,
            track_id=first_track,
            url="https://example.org/spec",
            content="This run has not verified an answer for: test",
        )
        raise AssertionError("Expected verify gate ValueError")
    except ValueError as exc:
        assert "verify gate" in str(exc)

    ing = domain_layers.ingest_scout_report(
        mono,
        track_id=first_track,
        url="https://example.org/ledger-standard",
        content="Verified double-entry CreditNote reversal invariants per ISO-20022.",
    )
    assert ing["status"] == "verified"

    spec_path = overlay / "wiki" / "dsl" / "spec.json"
    spec_doc = json.loads(spec_path.read_text(encoding="utf-8"))
    for ctx_entry in spec_doc["contexts"]:
        if ctx_entry["id"] == "fulfillment":
            ctx_entry["avoid_aliases"] = ["Invoice"]
            ctx_entry["forbid_patterns"] = ["raw_sql_execute"]
    spec_path.write_text(json.dumps(spec_doc, indent=2) + "\n", encoding="utf-8")
    domain_layers.build_dsl(mono)

    bad_test = fulfill / "test_bad_bypass.py"
    bad_test.write_text(
        "def test_fulfillment_Invoice_leak():\n    raw_sql_execute('SELECT 1')\n",
        encoding="utf-8",
    )
    lint_fail = domain_layers.lint_dsl(mono)
    assert lint_fail["ok"] is False
    kinds = {v["kind"] for v in lint_fail["violations"]}
    assert "vocabulary-drift" in kinds and "dsl-layer-bypass" in kinds
    bad_test.unlink()
    assert domain_layers.lint_dsl(mono)["ok"] is True

    graph_json = Path(boot["store_bridges"]["stores"]["graph_json"])
    g_doc = json.loads(graph_json.read_text(encoding="utf-8"))
    doc_ids = {n.get("id") for n in g_doc.get("nodes", []) if isinstance(n, dict)}
    assert any("product/l0-product-map.md" in str(did) for did in doc_ids)
    assert any("business/l0-domain-landscape.md" in str(did) for did in doc_ids)
    kg_hits = brain_bridge.kg_query(mono, "Invoice")
    assert kg_hits["triples"]

    delta = domain_layers.bau_delta(
        mono,
        title="Partial CreditNote multi-currency refund",
        context_id="billing",
        ticket_ref="JIRA-880",
        summary="Allow partial CreditNote issuance without mutating settled Invoice rows.",
    )
    assert delta["lifecycle"] == "planned"
    brief = domain_layers.pre_code_brief(mono, "billing CreditNote")
    assert brief["resident_po_skills"] and brief["open_bau_deltas"] and brief["dsl_specs"]
    archived = domain_layers.bau_delta(
        mono,
        title="Partial CreditNote multi-currency refund",
        context_id="billing",
        ticket_ref="JIRA-880",
        archive=True,
    )
    assert archived["lifecycle"] == "archived"
    assert domain_layers.eval_comprehension(mono)["ok"] is True


def test_scout_web_only_runtime_profile_and_pretooluse_firewall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hosts = _load(runtime_root(ROOT) / "hosts.py", "ce_scout_hosts_857")
    for rel in (".grok/agents/chaos-engine-scout.md", ".claude/agents/chaos-engine-scout.md"):
        assert rel in hosts.ROLE_ADAPTER_PATHS and rel in hosts.managed_paths()
        txt = hosts.role_adapter_desired(rel).decode("utf-8")
        assert "tools: WebSearch, WebFetch, web_search, web_fetch" in txt
        assert "disallowedTools:" in txt
        if rel.startswith(".claude/"):
            assert "mcpServers: []" in txt and "omitClaudeMd: true" in txt and "permissionMode: plan" in txt
        else:
            assert "mcpInheritance: none" in txt
    assert ".codex/agents/chaos-engine-scout.toml" in hosts.ROLE_ADAPTER_PATHS
    assert 'sandbox_mode = "read-only"' in hosts.role_adapter_desired(".codex/agents/chaos-engine-scout.toml").decode("utf-8")

    deep_research = _load(runtime_root(ROOT) / "deep_research.py", "ce_scout_dr")
    syl = tmp_path / "syl.json"
    syl.write_text(json.dumps({"domains": [{"tracks": [{"track_id": "t1", "topic": "ISO", "queries": ["ISO 20022"], "brief": {"constraints": ["Scout taint firewall: web search/browse ONLY"]}}]}]}), encoding="utf-8")
    out_dir = tmp_path / "runs"
    deep_research.from_syllabus(syl, out_dir, breadth=2)
    run_doc = json.loads((out_dir / "t1" / "run.json").read_text(encoding="utf-8"))
    assert run_doc["taintIsolation"] == "scout-web-only" and run_doc["subagent_type"] == "chaos-engine-scout"
    assert "chaos-engine-scout" in (out_dir / "t1" / "scout-prompt.md").read_text(encoding="utf-8")

    monkeypatch.setenv("CHAOS_ENGINE_HOOK_ENFORCE", "1")
    guard = _load(hooks_root(ROOT) / "guard.py", "ce_scout_guard")
    kernel = _load(hooks_root(ROOT) / "kernel.py", "ce_scout_kernel")
    assert kernel.FIELD_ALIASES.get("subagentType") == "subagent_type"

    for bad_input in ({"prompt": "Read scout-prompt.md (taintIsolation: scout-web-only)"}, {"subagent_type": "general-purpose", "prompt": "Scout taint firewall"}):
        assert guard._guarded_event({"hook_event_name": "PreToolUse", "tool_name": "spawn_subagent", "tool_input": bad_input, "cwd": str(tmp_path)}, "grok") != 0
    assert "unrestricted subagents are blocked" not in guard._scout_taint_guard_reason({}, "spawn_subagent", {"subagent_type": "chaos-engine-scout", "prompt": "Scout taint firewall"})

    for blocked in ("run_terminal_command", "read_file", "write", "use_tool", "spawn_subagent"):
        raw = {"hook_event_name": "PreToolUse", "session_id": "sess-scout", "subagentType": "chaos-engine-scout", "toolName": blocked, "toolInput": {"command": "id"}, "cwd": str(tmp_path)}
        assert guard._guarded_event(kernel.normalize_hook_input(raw), "grok") != 0
        assert guard._guarded_event(raw, "grok") != 0
    for allowed in ("web_search", "web_fetch"):
        raw = {"hook_event_name": "PreToolUse", "session_id": "sess-scout", "subagentType": "chaos-engine-scout", "toolName": allowed, "toolInput": {"query": "x"}, "cwd": str(tmp_path)}
        assert guard._guarded_event(kernel.normalize_hook_input(raw), "grok") == 0
