"""#6173 wave 2 contracts: lean bootstrap (C), CE always loaded (E), install
hygiene (F), overlay cleanup (G), and the #6194-#6197 harness bugs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - fixed git/python invocations in temp dirs.
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # noqa: E402 - self-locating under python3 -I (#7197)
from runtime.repo_layout import (  # noqa: E402
    execution_workflows_corpus,
    harness_root,
    installer_entry,
    manifest_path,
    references_root,
    runtime_root,
    skills_root,
    tool_entry,
)
from tests.scripts.ce_installed_fixture import (ROOT, SOURCE, build_installed_project, load_module, parity_hosts)

BUDGET = json.loads((ROOT / "scripts/ci/agent_guidance_budget.json").read_text(encoding="utf-8"))


def git(cwd: Path, *arguments: str) -> str:
    executable = shutil.which("git") or "git"
    return subprocess.run(  # nosec B603 B607 - resolved git, fixed arguments in a temp repo.
        [executable, *arguments], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def temp_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@example.invalid")
    git(path, "config", "user.name", "t")
    (path / "AGENTS.md").write_text("# a\n", encoding="utf-8")
    git(path, "add", "AGENTS.md")
    git(path, "commit", "-q", "-m", "init")
    return path


class LeanBootstrapTest(unittest.TestCase):
    """#6176."""

    def test_router_core_card_is_trimmed_without_a_fixed_byte_cap(self):
        text = (skills_root(SOURCE) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(1, text.count("### Delegation ladder"))
        budget = json.loads((manifest_path(SOURCE, "always-loaded-budget.json")).read_text(encoding="utf-8"))
        self.assertIn("keep every decision", budget["note"])

    def test_mandated_chain_budget_holds_on_every_host(self):
        guidance = load_module("ce_c_guidance", ROOT / "scripts/ci/validate_agent_guidance.py")
        chain = BUDGET["mandated_chain"]
        self.assertEqual(set(parity_hosts()), set(chain["hosts"]))
        for host in parity_hosts():
            with self.subTest(host=host):
                self.assertLessEqual(guidance.mandated_chain_bytes(ROOT, BUDGET, host), chain["max_bytes"])
        self.assertLessEqual(chain["max_bytes"], 24576)
        self.assertEqual([], guidance.mandated_chain_errors(ROOT, BUDGET))

    def test_unique_sentence_loss_quotes_deleted_only_copy(self):
        setup = load_module("ce_unique_sentence_only", ROOT / "scripts/ci/validate_agent_setup.py")
        sentence = "Zed unique sentence loss fixture marker 7886."
        path = "chaos-engine/identity.md"
        before = {path: f"Keep the rest.\n\n{sentence}\n", "other.md": "Nothing unique lives here.\n", }
        after = {path: "Keep the rest.\n", "other.md": "Nothing unique lives here.\n"}
        self.assertEqual([(path, sentence)], setup.unique_sentence_loss(before, after))

    def test_unique_sentence_loss_passes_when_a_duplicate_remains(self):
        setup = load_module("ce_unique_sentence_dup", ROOT / "scripts/ci/validate_agent_setup.py")
        sentence = "The duplicate marker stays in the surviving file."
        before = {"a.md": f"Intro.\n\n{sentence}\n", "b.md": f"Other.\n\n{sentence}\n", }
        after = {"a.md": "Intro.\n", "b.md": f"Other.\n\n{sentence}\n"}
        self.assertEqual([], setup.unique_sentence_loss(before, after))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_unique_sentence_loss_current_tree_is_empty.

    def test_implement_max_bytes_is_16384(self):
        self.assertEqual(16384, BUDGET["lean_chain"]["implement_max_bytes"])

    def test_old_chain_would_fail_the_budget(self):
        guidance = load_module("ce_c_guidance_old", ROOT / "scripts/ci/validate_agent_guidance.py")
        errors = guidance.mandated_chain_errors(ROOT, {**BUDGET, "mandated_chain": {**BUDGET["mandated_chain"], "max_bytes": 1000}})
        self.assertTrue(errors)

    def test_delegate_card_is_small_and_complete(self):
        card = (references_root(SOURCE) / "delegate-card.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(card.encode("utf-8")), 2048)
        for phrase in ("Iron laws", "Stop on ambiguity", "Report", "one duty"):
            self.assertIn(phrase, card)

    def test_role_adapters_load_the_delegate_card_not_the_router(self):
        hosts = load_module("ce_c_hosts", runtime_root(SOURCE) / "hosts.py")
        for relative in hosts.ROLE_ADAPTER_PATHS:
            body = hosts.role_adapter_desired(relative).decode("utf-8")
            with self.subTest(adapter=relative):
                self.assertIn("chaos-engine/references/delegate-card.md", body)
                self.assertIn(".chaos-engine/references/delegate-card.md", body)  # overlay fallback
                self.assertNotIn("skills/chaos-engine/SKILL.md", body)

    def test_eliminate_waste_names_assertion_fix_stop_7445(self):
        """#7445: named assertion fix guidance is in eliminate-waste card."""
        text = (references_root(SOURCE) / "eliminate-waste.md").read_text(encoding="utf-8")
        self.assertIn("Named assertion fix", text)
        self.assertIn("Do not rediscover the repository first", text)

    def test_role_adapters_prefer_source_tree_references(self):
        """#7434: unbootstrapped worktrees get chaos-engine/references/ first."""
        hosts = load_module("ce_c_hosts_7434", runtime_root(SOURCE) / "hosts.py")
        for relative in hosts.ROLE_ADAPTER_PATHS:
            body = hosts.role_adapter_desired(relative).decode("utf-8")
            with self.subTest(adapter=relative):
                self.assertRegex(body, r"(?<![.\w])chaos-engine/references/delegate-card\.md")
                self.assertIn("roles.md#", body)
                # Overlay fallback kept for consumer installs without the source tree.
                self.assertIn(".chaos-engine/references/delegate-card.md", body)

    def test_pre_push_checks_skill_budgets(self):
        pre_push = load_module("ce_c_pre_push", ROOT / "scripts/ci/overlay_pre_push.py")
        with _TD() as temporary:
            root = Path(temporary)
            (root / "scripts/ci").mkdir(parents=True)
            shutil.copyfile(ROOT / "scripts/ci/agent_guidance_budget.json", root / "scripts/ci/agent_guidance_budget.json")
            skill = root / "chaos-engine/skills/huge/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("x" * 20001, encoding="utf-8")
            failures, warnings = pre_push.skill_budget_findings(root)
            self.assertTrue(any("huge" in item for item in failures))
            skill.write_text("x" * 19800, encoding="utf-8")
            failures, warnings = pre_push.skill_budget_findings(root)
            self.assertEqual([], failures)
            self.assertTrue(any("huge" in item for item in warnings))


class AlwaysLoadedTest(unittest.TestCase):
    """#6178."""

    def test_single_pointer(self):
        self.assertEqual("@AGENTS.md\n", (ROOT / "CLAUDE.md").read_text(encoding="utf-8"))
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Read one, never both.", agents)
        self.assertNotIn("Read one of those", agents)
        self.assertIn("harness/skills/chaos-engine/SKILL.md", agents)
        hosts = load_module("ce_e_hosts", runtime_root(SOURCE) / "hosts.py")
        self.assertEqual("@AGENTS.md\n", hosts.claude_pointer_bytes().decode("utf-8"))

    def test_gemini_loads_agents_md(self):
        gemini = (ROOT / "GEMINI.md").read_text(encoding="utf-8")
        self.assertTrue(gemini.startswith("@AGENTS.md\n"), gemini)
        self.assertNotIn("CHAOSENGINE:START", gemini)

    def test_instruction_only_hosts_are_registered(self):
        hosts = load_module("ce_e_hosts_rows", runtime_root(SOURCE) / "hosts.py")
        self.assertEqual({"grok-bot", "independent-bot", "openbot"}, set(hosts.INSTRUCTION_ONLY_HOSTS))
        matrix = (references_root(SOURCE) / "host-parity-matrix.md").read_text(encoding="utf-8")
        for token in ("OpenCode", "Cursor", "Grok Bot", "OpenBot", "GAP-OPENCODE-HOOKS", "GAP-CURSOR-HOOKS", "GAP-GROKBOT-HOOKS", "GAP-OPENBOT-HOOKS"):
            self.assertIn(token, matrix)

    def test_ce_loads_from_subdirectory_session_worktree_and_fresh_clone(self):
        overlay = load_module("ce_e_overlay", runtime_root(SOURCE) / "worktree_overlay.py")
        with _TD() as temporary:
            base = Path(temporary)
            primary = temp_repo(base / "primary")
            build_installed_project(primary)
            (primary / ".claude").mkdir()
            (primary / ".claude/settings.json").write_text("{}\n", encoding="utf-8")
            report = overlay.verify_ce_loads(primary / "src/sub")
            self.assertEqual({"ok"}, set(report.values()), report)
            session = base / "primary.session-x"
            git(primary, "worktree", "add", "-q", "--detach", str(session), "HEAD")
            self.assertNotEqual({"ok"}, set(overlay.verify_ce_loads(session).values()))
            overlay.materialize(primary, session)
            self.assertEqual({"ok"}, set(overlay.verify_ce_loads(session).values()))
            self.assertTrue((session / ".claude/settings.json").exists())
            clone = base / "clone"
            git(base, "clone", "-q", str(primary), str(clone))
            fresh = overlay.verify_ce_loads(clone)
            self.assertIn("missing-overlay", set(fresh.values()))
            self.assertEqual(set(parity_hosts()), set(fresh))

    def test_installer_refuses_linked_worktree_with_one_line_reason(self):
        overlay = load_module("ce_e_overlay_reason", runtime_root(SOURCE) / "worktree_overlay.py")
        with _TD() as temporary:
            base = Path(temporary)
            primary = temp_repo(base / "primary")
            session = base / "wt"
            git(primary, "worktree", "add", "-q", "--detach", str(session), "HEAD")
            self.assertIsNone(overlay.linked_worktree_reason(primary))
            reason = overlay.linked_worktree_reason(session)
            self.assertIsNotNone(reason)
            self.assertNotIn("\n", reason)
            self.assertIn(str(primary.resolve()), reason)


class InstallHygieneTest(unittest.TestCase):
    """#6179."""

    def test_hook_documents_never_embed_the_managed_interpreter(self):
        hosts = load_module("ce_f_hosts", runtime_root(SOURCE) / "hosts.py")
        managed = Path("/home/example/.local/share/uv/python/cpython-3.14/bin/python3.14")
        for host in ("claude", "codex", "grok", "copilot"):
            with self.subTest(host=host):
                document = hosts.lifecycle_hooks_document(host, managed_python=managed).decode("utf-8")
                self.assertNotIn(str(managed), document)

    def test_tracked_adapters_have_no_absolute_paths(self):
        tracked = git(ROOT, "ls-files", ".mcp.json", ".claude", ".codex", ".gemini", ".grok", ".github/hooks").split()
        for relative in tracked:
            with self.subTest(file=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                self.assertNotRegex(text, r"(/home/|/Users/|[A-Za-z]:\\\\Users)")

    def test_default_mcp_catalog_has_no_cli_equivalents(self):
        policy = load_module("ce_f_mcp", runtime_root(SOURCE) / "mcp_policy.py")
        self.assertEqual(set(), set(policy.default_mcp_catalog("portable")) & policy.CLI_EQUIVALENT_MCP_IDS)
        self.assertEqual(set(), set(policy.default_mcp_catalog("shaft")) & policy.CLI_EQUIVALENT_MCP_IDS)
        self.assertIn("maven-tools-mcp", policy.default_mcp_catalog("shaft"))
        self.assertNotIn("maven-tools-mcp", policy.default_mcp_catalog("portable"))
        self.assertLessEqual(policy.CLI_EQUIVALENT_MCP_IDS, set(policy.default_mcp_catalog("portable", with_mcp=True)))

    def test_update_if_changed_is_a_noop_on_matching_bytes(self):
        install = load_module("ce_f_install", installer_entry(SOURCE, "install.py"))
        with _TD() as temporary:
            project = build_installed_project(Path(temporary) / "adopter")
            self.assertTrue(install.overlay_unchanged(harness_root(SOURCE), project / ".chaos-engine"))
            (project / ".chaos-engine/tool.py").write_text("# drift\n", encoding="utf-8")
            self.assertFalse(install.overlay_unchanged(harness_root(SOURCE), project / ".chaos-engine"))

    def test_ledger_only_records_existing_files(self):
        with _TD() as temporary:
            project = build_installed_project(Path(temporary) / "adopter")
            gate = load_module("ce_f_gate", project / ".chaos-engine/hooks/retrieve_justification.py")
            noisy = ("Downloading 0.00/79.3M\n12.3M/79.3M\n" "home/box/.cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx.tar.gz\n" "Source: src/Foo.java\n")
            self.assertEqual(["src/Foo.java"], gate.record_citations(project, "graphify", noisy))

    def test_retrieve_is_quiet(self):
        tool = load_module("ce_f_tool", tool_entry(SOURCE))
        environment = tool.quiet_environment({})
        self.assertEqual("1", environment["TQDM_DISABLE"])
        self.assertEqual("1", environment["HF_HUB_DISABLE_PROGRESS_BARS"])

    def test_installer_seeds_graphify_ignore(self):
        install = load_module("ce_f_install_ignore", installer_entry(SOURCE, "install.py"))
        with _TD() as temporary:
            project = Path(temporary)
            install.seed_graphify_ignore(project)
            lines = (project / ".graphifyignore").read_text(encoding="utf-8").splitlines()
            for entry in (".chaos-engine/", "plugins/", ".claude/", ".codex/", ".memory/"):
                self.assertIn(entry, lines)
            (project / ".graphifyignore").write_text("custom/\n", encoding="utf-8")
            install.seed_graphify_ignore(project)
            self.assertIn("custom/", (project / ".graphifyignore").read_text(encoding="utf-8"))

    def test_doctor_digest_is_one_line_when_healthy(self):
        hosts = load_module("ce_f_hosts_digest", runtime_root(SOURCE) / "hosts.py")
        healthy = hosts.doctor_digest({"status": "healthy", "checks": [{"id": "a", "status": "healthy"}]})
        self.assertEqual(1, len(healthy.splitlines()))
        broken = hosts.doctor_digest({"status": "recovery-required", "checks": [{"id": "a", "status": "healthy"}, {"id": "b", "status": "recovery-required", "fixNext": "run x"}]})
        self.assertIn("b", broken)
        self.assertIn("run x", broken)
        self.assertNotIn("a:", broken)

    def test_desync_notice_skips_detached_session_worktrees(self):
        tool = load_module("ce_f_tool_desync", tool_entry(SOURCE))
        with _TD() as temporary:
            repo = temp_repo(Path(temporary) / "r")
            self.assertTrue(tool.desync_notice_applies(repo))
            git(repo, "checkout", "-q", "--detach")
            self.assertFalse(tool.desync_notice_applies(repo))

    def test_graphify_task_impact_matches_the_guard(self):
        install = load_module("ce_f_install_impact", installer_entry(SOURCE, "install.py"))
        self.assertIn("graphify", install.RETRIEVE_GATE_COMPONENTS)
        policy, _ = install.load_capability_policy(SOURCE, "repository")
        self.assertEqual("required-when-indexed", policy["graphify"]["taskImpact"])


class OverlayCleanupTest(unittest.TestCase):
    """#6180."""

    ALWAYS_LOADED = ("AGENTS.md", "identity.md", "skills/chaos-engine/SKILL.md")

    def test_identity_line_matches_6171(self):
        identity = execution_workflows_corpus(SOURCE)
        self.assertIn("delegation ladder", identity)
        self.assertNotIn("local runtimes are optional for narrow mechanical or offline jobs", identity)

    def test_no_always_loaded_file_mandates_local_writers(self):
        for relative in self.ALWAYS_LOADED:
            base = ROOT if relative == "AGENTS.md" else harness_root(ROOT)
            text = (base / relative).read_text(encoding="utf-8")
            for phrase in ("prefer a READY loopback coder", "stay orchestrator for product and overlay", "Keep long work-machine writers"):
                with self.subTest(file=relative, phrase=phrase):
                    self.assertNotIn(phrase, text)
        rog = (skills_root(SOURCE) / "local-agency/references/parent-rog-shell.md").read_text(encoding="utf-8")
        self.assertNotIn("Keep long work-machine writers", rog)
        self.assertIn("one-shot job", rog)

    def test_delta_only_status_and_conditional_metering(self):
        text = (references_root(SOURCE) / "process-owner-scrum-master.md").read_text(encoding="utf-8")
        self.assertIn("Delta-only status", text)
        self.assertIn("nothing changed means no message", text)
        self.assertIn("Do not estimate tokens, model", text)
        self.assertIn("price, or currency in that note", text)
        self.assertNotIn("Learning Session finalize can attach", text)

    def test_permanent_rules_live_in_ce(self):
        text = (references_root(SOURCE) / "permanent-rules.md").read_text(encoding="utf-8")
        self.assertIn("Assistant memory keeps only this pointer", text)
        self.assertIn("no-proxy", text)
        self.assertIn("not done until pushed", text)
        gates = (references_root(SOURCE) / "work-github-playbook.md").read_text(encoding="utf-8")
        self.assertIn("Delivery is merge", gates)
        self.assertIn("A green local test is not", gates)


class HarnessBugsTest(unittest.TestCase):
    """#6194-#6197."""

    def test_6194_plan_only_text_format_renders(self):
        gate = load_module("ce_bug_gate", ROOT / "scripts/ci/harness_pr_gate.py")
        plan = gate.classify_paths(["chaos-engine/hooks/guard.py"])
        payload = json.loads(gate.render_json(plan, head_sha="0" * 40, budget_seconds=60))
        text = gate.render_text(payload)
        self.assertIn("status=planned", text)

    def test_6195_overlay_pre_push_runs_without_pythonpath(self):
        environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
        with _TD() as temporary:
            result = subprocess.run(  # nosec B603 - fixed interpreter and script.
                [sys.executable, str(ROOT / "scripts/ci/overlay_pre_push.py"), str(ROOT)],
                cwd=temporary, env=environment, capture_output=True, text=True, check=False, timeout=300,
            )
        self.assertNotIn("ModuleNotFoundError", result.stderr)

    def test_6196_unregistered_replacement_is_not_red(self):
        watch = load_module("ce_bug_watch", ROOT / "scripts/agents/watch_pr_checks.py")
        checks = [{"name": "PR Gate Summary", "state": "CANCELLED", "link": ""}, {"name": "x", "state": "SUCCESS", "link": ""}]
        self.assertEqual("PENDING", watch.classify_checks(checks, registration_grace=True)[0])
        self.assertEqual("RED", watch.classify_checks(checks)[0])

    def test_6196_default_cap_outlasts_the_slowest_required_check(self):
        watch = load_module("ce_bug_watch_cap", ROOT / "scripts/agents/watch_pr_checks.py")
        for interval in (30, 60, 180, 300):
            with self.subTest(interval=interval):
                self.assertGreaterEqual(watch.default_max_polls(interval) * interval, watch.SLOWEST_REQUIRED_CHECK_MINUTES * 60)
        self.assertGreaterEqual(watch.SLOWEST_REQUIRED_CHECK_MINUTES, 45)

    def test_6197_contract_tests_do_not_read_untracked_host_files(self):
        helper = load_module("ce_bug_host_files", ROOT / "tests/scripts/ce_host_files.py")
        for relative in (".codex/config.toml", ".claude/settings.json", ".codex/hooks.json", ".agents/skills/chaos-engine/SKILL.md"):
            with self.subTest(file=relative):
                self.assertTrue(helper.host_file_text(relative))
        offenders = [
            name
            for name in ("test_agent_router_contract", "test_guard_lifecycle", "test_guard_memory_worktree", "test_chaos_engine_portable_core")
            if "ce_host_files" not in (ROOT / f"tests/scripts/{name}.py").read_text(encoding="utf-8")
        ]
        self.assertEqual([], offenders)


class TokenEconomy7242And7293Tests(unittest.TestCase):
    """Consolidated #7242 chunk 4 entry receipt / doctor row and #7293 instruction overflow."""

    @classmethod
    def setUpClass(cls):
        cls.ce = harness_root(ROOT)
        cls.economy = load_module("ce_token_economy_7242", runtime_root(cls.ce) / "token_economy.py")
        cls.install = load_module("ce_install_7242", installer_entry(ROOT, "install.py"))

    def _root(self, tmp: Path) -> Path:
        root = tmp / ".chaos-engine"
        for rel in dict.fromkeys(list(self.economy.CORE_CARDS.values()) + list(self.economy.ETHICS_TEXT_SHA256)):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.ce / rel, root / rel)
        rt = root / "runtime"
        rt.mkdir(parents=True, exist_ok=True)
        for mod in ("harness_map.py", "stores.py"):
            shutil.copy(runtime_root(self.ce) / mod, rt / mod)
        return root

    def test_mempalace_receipt_addon_doctor_and_instruction_overflow(self):
        import sqlite3

        with _TD() as tmp:
            t = Path(tmp)
            palace = t / "palace"
            palace.mkdir()
            (palace / "note.txt").write_text("stray\n", encoding="utf-8")
            env = {"CHAOS_ENGINE_MEMPALACE": str(palace), "CHAOS_ENGINE_GRAPHIFY_OUT": str(t / "graph")}
            with unittest.mock.patch.dict(os.environ, env):
                self.assertEqual(self.economy.MISSING, self.economy.store_states(t)[0])
            conn = sqlite3.connect(palace / "sqlite_exact.sqlite3")
            conn.execute("create table documents (id integer primary key, body text)")
            conn.execute("insert into documents (body) values ('x')")
            conn.commit()
            conn.close()
            with unittest.mock.patch.dict(os.environ, env):
                self.assertEqual("ready", self.economy.store_states(t)[0])

            root = self._root(t)
            with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(t / "no-palace"), "CHAOS_ENGINE_GRAPHIFY_OUT": str(t / "no-graph")}):
                line = self.economy.receipt(root, project=t).splitlines()[0]
            self.assertRegex(line, r"^entry: caveman=ultra ponytail=ultra ethics=loaded persona=none index=\d+ retrieve=mempalace:missing-fresh-install graphify:missing-fresh-install$")
            self.assertIn("caveman=off ponytail=ultra", self.economy.receipt(self.ce, project=ROOT, stopped=frozenset({"caveman"})))

            addon = root / "addons" / "demo-bot"
            (addon / "skills/demo-persona").mkdir(parents=True)
            (addon / "skills/demo-persona/SKILL.md").write_text("# Persona\n", encoding="utf-8")
            (addon / "addon.json").write_text(json.dumps({"schemaVersion": 1, "kind": "addon", "name": "demo-bot", "persona": "skills/demo-persona/SKILL.md"}), encoding="utf-8")
            self.assertIn("persona=loaded", self.economy.receipt(root, project=t))
            (addon / "skills/demo-persona/SKILL.md").write_text("x" * 3000, encoding="utf-8")
            self.assertIn("persona=none", self.economy.receipt(root, project=t))

            self.assertEqual("pass", self.economy.doctor_check(self.ce)[0])
            (root / "references").mkdir(exist_ok=True)
            (root / "references/harness-map.md").write_text((references_root(self.ce) / "harness-map.md").read_text(encoding="utf-8"), encoding="utf-8")
            self.assertEqual("pass", self.economy.doctor_check(root)[0])
            (root / "references/new-unlisted.md").write_text("# New\n", encoding="utf-8")
            self.assertEqual("fail", self.economy.doctor_check(root)[0])
            (root / "companions/ethics-card.md").unlink()
            self.assertEqual("fail", self.economy.doctor_check(root)[0])
            self.assertEqual("fail", self.install.token_economy_status(root)[0])

            rendered = self.install.format_agent_summary({"status": "healthy", "policySha256": "a" * 64, "components": {"core": {"status": "healthy"}}})
            self.assertIn("token-economy: pass", rendered)
            self.assertLessEqual(len(rendered.splitlines()), self.install.AGENT_SUMMARY_MAX_LINES)

            proj = t / "proj"
            proj.mkdir()
            (proj / "CLAUDE.md").write_text("x\n" * 150, encoding="utf-8")
            self.assertEqual([], self.economy.instruction_overflow(proj))
            (proj / "CLAUDE.md").write_text("x\n" * 671, encoding="utf-8")
            self.assertEqual(["CLAUDE.md 671>150 lines"], self.economy.instruction_overflow(proj))


if __name__ == "__main__":
    unittest.main()
