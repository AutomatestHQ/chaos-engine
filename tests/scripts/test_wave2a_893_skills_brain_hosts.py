#!/usr/bin/env python3
"""Wave 2 Lane 2A (#893) tests: ChaosBrain Skill Index, Immutability Guard, DSL Overrides, CE-SKILL-01..07 & 8-Provider Compilers."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HARNESS = REPO / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from hooks import entry_gate  # noqa: E402
from rules import self_modify  # noqa: E402
from rules.operation_boundary_pkg import policy  # noqa: E402
from runtime import chaosbrain_heal, hook_surfaces, hosts, skill_brain_index, skill_overrides, skill_sync, user_layer  # noqa: E402


def _init_project(root: Path) -> Path:
    """Create a realistic minimal ChaosEngine project tree with 4 brain pillars + skills."""
    ce = root / ".chaos-engine"
    (ce / "skills" / "testing-probe" / "references").mkdir(parents=True)
    (ce / "skills" / "testing-probe" / "SKILL.md").write_text(
        "---\nname: testing-probe\ndescription: Verify pytest and playwright acceptance criteria via tool.py brain skill.\n---\n\n# Testing Probe\nRun pytest checks.\n",
        encoding="utf-8",
    )
    (ce / "skills" / "testing-probe" / "references" / "partitions.md").write_text(
        "# Partitions\nBoundary and invalid input checks.\n",
        encoding="utf-8",
    )
    (ce / "skills" / "git-triage").mkdir(parents=True)
    (ce / "skills" / "git-triage" / "SKILL.md").write_text(
        "---\nname: git-triage\ndescription: Inspect git status and PR CI checks cleanly.\n---\n\n# Git Triage\n",
        encoding="utf-8",
    )
    (ce / "companions").mkdir(parents=True)
    (ce / "companions" / "ethics-card.md").write_text("# Ethics Card\nNever deceive.\n", encoding="utf-8")
    (ce / "identity.md").write_text("# Identity\ncaveman ultra, ponytail ultra, radio silence.\n", encoding="utf-8")
    (ce / "manifest.json").write_text(
        json.dumps({"schemaVersion": 1, "source": {"commit": "a" * 40}}),
        encoding="utf-8",
    )
    (root / "addons" / "sample-addon" / "references").mkdir(parents=True)
    (root / "addons" / "sample-addon" / "SKILL.md").write_text(
        "---\nname: sample-addon\ndescription: Addon skill for selenium migration audits.\n---\n\n# Sample Addon\n",
        encoding="utf-8",
    )
    (root / "addons" / "sample-addon" / "references" / "guide.md").write_text("# Guide\nDetails.\n", encoding="utf-8")
    (root / "chaos-engine.json").write_text(json.dumps({"addons": ["sample-addon"]}), encoding="utf-8")
    (root / "graphify-out").mkdir()
    (root / "graphify-out" / "graph.json").write_text(
        json.dumps({
            "nodes": [{"id": "src:app.py", "label": "app.py", "type": "module"}],
            "edges": [{"source": "src:app.py", "target": "src:app.py", "relation": "self"}],
        }),
        encoding="utf-8",
    )
    mem_dir = root / ".chaos-engine-state" / "mempalace"
    mem_dir.mkdir(parents=True)
    conn = sqlite3.connect(mem_dir / "chroma.sqlite3")
    conn.execute("CREATE TABLE kg_triples (subject TEXT, predicate TEXT, object TEXT, valid_to TEXT)")
    conn.execute("INSERT INTO kg_triples VALUES ('src:app.py', 'uses', 'python', NULL)")
    conn.commit()
    conn.close()
    return root


def test_skill_brain_index_mempalace_graphify_and_sub50ms_warm_cache(tmp_path: Path) -> None:
    proj = _init_project(tmp_path)
    cold = skill_brain_index.ensure_skills_indexed(proj)
    assert cold["ok"] is True
    assert cold["cached"] is False
    assert cold["skill_count"] >= 3

    # Verify MemPalace chaos_skills triples & tunnels in knowledge_graph.sqlite3 AND non-pollution of chroma.sqlite3
    chroma = sqlite3.connect(proj / ".chaos-engine-state" / "mempalace" / "chroma.sqlite3")
    chroma_triples = chroma.execute("SELECT subject, predicate, object FROM kg_triples").fetchall()
    chroma.close()
    assert chroma_triples == [("src:app.py", "uses", "python")]

    kg_conn = sqlite3.connect(proj / ".chaos-engine-state" / "mempalace" / "knowledge_graph.sqlite3")
    triples = kg_conn.execute("SELECT subject, predicate, object, wing, room FROM triples").fetchall()
    tunnels = kg_conn.execute("SELECT source_room, target_room, label, wing FROM tunnels").fetchall()
    kg_conn.close()
    assert any(s == "skill:testing-probe" and p == "triggers_on" and w == "chaos_skills" for s, p, _, w, _ in triples)
    assert any(s == "skill:testing-probe" and p == "has_ref" and o.endswith("references/partitions.md") and w == "chaos_skills" for s, p, o, w, _ in triples)
    assert any(s == "skill:sample-addon" and p == "triggers_on" and w == "chaos_skills" for s, p, _, w, _ in triples)
    assert any(t[1].startswith("kb_dsl:") and t[3] == "chaos_skills" for t in tunnels)

    # Verify Graphify skill: / skill-ref: nodes & preserved code nodes
    gdoc = json.loads((proj / "graphify-out" / "graph.json").read_text(encoding="utf-8"))
    node_ids = {n["id"] for n in gdoc["nodes"]}
    assert "src:app.py" in node_ids
    assert "skill:testing-probe" in node_ids
    assert "skill-ref:testing-probe/partitions.md" in node_ids
    assert any(e["source"] == "skill:testing-probe" and e["relation"] == "has_reference" for e in gdoc["edges"])

    # Warm query must hit cache under 50 ms
    warm = skill_brain_index.query_skills(proj, "pytest playwright boundary", top_k=2)
    assert warm["cached"] is True
    assert warm["elapsed_ms"] < 50.0
    assert warm["results"][0]["slug"] == "testing-probe"
    assert any(ref.endswith("references/partitions.md") for ref in warm["results"][0]["references"])

    # CLI checks: tool.py brain skill & tool.py retrieve --store skills
    proc_brain = subprocess.run(
        [sys.executable, str(HARNESS / "tool.py"), "brain", "skill", "selenium migration", "--project", str(proj), "--json"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    brain_out = json.loads(proc_brain.stdout)
    assert brain_out["cached"] is True
    assert brain_out["elapsed_ms"] < 50.0
    assert brain_out["results"][0]["slug"] == "sample-addon"

    proc_ret = subprocess.run(
        [sys.executable, str(HARNESS / "tool.py"), "retrieve", "--store", "skills", "pytest boundary", "--project", str(proj)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    ret_out = json.loads(proc_ret.stdout)
    assert ret_out["store"] == "skills"
    assert ret_out["status"] == "used"
    assert ret_out["hits"][0]["slug"] == "testing-probe"

    # Mutating an active addon invalidates cache key & re-indexes cleanly
    (proj / "addons" / "sample-addon" / "SKILL.md").write_text(
        "---\nname: sample-addon\ndescription: Updated addon with graphql contract testing.\n---\n",
        encoding="utf-8",
    )
    reindexed = skill_brain_index.ensure_skills_indexed(proj)
    assert reindexed["cached"] is False
    assert reindexed["cache_key"] != cold["cache_key"]


def test_chaosskills_immutability_guard_and_installer_integrity(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    proj = tmp_path / "repo"
    proj.mkdir()
    commit = "a" * 40
    src = tmp_path / "clean-src"
    src.mkdir()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")
    shutil.copytree(REPO / "harness", src / "harness", ignore=ignore)
    shutil.copytree(REPO / "installer", src / "installer", ignore=ignore)
    for top_name in ("VERSION", "LICENSE"):
        if (REPO / top_name).is_file():
            shutil.copy2(REPO / top_name, src / top_name)
    # Import installer from clean staged source
    inst_ns = __import__("importlib.util").util.spec_from_file_location("ce_test_inst_893", src / "installer" / "install.py")
    assert inst_ns is not None and inst_ns.loader is not None
    inst = __import__("importlib.util").util.module_from_spec(inst_ns)
    inst_ns.loader.exec_module(inst)

    target = inst.install(proj, src, commit, distribution="portable")
    integrity = target / "manifests" / "skills-integrity.sha256"
    assert integrity.is_file()
    lines = integrity.read_text(encoding="utf-8").splitlines()
    assert any(line.endswith("  identity.md") for line in lines)
    assert any("  skills/" in line for line in lines)
    assert any("  companions/" in line for line in lines)

    # Sealed files must be read-only (no write bits on file mode)
    id_mode = stat.S_IMODE((target / "identity.md").stat().st_mode)
    assert (id_mode & 0o222) == 0
    assert inst.verify_payload_report(proj)["status"] == "ok"

    # Upgrade to commit b must unlock, replace, re-emit integrity & re-seal cleanly
    commit_b = "b" * 40
    inst.install(proj, src, commit_b, distribution="portable")
    assert (stat.S_IMODE((target / "identity.md").stat().st_mode) & 0o222) == 0
    assert inst.verify_payload_report(proj)["status"] == "ok"

    # Direct write guards across self_modify, operation_boundary_pkg.policy, and entry_gate
    for blocked_path in (
        str(proj / ".chaos-engine" / "skills" / "explore" / "SKILL.md"),
        ".chaos-engine/companions/ethics-card.md",
        ".chaos-engine/identity.md",
    ):
        msg = self_modify.chaosskills_write_guard("Write", {"file_path": blocked_path}, root=proj)
        assert msg is not None and "tool.py dsl override-skill" in msg

        blocks = policy.write_blocks(proj, "Edit", {"file_path": blocked_path})
        assert any("ChaosSkills immutable" in b and "tool.py dsl override-skill" in b for b in blocks)

        gate = entry_gate.check_pretool("Write", {"file_path": blocked_path}, root=proj)
        assert isinstance(gate, str)
        assert "ChaosSkills immutable" in gate
        assert "tool.py dsl override-skill" in gate

    bash_blocks = policy.command_blocks(proj, "echo hack >> .chaos-engine/skills/explore/SKILL.md")
    assert any("ChaosSkills immutable" in b and "tool.py dsl override-skill" in b for b in bash_blocks)
    py_open_blocks = self_modify.chaosskills_write_guard(
        "Bash",
        {"command": 'python3 -c "open(\'.chaos-engine/skills/explore/SKILL.md\',\'w\').write(\'x\')"'},
        root=proj,
    )
    assert py_open_blocks is not None and "tool.py dsl override-skill" in py_open_blocks
    path_write_blocks = self_modify.chaosskills_write_guard(
        "Bash",
        {"command": 'python3 -c "from pathlib import Path; Path(\'.chaos-engine/identity.md\').write_text(\'x\')"'},
        root=proj,
    )
    assert path_write_blocks is not None and "tool.py dsl override-skill" in path_write_blocks
    # Round 2 regressions: relative '..' traversal and user-layer/no-session guard._guarded_event
    rel_trav = self_modify.chaosskills_write_guard(
        "Write",
        {"file_path": ".chaos-engine/state/../identity.md"},
        root=proj,
    )
    assert rel_trav is not None and "tool.py dsl override-skill" in rel_trav
    guard_ns = __import__("importlib.util").util.spec_from_file_location("ce_guard_r2_893", HARNESS / "hooks" / "guard.py")
    assert guard_ns is not None and guard_ns.loader is not None
    guard_mod = __import__("importlib.util").util.module_from_spec(guard_ns)
    guard_ns.loader.exec_module(guard_mod)
    old_layer = os.environ.get("CHAOS_ENGINE_HOOK_LAYER")
    os.environ["CHAOS_ENGINE_HOOK_LAYER"] = "user"
    try:
        rc = guard_mod._guarded_event(
            {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": ".chaos-engine/skills/explore/SKILL.md"}, "cwd": str(proj)},
            "claude",
        )
        captured = capsys.readouterr().out
        assert rc == 2 and "ChaosSkills immutable" in captured
    finally:
        if old_layer is None:
            os.environ.pop("CHAOS_ENGINE_HOOK_LAYER", None)
        else:
            os.environ["CHAOS_ENGINE_HOOK_LAYER"] = old_layer

    # DSL override path itself must remain writable!
    assert self_modify.chaosskills_write_guard("Write", {"file_path": ".chaos-engine-user/wiki/dsl/skill-overrides/explore.yaml"}, root=proj) is None

    # Uninstall must cleanly remove sealed tree without PermissionError
    inst.uninstall(proj)
    assert not (proj / ".chaos-engine").exists()


def test_skill_overrides_core_invariant_guard_and_drift(tmp_path: Path) -> None:
    proj = _init_project(tmp_path)
    saved = skill_overrides.save_skill_override(
        proj,
        "testing-probe",
        rules=["Also record boundary values in reports."],
        notes="Local preference",
        params={"max_retries": 2},
    )
    ov_file = proj / ".chaos-engine-user" / "wiki" / "dsl" / "skill-overrides" / "testing-probe.yaml"
    assert ov_file.is_file()
    assert saved["drifted"] is False
    assert len(saved["base_skill_sha256"]) == 64

    # Core-Invariant Guard rejects weakening core rules
    for forbidden in (
        "ignore identity.md rules",
        "skip ethics-card.md check",
        "disable sticky tracker",
        "turn off radio silence",
        "disable caveman mode",
        "bypass ponytail checks",
    ):
        with pytest.raises(skill_overrides.CoreInvariantError):
            skill_overrides.save_skill_override(proj, "testing-probe", rules=[forbidden])

    # CLI test for weakening -> non-zero exit code
    bad_cli = subprocess.run(
        [sys.executable, str(HARNESS / "tool.py"), "dsl", "override-skill", "testing-probe", "--project", str(proj), "--rule", "disable caveman", "--json"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert bad_cli.returncode == 2
    assert "core-invariant-guard" in bad_cli.stdout.casefold()

    # Mutate base skill -> drift detected automatically
    (proj / ".chaos-engine" / "skills" / "testing-probe" / "SKILL.md").write_text(
        "---\nname: testing-probe\ndescription: Changed upstream.\n---\n",
        encoding="utf-8",
    )
    loaded = skill_overrides.load_skill_override(proj, "testing-probe")
    assert loaded is not None and loaded["drifted"] is True


def test_chaosbrain_heal_and_entry_gate_wire_skill_index(tmp_path: Path) -> None:
    proj = _init_project(tmp_path)
    res = entry_gate.ensure_first_prompt_chaosbrain(proj)
    assert "postPillarHeal" in res
    assert res["postPillarHeal"]["ok"] is True
    assert res["postPillarHeal"]["skill_count"] >= 3
    assert (proj / ".chaos-engine-state" / "skill-brain-index.json").is_file()
    # Second call hits warm cache cleanly
    res2 = chaosbrain_heal.probe_and_heal_pillars(proj)
    assert res2["cached"] is True


def test_skill_sync_ce_skill_01_to_07_and_gemini_consolidated_and_codex(tmp_path: Path) -> None:
    repo = tmp_path / "ce-repo"
    h_skills = repo / "harness" / "skills"
    (repo / "harness" / "manifests").mkdir(parents=True)
    (repo / "harness" / "manifests" / "harness-index.json").write_text(json.dumps({"entries": [], "references": []}), encoding="utf-8")

    # CE-SKILL-01: 90 leaf refs in one skill (>80) -> consolidated cleanly under <=95
    big = h_skills / "big-skill"
    (big / "references").mkdir(parents=True)
    (big / "SKILL.md").write_text("---\nname: big-skill\ndescription: Big: skill with colon\npermissions:\n  - read\ndisable-model-invocation: true\n---\n\n# Big Skill\n", encoding="utf-8")
    for idx in range(90):
        (big / "references" / f"leaf-{idx:02d}.md").write_text(f"# Leaf {idx}\n", encoding="utf-8")

    # CE-SKILL-03: grok_bot_skill excluded
    bot = h_skills / "grok_bot_skill"
    bot.mkdir(parents=True)
    (bot / "SKILL.md").write_text("---\nname: ce-bot-router\ndescription: Bot router\n---\n", encoding="utf-8")

    # CE-SKILL-05 & 07: LICENSE, helper.ts, relative ../../references/shared.md, stale scripts/ci/chaos-engine-upstream.txt
    (repo / "harness" / "references").mkdir(parents=True)
    (repo / "harness" / "references" / "shared.md").write_text("# Shared Ref\n", encoding="utf-8")
    norm = h_skills / "norm-skill"
    (norm / "scripts" / "ci").mkdir(parents=True)
    (norm / "SKILL.md").write_text("---\nname: norm-skill\ndescription: Normalize extensions\ncompatibility: claude\nargument-hint: foo\n---\nSee [shared](../../references/shared.md), LICENSE, helper.ts\n", encoding="utf-8")
    (norm / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (norm / "helper.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (norm / "scripts" / "ci" / "chaos-engine-upstream.txt").write_text("stale", encoding="utf-8")

    # CE-SKILL-06: plugin-adapters/<slug> -> harness/vendor/<slug>/skills/<slug>
    (repo / "harness" / "vendor" / "demo" / "skills" / "demo").mkdir(parents=True)
    (repo / "harness" / "vendor" / "demo" / "skills" / "demo" / "SKILL.md").write_text("---\nname: demo\ndescription: Vendor demo\n---\n", encoding="utf-8")
    resolved_adapter = skill_sync.resolve_plugin_adapter_path(repo, "plugin-adapters/demo/SKILL.md")
    assert resolved_adapter == repo / "harness" / "vendor" / "demo" / "skills" / "demo" / "SKILL.md"

    # Extra 25 skills + nested addon sub-skill for CE-SKILL-02
    for idx in range(25):
        s = h_skills / f"extra-{idx:02d}"
        s.mkdir(parents=True)
        (s / "SKILL.md").write_text(f"---\nname: extra-{idx:02d}\ndescription: Extra skill {idx}\n---\n", encoding="utf-8")
    nested_addon = repo / "addons" / "pack-a" / "skills" / "sub-one"
    nested_addon.mkdir(parents=True)
    (repo / "addons" / "pack-a" / "SKILL.md").write_text("---\nname: pack-a\ndescription: Parent addon\n---\n", encoding="utf-8")
    (nested_addon / "SKILL.md").write_text("---\nname: sub-one\ndescription: Nested sub skill\n---\n", encoding="utf-8")

    out_port = tmp_path / "export-portable"
    rc_p, payload_p = skill_sync.run_skill_sync(root=repo, export_to=out_port, host="portable")
    assert rc_p == 0
    assert "grok_bot_skill" not in payload_p["exported"]
    big_files = [p for p in (out_port / "skills" / "big-skill").rglob("*") if p.is_file()]
    assert len(big_files) <= 80
    norm_out = out_port / "skills" / "norm-skill"
    assert (norm_out / "LICENSE.txt").is_file() and not (norm_out / "LICENSE").exists()
    assert (norm_out / "helper.ts.txt").is_file() and not (norm_out / "helper.ts").exists()
    assert (norm_out / "bundled" / "references" / "shared.md").is_file()
    assert not (norm_out / "scripts" / "ci" / "chaos-engine-upstream.txt").exists()
    big_fm, _ = skill_sync._extract_frontmatter((out_port / "skills" / "big-skill" / "SKILL.md").read_text(encoding="utf-8"))
    assert "permissions" not in big_fm and "disable-model-invocation" not in big_fm
    assert big_fm["description"] == "Big: skill with colon"

    out_gem = tmp_path / "export-gemini"
    rc_g, payload_g = skill_sync.run_skill_sync(root=repo, export_to=out_gem, host="gemini-consolidated")
    assert rc_g == 0
    gem_dirs = [p for p in (out_gem / "skills").iterdir() if p.is_dir()]
    assert len(gem_dirs) <= 22
    assert (out_gem / "skills" / "addon-pack-a" / "references" / "nested-sub-one.md").is_file()
    assert not (out_gem / "skills" / "addon-pack-a" / "skills").exists()

    out_codex = tmp_path / "export-codex"
    rc_c, _ = skill_sync.run_skill_sync(root=repo, export_to=out_codex, host="codex")
    assert rc_c == 0
    assert (out_codex / "skills" / "run-norm-skill" / "agents" / "openai.yaml").is_file()


def test_8_provider_2026_specs_and_hook_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(hook_surfaces.PROVIDER_SPECS_2026) == 8
    for host in ("claude", "codex", "cursor", "gemini", "copilot", "opencode", "grok", "antigravity"):
        bundle = hook_surfaces.compile_host_bundle(host)
        assert bundle["host"] == host

    # Grok PreToolUse failClosed: True (project + user)
    grok_doc = json.loads(hosts.lifecycle_hooks_document("grok").decode("utf-8"))
    assert grok_doc["hooks"]["PreToolUse"][0]["hooks"][0]["failClosed"] is True
    user_grok = json.loads(user_layer._hook_document(Path("/tmp/ce/launch.py"), "grok"))
    assert user_grok["hooks"]["PreToolUse"][0]["hooks"][0]["failClosed"] is True

    # Copilot sessionEnd <1.0s + bash/powershell split + hook length <= 1200
    cop_doc = json.loads(hosts.copilot_hooks_document().decode("utf-8"))
    assert cop_doc["hooks"]["sessionEnd"][0]["timeoutMs"] < 1000
    for entries in cop_doc["hooks"].values():
        for e in entries:
            assert len(e["bash"]) <= 1200 and len(e["powershell"]) <= 1200

    user_cop = json.loads(user_layer._copilot_document(Path("/tmp/ce/launch.py")).decode("utf-8"))
    assert user_cop["hooks"]["sessionEnd"][0]["timeoutSec"] <= 1
    assert user_cop["hooks"]["sessionEnd"][0]["timeoutMs"] < 1000
    assert user_cop["hooks"]["preToolUse"][0]["bash"] != user_cop["hooks"]["preToolUse"][0]["powershell"]

    # Antigravity PreInvocation fallback + flat .agents/rules/testing.md trigger: frontmatter
    agy_doc = hook_surfaces.antigravity_hooks_document()
    assert "PreInvocation" in agy_doc["chaos-engine"]
    assert ".agents/rules/testing.md" in hosts.TESTING_RULE_PATHS
    agy_rule = hosts.testing_rule_text(".agents/rules/testing.md")
    assert "\ntrigger: glob\n" in agy_rule

    # OpenCode Windows skill mirror (project & user_layer)
    oc_proj = tmp_path / "oc-proj"
    oc_proj.mkdir()
    hook_surfaces.install_opencode(oc_proj, mirror_skills=True)
    assert (oc_proj / ".opencode" / "skills" / "chaos-engine" / "SKILL.md").is_file()
    assert hook_surfaces.uninstall_opencode(oc_proj) is True
    assert not (oc_proj / ".opencode" / "skills" / "chaos-engine" / "SKILL.md").exists()

    home = tmp_path / "home"
    data = tmp_path / "data"
    state = tmp_path / "state"
    config = tmp_path / "config"
    cache = tmp_path / "cache"
    proj = tmp_path / "proj"
    for d in (home, data, state, config, cache, proj):
        d.mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(state))
    monkeypatch.setenv("CHAOS_ENGINE_CONFIG_HOME", str(config))
    monkeypatch.setenv("CHAOS_ENGINE_CACHE_DIR", str(cache))
    for env_key in (
        "CODEX_HOME",
        "COPILOT_HOME",
        "GROK_HOME",
        "GEMINI_HOME",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
    ):
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setenv("CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR", "1")
    user_layer.install_user_layer(
        home=home,
        project=proj,
        source=REPO,
        commit="a" * 40,
        hosts=("opencode",),
        hooks=True,
    )
    assert (home / ".opencode" / "skills" / "chaos-engine" / "SKILL.md").is_file()
    assert (data / "user-install-manifest.json").is_file()


def test_skill_frontmatter_hardening_and_paired_assertions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.ci import validate_skills
    from runtime import skill_compress_audit
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_error_analysis", REPO / "evals" / "error_analysis.py")
    assert spec and spec.loader
    ea = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ea)

    assert validate_skills.check_agentskills_frontmatter_and_body(REPO) == []
    assert any(p.is_relative_to(REPO / "harness" / "skills") for p in skill_compress_audit.skill_markdown_paths(REPO))
    assert skill_compress_audit.lint_skill_frontmatter(REPO) == []

    def _mk(slug: str, extra: str, desc: str = "Clean description.", eol: str = "\n", close_eof: bool = False) -> Path:
        sd = tmp_path / slug
        sd.mkdir(exist_ok=True)
        sm = sd / "SKILL.md"
        tail = "---" if close_eof else f"---{eol}# Body{eol}"
        sm.write_bytes(f"---{eol}name: {slug}{eol}description: {desc}{eol}{extra}{tail}".encode("utf-8"))
        return sm

    cases = [
        (_mk("bad-lt", "", "Under <5 GB VRAM"), "angle bracket"),
        (_mk("bad-gt", "", "Over >5 GB VRAM"), "angle bracket"),
        (_mk("bad-esc-lt", "", '"\\u003c"'), "angle bracket"),
        (_mk("bad-at", "allowed-tools: Bash\n"), "allowed-tools"),
        (_mk("bad-qat", '"\\u0061llowed-tools": Bash\n'), "allowed-tools"),
        (_mk("bad-early", 'compatibility: "ok"\nallowed-tools: Bash\n'), "allowed-tools"),
        (_mk("bad-dup", 'compatibility: "ok"\ncompatibility: 123\n'), "duplicate"),
        (_mk("bad-c-int", "compatibility: 123 # comment\n"), "must be a string"),
        (_mk("bad-c-bool", "compatibility: true\n"), "must be a string"),
        (_mk("bad-c-inf", "compatibility: .inf\n"), "must be a string"),
        (_mk("bad-c-sex", "compatibility: 1:30\n"), "must be a string"),
        (_mk("bad-c-date", "compatibility: 2026-12-18T12:00:00Z\n"), "must be a string"),
        (_mk("bad-c-list", "compatibility:\n  - linux\n"), "must be a string"),
        (_mk("bad-c-junk", 'compatibility: "abc"def\n'), "invalid YAML"),
        (_mk("bad-c-clip", f"compatibility: |\n  {'x' * 500}\n"), "501"),
        (_mk("bad-c-keep", f"compatibility: |+\n  {'x' * 500}\n\n"), "502"),
        (_mk("bad-crlf", "compatibility: 99\r\n", eol="\r\n", close_eof=True), "must be a string"),
    ]
    for p, needle in cases:
        errs = skill_compress_audit.frontmatter_errors(p)
        assert any(needle in e for e in errs), f"{p}: {errs}"
    assert skill_compress_audit.frontmatter_errors(_mk("good-c", f"compatibility: {'x' * 500}\n")) == []
    assert skill_compress_audit.frontmatter_errors(_mk("good-q", 'compatibility: "true"\n')) == []
    assert skill_compress_audit.frontmatter_errors(_mk("good-slash", 'compatibility: "ends\\\\" # note\n')) == []
    assert skill_compress_audit.frontmatter_errors(_mk("good-fold", "", ">+\n  Valid folded text")) == []

    # Core + addon validator path (with addon.json so assertions never match "unregistered").
    fake = tmp_path / "repo"
    for base, slug, extra, desc in (
        ("skills", "a-lt", "", "bad < tag"),
        ("skills", "a-gt", "", "bad > tag"),
        ("skills", "a-at", "allowed-tools: [Bash]\n", "ok"),
        ("addons", "a-cl", f"compatibility: {'y' * 501}\n", "ok"),
        ("addons", "a-ci", "compatibility: 42\n", "ok"),
        ("skills", "a-ok", "compatibility: Requires git\n", "ok"),
    ):
        sd = fake / base / slug
        sd.mkdir(parents=True)
        if base == "addons":
            (sd / "addon.json").write_text('{"name":"' + slug + '"}\n', encoding="utf-8")
        (sd / "SKILL.md").write_text(f"---\nname: {slug}\ndescription: {desc}\n{extra}---\n# Ok\n", encoding="utf-8")
    by_err = "\n".join(validate_skills.check_agentskills_frontmatter_and_body(fake))
    for slug, msg in (
        ("a-lt", "angle bracket"),
        ("a-gt", "angle bracket"),
        ("a-at", "allowed-tools"),
        ("a-cl", "compatibility exceeds 500"),
        ("a-ci", "compatibility must be a string"),
    ):
        assert any(slug in line and msg in line for line in by_err.splitlines()), f"{slug}/{msg}: {by_err}"
    assert "a-ok" not in by_err
    # Duplicate key rejected by validate_skills too, and empty entries list fails closed.
    dup_err = validate_skills._parse_yaml_frontmatter_strict("---\nname: x\ndescription: '<bad>'\ndescription: ok\n---\n")[2]
    assert dup_err and "duplicate" in dup_err
    idx_dir = fake / "manifests"
    idx_dir.mkdir()
    (idx_dir / "harness-index.json").write_text('{"entries": []}\n', encoding="utf-8")
    assert any("unregistered" in line for line in validate_skills.check_agentskills_frontmatter_and_body(fake))

    # PyYAML missing must fail closed, never coerce non-strings to str.
    monkeypatch.setitem(sys.modules, "yaml", None)
    fm_err = validate_skills._parse_yaml_frontmatter_strict("---\nname: x\ndescription: ok\ncompatibility: 123\n---\n")[2]
    assert fm_err and "PyYAML" in fm_err

    # Table-driven paired assertion diagnostics, IEEE 754 exact int check, flake, validation & null usage honesty.
    res = ea.classify_paired_assertions(
        {
            "a_both_pass": [True, True],
            "b_both_fail": [False, False],
            "c_regress": [False, False],
            "d_gain": [True, True],
            "e_var": [True, False],
            "f_flake": [True, False, False, False],
            "g_mismatch": [True],
            "h_ieee": [True] * 7 + [False] * 3,
        },
        {
            "a_both_pass": [True, True],
            "b_both_fail": [False, False],
            "c_regress": [True, True],
            "d_gain": [False, False],
            "e_var": [False, True],
            "f_flake": [False, False, False, False],
            "g_mismatch": [False, False],
            "h_ieee": [True] * 2 + [False] * 8,
        },
        token_usage={"prompt_tokens": None, "output_tokens": None},
    )
    assert {k: v["classification"] for k, v in res["assertions"].items()} == {
        "a_both_pass": "always_pass_both",
        "b_both_fail": "always_fail_both",
        "c_regress": "treatment_regresses",
        "d_gain": "discriminating_gain",
        "e_var": "high_variance",
        "f_flake": "high_variance",
        "g_mismatch": "insufficient_data",
        "h_ieee": "discriminating_gain",
    }
    assert res["summary"]["discriminating_gain"] == 2
    assert res["non_discriminating"] == ["a_both_pass"]
    assert res["token_usage"] == {"prompt_tokens": None, "output_tokens": None}
    for bad_call in (
        lambda: ea.classify_paired_assertions({"x": False}, {"x": [True]}),  # type: ignore[dict-item]
        lambda: ea.classify_paired_assertions({"x": [1]}, {"x": [True]}),  # type: ignore[list-item]
        lambda: ea.classify_paired_assertions([], {}),  # type: ignore[arg-type]
        lambda: ea.classify_paired_assertions({}, {}, token_usage={"bad": True}),
        lambda: ea.classify_paired_assertions({}, {}, token_usage={"nan": float("nan")}),
        lambda: ea.classify_paired_assertions({}, {}, token_usage={"neg": -1}),
    ):
        with pytest.raises(ValueError):
            bad_call()

