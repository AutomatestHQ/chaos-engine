"""Host parity #5698: one router, catalog, CLI-over-MCP, project-mode, hooks."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import vendor_root, hooks_root, manifest_path, runtime_root, skills_root, references_root  # noqa: E402
from runtime import harness_index  # noqa: E402

def _module_text(path: Path) -> str:
    parts = path.parent / f"{path.stem}_parts"
    chunks = [path.read_text(encoding="utf-8")]
    if parts.is_dir():
        chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
    return "".join(chunks)


import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))  # noqa: E402,E702 - self-locating under python3 -I (#7197)
from tests.scripts.overlay_in_temp import lazy_session_overlay  # noqa: E402

OVERLAY = lazy_session_overlay(ROOT)
CANONICAL = skills_root(ROOT) / "chaos-engine/SKILL.md"
# #6217: the lean router (#6176/#6177) moved the catalog and companion rules out
# of SKILL.md into the generated catalog and the router contract.
CATALOG = references_root(ROOT) / "catalog.md"
ROUTER_CONTRACT = references_root(ROOT) / "router-contract.md"
HOOK_MAP = references_root(ROOT) / "hook-trigger-map.md"
ROLES = references_root(ROOT) / "roles.md"
SKILLS_ROOT = skills_root(ROOT)
VENDOR_SKILLS = (vendor_root(ROOT) / "caveman/skills/caveman", vendor_root(ROOT) / "ponytail/skills/ponytail", )

# Contract markers that must not be copied into thin adapters.
CONTRACT_MARKERS = ("## Iron laws", "### Ethical conduct", "EC1: Tell the truth", "## Operating contract", )


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    if spec.loader is None:
        raise ImportError(f"unable to load {path}")
    spec.loader.exec_module(module)
    return module



def catalog_rows(skill_text: str) -> dict[str, dict[str, str]]:
    """Parse `| name | kind | family | path | description |` rows from render_brain_catalog."""
    rows: dict[str, dict[str, str]] = {}
    for line in skill_text.splitlines():
        if not line.startswith("|"):
            continue
        if re.match(r"^\|\s*name\s*\|", line, re.I) or line.startswith("| ---"):
            continue
        parts = [part.strip() for part in line.strip().strip("|").split("|")]
        if len(parts) < 5:
            continue
        name, _kind, _family, path, description = parts[0], parts[1], parts[2], parts[3].strip("`"), parts[4]
        if name.casefold() in {"name", "----", ""}:
            continue
        rows[name] = {"description": description, "path": path}
    return rows


class HostParity5698Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = load(runtime_root(ROOT) / "mcp_policy.py", "ce_mcp_policy_5698")
        cls.hosts = load(runtime_root(ROOT) / "hosts.py", "ce_hosts_5698")
        cls.kernel = load(hooks_root(ROOT) / "kernel.py", "ce_kernel_5698")
        cls.skill = CANONICAL.read_text(encoding="utf-8")
        cls.index = json.loads(manifest_path(ROOT, "harness-index.json").read_text(encoding="utf-8"))
        cls.catalog = harness_index.render_brain_catalog(cls.index)
        cls.hooks_doc = (references_root(ROOT) / "lifecycle-hooks.md").read_text(encoding="utf-8")

    def test_router_catalog_lists_every_skill_and_role(self):
        self.assertIn("chaos-engine tool brain catalog", self.skill)
        rows = catalog_rows(self.catalog)
        skill_dirs = sorted(path.parent.name for path in SKILLS_ROOT.glob("*/SKILL.md"))
        for name in skill_dirs:
            self.assertIn(name, rows, f"skill directory missing from catalog: {name}")
            self.assertTrue(rows[name]["description"], name)
            self.assertLessEqual(len(rows[name]["description"]), 200, f"catalog description too long for host listing caps: {name}", )
            self.assertIn("skills/", rows[name]["path"])
        for vendor in VENDOR_SKILLS:
            name = vendor.name
            self.assertIn(name, rows, f"companion skill missing from catalog: {name}")
        role_headings = re.findall(r"(?m)^##\s+(.+)$", ROLES.read_text(encoding="utf-8"))
        for heading in role_headings:
            slug = re.sub(r"[^a-z0-9]+", "-", heading.strip().casefold()).strip("-")
            self.assertTrue(any(slug in key.casefold() or heading.casefold() in key.casefold() for key in rows), f"role missing from catalog: {heading}", )

    def test_companions_are_cataloged_not_body_loaded_by_default(self):
        lowered = (self.skill + "\n" + self.hooks_doc).casefold()
        self.assertNotIn("load both companion skills at the start of every task", lowered)
        self.assertIn("do not load companion skill bodies by default", lowered)
        rows = catalog_rows(self.catalog)
        self.assertIn("caveman", rows)
        self.assertIn("ponytail", rows)

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_host_adapters_and_roles_have_no_second_contract_copy.

    def test_role_adapters_load_canonical_router_not_agents_pointer(self):
        # #6217: role adapters load the canonical delegate card (#6176), which
        # links the router contract, never the `.agents` pointer.
        for path in sorted((OVERLAY / ".claude/agents").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            self.assertIn("chaos-engine/references/delegate-card.md", text)
            self.assertNotIn(".agents/skills/chaos-engine/SKILL.md", text)
        for path in sorted((OVERLAY / ".codex/agents").glob("*.toml")):
            text = path.read_text(encoding="utf-8")
            self.assertIn("chaos-engine/references/delegate-card.md", text)
            self.assertNotIn(".agents/skills/chaos-engine/SKILL.md", text)
            self.assertNotIn(".agents/skills/chaos-engine/SKILL.md", text)

    def test_agents_skill_pointer_cannot_drift_from_canonical(self):
        pointer = (OVERLAY / ".agents/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("chaos-engine/skills/chaos-engine/SKILL.md", pointer)
        self.assertNotIn("## Iron laws", pointer)
        # desired_content must regenerate the same class of pointer, never preserve foreign bodies
        source = _module_text(runtime_root(ROOT) / "hosts.py")
        self.assertNotIn('before.get(".agents/skills/chaos-engine/SKILL.md")', source, )

    def test_cli_owned_graphify_mcp_is_refused_github_mcp_is_left_in_place(self):
        for server in ("github", "github-gh", "github_gh"):
            with self.subTest(server=server):
                self.assertIsNone(self.policy.cli_owned_conflict_error([server]))
        error = self.policy.cli_owned_conflict_error(["graphify"])
        self.assertIsNotNone(error)
        self.assertIn("Prefer gh for GitHub", error)
        self.assertIsNone(self.policy.cli_owned_conflict_error(["maven-tools-mcp"]))
        self.assertIn("when gh auth status succeeds", self.policy.HEAL_PROMPT)
        self.assertIn("leave existing GitHub MCP", self.policy.HEAL_PROMPT)
        self.assertIn("CLI over MCP when both exist", self.policy.HEAL_PROMPT)
        self.assertIn("Default MCP catalog never includes GitHub MCP", self.policy.HEAL_PROMPT)

    def test_existing_github_mcp_in_project_overlay_does_not_conflict(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"github": {"command": "npx"}, "maven-tools-mcp": {"command": "java"}}}), encoding="utf-8", )
            ids = self.policy.collect_server_ids(project, home=project / "home")
            self.assertIsNone(self.policy.cli_owned_conflict_error(ids))
            self.assertIsNone(self.policy.project_mcp_policy_error(project))

    def test_default_owned_servers_never_include_github_mcp(self):
        servers = self.hosts.owned_servers()
        for name in servers:
            self.assertFalse(self.policy.is_github_mcp_id(name), name)
        before = json.dumps({"mcpServers": {"github": {"command": "npx"}, "keep-me": {"command": "echo"}}}).encode()
        after = json.loads(self.hosts.json_content(before, with_mcp=True).decode("utf-8"))
        self.assertEqual({"command": "npx"}, after["mcpServers"]["github"])
        self.assertIn("chaosengine-memory", after["mcpServers"])
        default = json.loads(self.hosts.json_content(before).decode("utf-8"))
        self.assertEqual({"command": "npx"}, default["mcpServers"]["github"])
        self.assertNotIn("chaosengine-memory", default["mcpServers"])  # #6199 opt-in
        self.assertNotIn("github-gh", self.hosts.owned_servers())

    def test_default_owned_servers_never_include_shaft_product_mcp(self):
        # #5943 FR-005: ChaosEngine installer remains separate from shaft-mcp.
        servers = self.hosts.owned_servers()
        self.assertNotIn("shaft-mcp", servers)
        self.assertNotIn("shaft_mcp", servers)
        self.assertEqual({"keep": {}}, self.policy.omit_product_mcp_from_defaults({"shaft-mcp": {}, "keep": {}}), )
        # Consumer agentic install may already publish shaft-mcp; CE must leave it.
        before = json.dumps({"mcpServers": {"shaft-mcp": {"command": "java", "args": ["-jar", "shaft-mcp.jar"]}, "keep-me": {"command": "echo"}, }}).encode()
        after = json.loads(self.hosts.json_content(before).decode("utf-8"))
        self.assertEqual({"command": "java", "args": ["-jar", "shaft-mcp.jar"]}, after["mcpServers"]["shaft-mcp"], )
        self.assertNotIn("shaft-mcp", self.hosts.owned_servers())

    def test_instruction_block_matches_heal_prompt(self):
        block = self.hosts.instruction_block("chaos-engine")
        # Instruction block stays token-cheap; doctor HEAL_PROMPT is the long form.
        self.assertIn("Prefer gh for GitHub when gh exists and is configured", block)
        self.assertIn("CLI over MCP when both exist", block)
        self.assertIn("Default MCP catalog never includes GitHub MCP", block)
        self.assertIn(".chaos-engine/skills/chaos-engine/SKILL.md", block)
        self.assertIn("Use `harness/tool.py` here, or `.chaos-engine/tool.py` when installed, " "for the project-local Memory, MemPalace, and Graphify tools.", block, )

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_copilot_cloud_ide_share_cli_policy_pointer.

    def test_hook_trigger_map_names_event_hosts_and_mode(self):
        text = HOOK_MAP.read_text(encoding="utf-8")
        required = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop", "SubagentStop", "PreCompact", "SessionEnd", )
        for event in required:
            self.assertIn(event, text)
        self.assertIn("| enforce |", text.casefold().replace("enforce", "enforce"))
        # Normalize: require mode column values
        self.assertRegex(text, r"(?i)\benforce\b")
        self.assertRegex(text, r"(?i)\bguide\b")
        self.assertIn("Grok", text)
        self.assertIn("SessionStart stdout", text)
        # PostToolUse must stay silent unless next decision changes
        self.assertRegex(text, r"(?i)PostToolUse.*silent|silent.*PostToolUse")

    def test_caveman_project_mode_skips_user_config_fallthrough(self):
        activate = (vendor_root(ROOT) / "caveman/src/hooks/caveman-activate.js").read_text(encoding="utf-8")
        config = (vendor_root(ROOT) / "caveman/src/hooks/caveman-config.js").read_text(encoding="utf-8")
        for text in (activate, config):
            self.assertIn("ChaosEngine project mode", text)
            self.assertIn("isChaosEngineProject", text)
            # Project mode must not call user-config path when project detected
            self.assertIn("project mode only", text.casefold())

    def test_user_instruction_conflict_detected_in_temp_home(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project"
            home = root / "home"
            project.mkdir()
            (project / "AGENTS.md").write_text("<!-- CHAOSENGINE:START -->\nproject block\n<!-- CHAOSENGINE:END -->\n", encoding="utf-8", )
            claude = home / ".claude"
            claude.mkdir(parents=True)
            (claude / "CLAUDE.md").write_text("<!-- CHAOSENGINE:START -->\nproject block\n<!-- CHAOSENGINE:END -->\n", encoding="utf-8", )
            error = self.policy.user_instruction_conflict_error(project, home=home)
            self.assertIsNotNone(error)
            self.assertIn("duplicates the project instruction block", error)


class HostParity5780AndMatrixTests(unittest.TestCase):
    """Consolidated #5780-#5785 and conformance-matrix host parity checks."""

    def test_mcp_strip_portable_maven_plugins_traces_grok_and_matrix(self):
        import os
        from unittest import mock

        def _load(name: str, path: Path):
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = mod
            spec.loader.exec_module(mod)
            return mod

        policy = _load("ce_mcp_policy_5780", runtime_root(ROOT) / "mcp_policy.py")
        learn = _load("ce_learn_traces_5780", runtime_root(ROOT) / "learn_traces.py")
        hosts = _load("ce_hosts_5780", runtime_root(ROOT) / "hosts.py")
        clear_env = {"CLAUDE_CONFIG", "CODEX_HOME", "GROK_HOME", "GEMINI_HOME", "COPILOT_HOME", "XDG_CONFIG_HOME"}
        clean = {k: v for k, v in os.environ.items() if k not in clear_env}

        self.assertIn("when gh auth status succeeds", policy.HEAL_PROMPT)
        self.assertIn("leave existing GitHub MCP", policy.HEAL_PROMPT)
        self.assertNotIn("Leave an existing GitHub MCP config unchanged forever", policy.HEAL_PROMPT)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            claude = home / ".claude.json"
            claude.write_text(json.dumps({"mcpServers": {"github": {"command": "npx"}, "keep": {"command": "echo"}}}) + "\n", encoding="utf-8")
            codex = home / ".codex" / "config.toml"
            codex.parent.mkdir(parents=True)
            codex.write_text('[mcp_servers.github]\ncommand = "npx"\n\n[mcp_servers.other]\ncommand = "echo"\n', encoding="utf-8")
            with mock.patch.dict(os.environ, clean, clear=True):
                res = policy.repair_user_github_mcp(home, gh_healthy=True)
                self.assertTrue(res["ghHealthy"] and len(res["stripped"]) == 2)
                self.assertNotIn("github", json.loads(claude.read_text(encoding="utf-8"))["mcpServers"])
                self.assertNotIn("[mcp_servers.github]", codex.read_text(encoding="utf-8"))
                claude.write_text(json.dumps({"mcpServers": {"github": {"command": "npx"}}}) + "\n", encoding="utf-8")
                res2 = policy.repair_user_github_mcp(home, gh_healthy=False)
                self.assertFalse(res2["ghHealthy"])
                self.assertEqual([], res2["stripped"])
                self.assertIn("github", json.loads(claude.read_text(encoding="utf-8"))["mcpServers"])

            proj = home / "proj"
            proj.mkdir()
            (proj / ".mcp.json").write_text(json.dumps({"mcpServers": {"maven-tools-mcp": {"command": "/usr/bin/java", "args": ["-jar", "/home/me/.local/share/ChaosEngine/tools/maven-tools-mcp/3.2.0/x.jar"]}}}) + "\n", encoding="utf-8")
            self.assertIn("workstation-absolute", policy.project_absolute_maven_error(proj) or "")
            (proj / ".mcp.json").write_text(json.dumps({"mcpServers": {"maven-tools-mcp": {"command": "python3", "args": [".chaos-engine/tool.py", "maven-tools-mcp"], "cwd": "."}}}) + "\n", encoding="utf-8")
            self.assertIsNone(policy.project_absolute_maven_error(proj))

            for bad_dir in ("pdf", "game-chess"):
                d = proj / ".chaos-engine" / "skills" / bad_dir
                d.mkdir(parents=True)
                (d / "SKILL.md").write_text("nope\n", encoding="utf-8")
            err = policy.overlay_bundled_skill_error(proj)
            self.assertIsNotNone(err)
            self.assertIn("pdf", err)
            self.assertIn("game-chess", err)

            lh = home / "learn_home"
            (lh / ".claude" / "projects" / "-tmp-demo").mkdir(parents=True)
            (lh / ".claude" / "projects" / "-tmp-demo" / "s.jsonl").write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "fix api_key=SECRET123"}}) + "\n" + json.dumps({"type": "assistant", "message": {"role": "assistant", "content": "ok"}}) + "\n", encoding="utf-8")
            (lh / ".claude" / "projects" / "-tmp-demo" / "sub.jsonl").write_text(json.dumps({"type": "user", "isSidechain": True, "message": {"role": "user", "content": "sub"}}) + "\n", encoding="utf-8")
            (lh / ".grok" / "sessions").mkdir(parents=True)
            (lh / ".grok" / "sessions" / "g1.json").write_text(json.dumps({"messages": [{"role": "user", "content": "hello token=abc"}, {"role": "assistant", "content": "hi"}]}), encoding="utf-8")
            (lh / ".codex" / "sessions" / "2026" / "09").mkdir(parents=True)
            (lh / ".codex" / "sessions" / "2026" / "09" / "r.jsonl").write_text(json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "codex hi"}}) + "\n", encoding="utf-8")
            out = home / "run"
            with mock.patch.dict(os.environ, clean, clear=True):
                manifest = learn.collect(lh, out)
            self.assertGreaterEqual(manifest["sessions_kept"], 3)
            self.assertGreaterEqual(manifest["dropped"].get("subagent", 0), 1)
            all_text = "\n".join(p.read_text(encoding="utf-8") for p in (out / "sessions").glob("*.json"))
            self.assertNotIn("SECRET123", all_text)
            self.assertIn("<redacted>", all_text)

        self.assertNotIn("github", hosts.owned_servers())
        self.assertEqual({"keep": {}}, policy.omit_github_from_defaults({"github": {}, "keep": {}}))
        java, jar = Path("/usr/bin/java"), Path("/home/x/.local/share/ChaosEngine/tools/maven-tools-mcp/3.2.0/x.jar")
        blob = json.dumps(hosts.owned_servers(maven_runtime=(java, jar))["maven-tools-mcp"])
        self.assertIn("tool.py", blob)
        self.assertNotIn(str(jar), blob)
        enabled = {"chaos-engine@chaos-engine-project": True, "caveman@chaos-engine-project": True, "ponytail@chaos-engine-project": True, "some-marketplace-extra@official": True}
        self.assertIsNotNone(policy.enabled_plugins_policy_error(enabled))
        pinned = policy.pin_enabled_plugins(enabled, marketplace_name="chaos-engine-project")
        self.assertNotIn("some-marketplace-extra@official", pinned)
        self.assertIsNone(policy.enabled_plugins_policy_error(pinned))
        self.assertEqual([], policy.overlay_forbidden_bundled_skills(skills_root(ROOT)))
        self.assertEqual("documented-limit", policy.grok_host_product_status()["status"])
        self.assertIn("GAP-GROK-BUNDLED", (references_root(ROOT) / "prefer-cli-over-mcp.md").read_text(encoding="utf-8"))
        self.assertIn("GAP-GROK-BUNDLED", (references_root(ROOT) / "host-parity-matrix.md").read_text(encoding="utf-8"))
        with mock.patch.object(policy, "gh_is_configured", return_value=True):
            self.assertTrue(policy.gh_is_configured())
        matrix = json.loads((ROOT / "evals" / "conformance-matrix.json").read_text(encoding="utf-8"))
        matrix_ids = {r["host"] for r in matrix["hosts"] if isinstance(r, dict) and isinstance(r.get("host"), str)}
        enumerated = set(hosts.host_routes())
        self.assertTrue(enumerated and any(h in enumerated for h in matrix_ids))
        self.assertEqual([], sorted(h for h in enumerated if h not in matrix_ids))


if __name__ == "__main__":
    unittest.main()
