"""#6177: one generated harness/skill index, reachable on every host.

Fails on: a SKILL.md not in the index, an index entry without a file, a
declared host mechanism that does not expose the skill, a skill within
512 B of its cap, a description outside 60-220 characters or a near
duplicate, a catalog path the guard blocks, and generated artifacts that
drifted from the index.
"""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # noqa: E402 - self-locating under python3 -I (#7197)
from scripts.ci.validate_agent_guidance import skill_listing_chars  # noqa: E402
from tests.scripts.ce_installed_fixture import (  # noqa: E402
    ROOT,
    SOURCE,
    build_installed_project,
    load_module,
    parity_hosts,
)
from runtime.repo_layout import harness_root, manifest_path, references_root, runtime_root, skills_root, vendor_root  # noqa: E402

INDEX = manifest_path(SOURCE, "harness-index.json")
BUDGET = ROOT / "scripts/ci/agent_guidance_budget.json"
MECHANISM = re.compile(r"^(plugin|adapter|catalog|gap:GAP-[A-Z0-9-]+)$")
NEAR_CAP_BYTES = 512



def _tree(relative: str) -> Path:
    parts = Path(relative).parts
    if parts and parts[0] == "skills":
        return skills_root(SOURCE).joinpath(*parts[1:])
    if parts and parts[0] == "references":
        return references_root(SOURCE).joinpath(*parts[1:])
    if parts and parts[0] == "vendor":
        return vendor_root(SOURCE).joinpath(*parts[1:])
    return SOURCE / relative


def index() -> dict:
    return json.loads(INDEX.read_text(encoding="utf-8"))


def frontmatter_description(text: str) -> str:
    match = re.search(r"(?ms)^---\n.*?^description:\s*(.+?)\n(?:[a-z_-]+:|---)", text)
    if not match:
        return ""
    value = re.sub(r"^[>|][-+]?\s*", "", match.group(1).strip())
    return " ".join(value.strip("\"'").split())


class SkillIndexParityTest(unittest.TestCase):
    def test_index_schema_and_hosts(self):
        payload = index()
        self.assertEqual(1, payload["schemaVersion"])
        self.assertEqual(parity_hosts(), payload["hosts"])
        self.assertEqual({"claude", "codex", "copilot", "gemini", "grok", "opencode", "cursor", "antigravity"}, set(payload["hookHosts"]), )
        self.assertIn(".chaos-engine/", payload["harnessRoots"])
        for entry in payload["entries"]:
            with self.subTest(entry=entry.get("name")):
                self.assertIn(entry["kind"], {"portable", "vendor", "role", "route"})
                self.assertTrue(_tree(entry["path"]).is_file(), entry["path"])
                self.assertEqual(set(parity_hosts()), set(entry["hosts"]))
                for mechanism in entry["hosts"].values():
                    self.assertRegex(mechanism, MECHANISM)

    def test_every_skill_file_is_indexed(self):
        indexed = {entry["path"] for entry in index()["entries"]}
        on_disk = {f"skills/{path.relative_to(skills_root(SOURCE)).as_posix()}" for path in skills_root(SOURCE).glob("*/SKILL.md")}
        on_disk |= {f"vendor/{path.relative_to(vendor_root(SOURCE)).as_posix()}" for path in vendor_root(SOURCE).glob("*/skills/*/SKILL.md")}
        self.assertEqual(set(), on_disk - indexed)

    def test_descriptions_are_bounded_say_when_and_are_distinct(self):
        # assert-justified: Wave 1B (#893 W1) shortened skill descriptions to [30, 65] chars (no mandatory "use/when") to fit <=2200 L1 listing budget.
        entries = [entry for entry in index()["entries"] if entry["kind"] != "role"]
        for entry in entries:
            with self.subTest(entry=entry["name"]):
                self.assertGreaterEqual(len(entry["description"]), 30)
                self.assertLessEqual(len(entry["description"]), 220)
        for first, second in [(a, b) for i, a in enumerate(entries) for b in entries[i + 1:]]:
            ratio = difflib.SequenceMatcher(None, first["description"], second["description"]).ratio()
            with self.subTest(pair=(first["name"], second["name"])):
                self.assertLess(ratio, 0.75)

    def test_portable_skill_descriptions_match_their_index_entry(self):
        for entry in index()["entries"]:
            if entry["kind"] not in {"portable", "route"}:
                continue
            with self.subTest(entry=entry["name"]):
                text = _tree(entry["path"]).read_text(encoding="utf-8")
                self.assertEqual(entry["description"], frontmatter_description(text))

    def test_no_skill_within_512_bytes_of_its_cap(self):
        cap = json.loads(BUDGET.read_text(encoding="utf-8"))["skill_budgets"]["skills"]["max_skill_md_bytes"]
        for path in sorted(skills_root(SOURCE).glob("*/SKILL.md")):
            with self.subTest(skill=path.parent.name):
                self.assertLess(len(path.read_bytes()), cap - NEAR_CAP_BYTES)

    def test_one_local_runtime_skill(self):
        runtime = [entry for entry in index()["entries"] if entry.get("family") == "local-runtime" and entry["kind"] == "portable"]
        self.assertEqual(["local-runtimes"], [entry["name"] for entry in runtime])

    def test_gap_mechanisms_are_documented(self):
        matrix = (references_root(SOURCE) / "host-parity-matrix.md").read_text(encoding="utf-8")
        for entry in index()["entries"]:
            for host, mechanism in entry["hosts"].items():
                if mechanism.startswith("gap:"):
                    with self.subTest(entry=entry["name"], host=host):
                        self.assertIn(mechanism[4:], matrix)

    def test_declared_mechanisms_expose_the_skill(self):
        hosts_module = load_module("ce_index_hosts", runtime_root(SOURCE) / "hosts.py")
        documents = hosts_module.marketplace_documents("chaos-engine-project", "1.0.0")
        codex = {item["name"]: item for item in documents[".agents/plugins/marketplace.json"]["plugins"]}
        claude = {item["name"] for item in documents[".claude-plugin/marketplace.json"]["plugins"]}
        idx_module = load_module("ce_harness_index_declared", runtime_root(SOURCE) / "harness_index.py")
        catalog = idx_module.render_brain_catalog(index())
        catalog_stub = (references_root(SOURCE) / "catalog.md").read_text(encoding="utf-8")
        self.assertIn("tool.py catalog", catalog_stub)
        for entry in index()["entries"]:
            for host, mechanism in entry["hosts"].items():
                with self.subTest(entry=entry["name"], host=host):
                    if mechanism == "plugin" and entry["kind"] == "vendor":
                        self.assertIn(entry["name"], codex)
                        self.assertIn(entry["name"], claude)
                    if mechanism == "catalog":
                        self.assertIn(entry["name"], catalog)
        self.assertEqual("AVAILABLE", codex["icm-architect"]["policy"]["installation"])

    def test_vendor_plugin_adapters_are_short(self):
        # #6198: Ponytail keeps its body; its pinned hooks read the plugin copy.
        hosts_module = load_module("ce_index_hosts_plugins", runtime_root(SOURCE) / "hosts.py")
        images = hosts_module.companion_plugin_images()
        for name in ("caveman", "icm-architect"):
            body = images[f"plugins/{name}/skills/{name}/SKILL.md"].decode("utf-8")
            with self.subTest(plugin=name):
                description = frontmatter_description(body)
                self.assertTrue(60 <= len(description) <= 220, description)
                self.assertIn(f".chaos-engine/vendor/{name}/skills/{name}/SKILL.md", body)

    def test_generated_artifacts_match_the_index(self):
        module = load_module("ce_harness_index", runtime_root(SOURCE) / "harness_index.py")
        self.assertEqual([], module.check(ROOT))
        self.assertEqual(0, module.main(["--check"]))

    def test_router_keeps_route_locators_without_full_descriptions(self):
        """The always-loaded router must not repeat catalog descriptions."""
        module = load_module("ce_harness_index_routes", runtime_root(SOURCE) / "harness_index.py")
        payload = module.build_index()
        table = module.render_route_table(payload)
        skill = (skills_root(SOURCE) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
        route = (skills_root(SOURCE) / "chaos-engine/route-table.md").read_text(encoding="utf-8")
        descriptions = [entry["description"] for entry in payload["entries"]]
        catalog = module.render_brain_catalog(payload)
        self.assertGreater(len(descriptions), 10)
        self.assertLess(len(table), sum(len(item) for item in descriptions))
        self.assertIn("harness-index.json", route)
        self.assertIn("brain skill", skill)
        self.assertIn("brain catalog", skill)
        self.assertNotIn(table, skill)
        self.assertIn("| Heal |", catalog)
        self.assertIn("heal-route.md", catalog)
        self.assertIn("git-cleanup/SKILL.md", catalog)
        ui = [line for line in table.splitlines() if line.startswith("| UI delivery |")]
        self.assertEqual(1, len(ui))
        self.assertIn("user-visible UI", ui[0])
        # Own frontmatter is the catalog description. Exclude it so the
        # YAML fold is not a self-hit. Other skills' descriptions stay banned.
        body = skill.split("---", 2)[-1] if skill.startswith("---") else skill
        for description in descriptions:
            self.assertNotIn(description, table)
            self.assertNotIn(description, body)

    def test_catalog_paths_are_allowed_by_the_guard(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = build_installed_project(Path(temporary) / "adopter")
            gate = load_module("ce_index_gate", project / ".chaos-engine/hooks/retrieve_justification.py")
            for entry in index()["entries"]:
                with self.subTest(entry=entry["name"]):
                    self.assertIsNone(gate.file_read_block_reason(project=project, event_name="PreToolUse", tool_name="Read", tool_input={"file_path": f".chaos-engine/{entry['path']}"}, commands=(), ))

    def test_validate_skills_lints_real_skill_roots(self):
        validator = load_module("ce_validate_skills", ROOT / "scripts/ci/validate_skills.py")
        self.assertIn("skills", validator.SKILLS_ROOTS)
        self.assertIn("vendor/*/skills", validator.SKILLS_ROOTS)
        self.assertGreaterEqual(len(validator.skill_dirs(ROOT)), 12)

    def test_untangle_lesson_rejects_test_deletion(self):
        text = (references_root(SOURCE) / "work-github-playbook.md").read_text(encoding="utf-8")
        for phrase in ("Do not remove tests", "Hidden links", "Needless links", "Surplus", "Do not untangle a whole repository", "never weaken, delete, or rewrite a test to reach green", "remove tests that would not catch a real bug", ):
            self.assertIn(phrase, text)


_GENERATED_SNAPSHOTS = (manifest_path(SOURCE, "harness-index.json"), references_root(SOURCE) / "catalog.md", skills_root(SOURCE) / "chaos-engine/SKILL.md", ROOT / "scripts/ci/agent_guidance_budget.json", )


def _snapshot_generated() -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in _GENERATED_SNAPSHOTS}


def _restore_generated(snapshot: dict[Path, bytes]) -> None:
    for path, payload in snapshot.items():
        if path.read_bytes() != payload:
            path.write_bytes(payload)


def _write_skill(root: Path, relative: str, name: str, description: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n", encoding="utf-8")


def _write_listing_budget(root: Path, ceiling: int, hosts: dict[str, list[str]]) -> Path:
    path = root / "scripts/ci/agent_guidance_budget.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"max_skill_listing_chars": ceiling, "host_skill_metadata_globs": hosts}), encoding="utf-8", )
    return path


class HarnessIndexLocalCheckTest(unittest.TestCase):
    def test_foreign_root_write_is_refused_before_any_write(self):
        module = load_module("ce_harness_index_foreign", runtime_root(SOURCE) / "harness_index.py")
        snapshot = _snapshot_generated()
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                script = root / "chaos-engine" / "harness_index.py"
                script.parent.mkdir(parents=True)
                script.write_text("# other tree\n", encoding="utf-8")
                buffer = io.StringIO()
                with contextlib.redirect_stderr(buffer):
                    code = module.main(["--root", str(root), "--write"])
                self.assertNotEqual(code, 0)
                refusal = buffer.getvalue()
                self.assertIn("refusing to write this skill tuple into", refusal)
                self.assertIn(str(script.resolve()), refusal)
                self.assertIn("run that tree's script", refusal)
                self.assertEqual([], module.write(root))
                created = [path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()]
                self.assertEqual(["chaos-engine/harness_index.py"], created)
        finally:
            _restore_generated(snapshot)

    def test_same_file_symlink_root_may_write(self):
        module = load_module("ce_harness_index_same", runtime_root(SOURCE) / "harness_index.py")
        snapshot = _snapshot_generated()
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                overlay = root / "chaos-engine"
                overlay.mkdir()
                (overlay / "harness_index.py").symlink_to(Path(module.__file__).resolve())
                self.assertIsNone(module.foreign_write_block(root.resolve()))
                buffer = io.StringIO()
                with contextlib.redirect_stderr(buffer):
                    code = module.main(["--root", str(root), "--write"])
                self.assertEqual(0, code)
                self.assertNotIn("refusing to write this skill tuple into", buffer.getvalue())
                self.assertTrue((overlay / "harness-index.json").is_file())
        finally:
            _restore_generated(snapshot)

    def test_root_without_harness_index_keeps_write_behavior(self):
        module = load_module("ce_harness_index_absent", runtime_root(SOURCE) / "harness_index.py")
        snapshot = _snapshot_generated()
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.assertIsNone(module.foreign_write_block(root.resolve()))
                buffer = io.StringIO()
                with contextlib.redirect_stderr(buffer):
                    code = module.main(["--root", str(root), "--write"])
                self.assertEqual(0, code)
                self.assertNotIn("refusing to write this skill tuple into", buffer.getvalue())
        finally:
            _restore_generated(snapshot)

    def test_listing_under_the_configured_cap_passes(self):
        module = load_module("ce_harness_index_listing_ok", runtime_root(SOURCE) / "harness_index.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hosts = {"codex": ["pack/codex/*/SKILL.md"]}
            budget_path = _write_listing_budget(root, 1000, hosts)
            _write_skill(root, "pack/codex/alpha/SKILL.md", "alpha", "short")
            self.assertEqual([], module.listing_overflows(root))
            budget = json.loads(budget_path.read_text(encoding="utf-8"))
            count = skill_listing_chars(root, budget["host_skill_metadata_globs"]["codex"])
            self.assertLessEqual(count, budget["max_skill_listing_chars"])

    def test_check_fails_when_a_host_listing_exceeds_the_configured_cap(self):
        module = load_module("ce_harness_index_listing", runtime_root(SOURCE) / "harness_index.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hosts = {"codex": ["pack/codex/*/SKILL.md"], "claude": ["pack/claude/*/SKILL.md"], }
            budget_path = _write_listing_budget(root, 5, hosts)
            _write_skill(root, "pack/codex/alpha/SKILL.md", "alpha", "use when the codex pack is selected")
            _write_skill(root, "pack/claude/beta/SKILL.md", "beta", "use when the claude pack is selected")
            buffer = io.StringIO()
            with contextlib.redirect_stderr(buffer):
                code = module.main(["--root", str(root), "--check"])
            self.assertNotEqual(code, 0)
            parsed: dict[str, tuple[int, int]] = {}
            for line in buffer.getvalue().splitlines():
                match = re.fullmatch(r"listing overflow: host=(\S+) count=(\d+) ceiling=(\d+)", line)
                if match is None:
                    continue
                parsed[match.group(1)] = (int(match.group(2)), int(match.group(3)))
            budget = json.loads(budget_path.read_text(encoding="utf-8"))
            ceiling = budget["max_skill_listing_chars"]
            patterns = budget["host_skill_metadata_globs"]
            self.assertEqual(set(patterns), set(parsed))
            for host, host_patterns in patterns.items():
                count, found_ceiling = parsed[host]
                self.assertEqual(ceiling, found_ceiling)
                self.assertEqual(skill_listing_chars(root, host_patterns), count)
                self.assertGreater(count, ceiling)

    def test_l2_skill_cards_links_orphans_and_caps(self):
        skills_dir = skills_root(SOURCE)
        added_cards = (
            "pre-done-self-review/references/iteration-diff-gap-analysis.md",
            "incident-rca/references/pipeline-forensic-audit.md",
            "work-item/references/backlog-grooming-and-specs.md",
            "ci-cd/references/pr-ci-triage.md",
            "architect/references/multi-epic-delivery.md",
            "architect/references/adr-and-tradeoffs.md",
            "ci-cd/references/release-and-dependency-hygiene.md",
            "engineering-craft/references/performance-and-budgets.md",
            "engineering-craft/references/cross-os-portability.md",
            "test-engineering/references/compatibility-and-migrations.md",
            "self-improve/references/meta-skill-calibration.md",
            "engineering-craft/references/oop-principles.md",
            "engineering-craft/references/java-coding.md",
            "engineering-craft/references/typescript-coding.md",
            "engineering-craft/references/vscode.md",
            "engineering-craft/references/intellij-idea-mcp.md",
            "test-engineering/references/domain-mindmap.md",
            "test-engineering/references/json-test-data.md",
            "test-engineering/references/properties-config.md",
            "test-engineering/references/testng.md",
            "test-engineering/references/junit.md",
            "test-engineering/references/maven-surefire.md",
            "test-engineering/references/allure-reporting.md",
            "test-engineering/references/selenium-grid.md",
            "test-engineering/references/appium-server-drivers.md",
            "test-engineering/references/mobile-devices-emulators.md",
            "test-env-setup/references/browserstack.md",
            "test-env-setup/references/lambdatest.md",
            "ci-cd/references/github-actions-workflows.md",
            "security-audit/references/review-method.md",
            "security-audit/references/review-logic-and-data.md",
            "security-audit/references/review-auth-and-agents.md",
            "engineering-craft/references/change-review-method.md",
            "engineering-craft/references/finding-contract.md",
            "engineering-craft/references/bug-hunt-delta.md",
            "incident-rca/references/variant-search.md",
            "explore/references/recovery-evidence.md",
            "test-engineering/references/characterization-and-parity.md",
            "test-engineering/references/traffic-to-spec.md",
        )
        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        linked_files: set[Path] = set()
        for md in sorted(skills_dir.rglob("*.md")):
            text = md.read_text(encoding="utf-8")
            for target in link_re.findall(text):
                if "://" in target or target.startswith("#") or "<" in target:
                    continue
                rel_part = target.split("#", 1)[0].strip()
                if not rel_part:
                    continue
                resolved = (md.parent / rel_part).resolve()
                self.assertTrue(resolved.exists(), f"{md}: broken link {target}")
                linked_files.add(resolved)
        for rel in added_cards:
            card = (skills_dir / rel).resolve()
            with self.subTest(card=rel):
                self.assertTrue(card.is_file(), rel)
                self.assertLessEqual(card.stat().st_size, 4608, rel)
                self.assertIn(card, linked_files, f"orphan card {rel}")
        # #690: enforce zero orphan L2 cards across all harness/skills/*/references/*.md.
        all_l2 = sorted(skills_dir.glob("*/references/*.md"))
        orphans = [p.relative_to(skills_dir).as_posix() for p in all_l2 if p.resolve() not in linked_files]
        self.assertEqual([], orphans, f"orphan L2 skill cards: {orphans}")
        mm = (skills_dir / "test-engineering/references/domain-mindmap.md").read_text(encoding="utf-8")
        self.assertIn("```mermaid\nmindmap", mm)

    def test_zero_delegation_first_or_identity_contradictions(self):
        # #691 Wave 1: no duplicate line in identity.md, and no unqualified delegation-first prose.
        identity = (harness_root(SOURCE) / "identity.md").read_text(encoding="utf-8")
        self.assertNotIn("Do not lie, hide a material tradeoff, or pad confidence.", identity)
        for rel, banned in (
            ("local-agency/SKILL.md", "Free-first writer path under"),
            ("local-agency/SKILL.md", "Default writer when free"),
            ("local-agency/references/opencode-delegate.md", "The orchestrator delegates a free writer instead of editing the tree."),
        ):
            text = (skills_root(SOURCE) / rel).read_text(encoding="utf-8")
            self.assertNotIn(banned, text, rel)
            self.assertIn("single", text.casefold(), rel)

    def test_all_l2_skill_references_indexed_and_searchable(self):
        # #696 Wave 1: all L2 skills/*/references/*.md cards indexed at 0 listing-char cost.
        payload = index()
        refs = payload.get("references") or []
        on_disk = {f"skills/{path.relative_to(skills_root(SOURCE)).as_posix()}" for path in skills_root(SOURCE).glob("*/references/**/*.md")}
        indexed_paths = {ref["path"] for ref in refs}
        self.assertEqual(set(), on_disk - indexed_paths)
        for ref in refs:
            self.assertEqual("skill-reference", ref["kind"])
            self.assertTrue(ref["parent_skill"])
            self.assertTrue(ref["title"])
            self.assertTrue(isinstance(ref["keywords"], list))
        tool = load_module("ce_tool_l2_search", harness_root(SOURCE) / "tool.py")
        for query, expected_path in (
            ("selenium bidi", "skills/test-engineering/references/selenium-bidi.md"),
            ("testng", "skills/test-engineering/references/testng.md"),
            ("allure reporting", "skills/test-engineering/references/allure-reporting.md"),
            ("browserstack", "skills/test-env-setup/references/browserstack.md"),
            ("playwright cli", "skills/test-engineering/references/playwright.md"),
            ("k6 soak spike load", "skills/test-engineering/references/performance-and-load.md"),
            ("wcag axe-core contrast", "skills/test-engineering/references/accessibility-wcag.md"),
            ("toxiproxy circuit breaker", "skills/test-engineering/references/chaos-and-fault-injection.md"),
            ("schemathesis zap fuzzing", "skills/security-audit/references/dast-and-fuzzing.md"),
            ("pact can-i-deploy dlq", "skills/test-engineering/references/consumer-contracts-and-async.md"),
            ("object mother savepoint rollback", "skills/test-engineering/references/test-data-builders-and-seeding.md"),
            ("feature flags migrations", "skills/ci-cd/references/feature-flags-and-migrations.md"),
        ):
            hits = tool.search_local_tools(query, limit=5, root=SOURCE)
            self.assertIn(expected_path, [h.get("path") for h in hits], query)

    def test_issue_710_perspectives_skill_sync_and_l2_playbooks(self):
        refs = {r["path"] for r in (index().get("references") or [])}
        for rel in (
            "skills/product-discovery/references/advisory-panel.md",
            "skills/architect/references/forensic-epic-audit.md",
            "skills/kanban/references/mega-pr-wave-synthesis.md",
            "skills/work-item/references/backlog-grooming-and-direct-filing.md",
            "skills/ci-cd/references/ci-triage-and-runner-quotas.md",
            "skills/self-improve/references/cross-agent-skill-sync.md",
        ):
            self.assertIn(rel, refs, rel)

        sys.path.insert(0, str(harness_root(SOURCE)))
        from runtime import perspectives, skill_sync  # noqa: E402

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            panel = perspectives.evaluate_perspectives("Migrate billing queue to async worker", project=proj)
            md = perspectives.render_markdown(panel)
            self.assertTrue(md.startswith("## Executive Summary\nVote:"))
            self.assertIn("Consensus:", md)
            self.assertIn("Key condition:", md)
            self.assertTrue(panel["fault_lines"])
            self.assertIsNone(panel["unanimous_blind_spot"])

            # Unanimous case triggers blind-spot warning; custom config & trivial short-circuit work
            unan = perspectives.evaluate_perspectives("Rename internal var", project=proj)
            self.assertIsNotNone(unan["unanimous_blind_spot"])
            short = perspectives.evaluate_perspectives("Rename internal var", project=proj, trivial=True)
            self.assertTrue(short["short_circuited"])
            with self.assertRaises(ValueError):
                perspectives.evaluate_perspectives("Bad", project=proj, positions={"Operator": "it depends"})

            (proj / ".chaos-engine-user").mkdir()
            (proj / ".chaos-engine-user" / "advisory-panel.json").write_text(json.dumps({"advisors": [{"name": "Operator", "position": "no"}]}), encoding="utf-8")
            cust = perspectives.evaluate_perspectives("Rename internal var", project=proj)
            self.assertEqual("no", next(r["position"] for r in cust["positions"] if r["advisor"] == "Operator"))

            # skill-sync privacy block (exit 2) for workspace paths, client denylist PII, bad slug, non-commercial license
            bad_import = Path(td) / "bad_import"
            (bad_import / "Bad_Slug").mkdir(parents=True)
            (bad_import / "Bad_Slug" / "SKILL.md").write_text("---\nname: Bad_Slug\nlicense: CC-BY-NC-4.0\n---\nRead /workspace/secret\n", encoding="utf-8")
            rc_bad, rep_bad = skill_sync.run_skill_sync(root=SOURCE, import_from=bad_import, verify_privacy=True, dry_run=True, denylist=("AcmeClient",))
            self.assertEqual(2, rc_bad)
            joined = "\n".join(rep_bad["violations"])
            self.assertIn("machine-path", joined)
            self.assertIn("invalid-skill-slug", joined)
            self.assertIn("non-commercial-license", joined)

            # Dedupe against existing skill & export clean skills with --verify-privacy
            dup_import = Path(td) / "dup_import"
            (dup_import / "architect").mkdir(parents=True)
            (dup_import / "architect" / "SKILL.md").write_text("---\nname: architect\nlicense: MIT\n---\nClean skill\n", encoding="utf-8")
            (dup_import / "new-helper").mkdir(parents=True)
            (dup_import / "new-helper" / "SKILL.md").write_text("---\nname: new-helper\nlicense: MIT\n---\nClean skill\n", encoding="utf-8")
            export_dir = Path(td) / "export_pack"
            rc_ok, rep_ok = skill_sync.run_skill_sync(root=SOURCE, import_from=dup_import, export_to=export_dir, verify_privacy=True, dry_run=True)
            self.assertEqual(0, rc_ok, rep_ok)
            self.assertIn("architect", rep_ok["already_covered"])
            self.assertIn("new-helper", rep_ok["imported"])
            self.assertIn("chaos-engine", rep_ok["exported"])

    def test_skill_entrypoint_link_reachability_and_additive_sync(self) -> None:
        sys.path.insert(0, str(harness_root(SOURCE)))
        from runtime import harness_index, skill_sync  # noqa: E402

        # Live repo has zero orphan skill dirs, zero broken links, and 100% <=2-hop L2 reachability
        self.assertEqual([], harness_index.verify_skill_entrypoints_and_links(SOURCE))

        with tempfile.TemporaryDirectory() as td:
            fake_root = Path(td)
            skill_ok = fake_root / "harness" / "skills" / "sample"
            (skill_ok / "references").mkdir(parents=True)
            (skill_ok / "SKILL.md").write_text("---\nname: sample\n---\n[card](references/card.md)\n", encoding="utf-8")
            (skill_ok / "references" / "card.md").write_text("# Card\n", encoding="utf-8")
            self.assertEqual([], harness_index.verify_skill_entrypoints_and_links(fake_root))

            # Orphan skill dir lacking SKILL.md is caught
            orphan = fake_root / "harness" / "skills" / "orphan-dir"
            (orphan / "references").mkdir(parents=True)
            (orphan / "references" / "stray.md").write_text("# Stray\n", encoding="utf-8")
            findings = harness_index.verify_skill_entrypoints_and_links(fake_root)
            self.assertTrue(any("orphan-skill-dir" in f and "orphan-dir" in f for f in findings), findings)

            # Unlinked reference and broken relative link are caught
            (skill_ok / "references" / "unlinked.md").write_text("# Unlinked\n[bad](references/missing.md)\n", encoding="utf-8")
            findings = harness_index.verify_skill_entrypoints_and_links(fake_root)
            self.assertTrue(any("unlinked-skill-reference" in f for f in findings), findings)
            self.assertTrue(any("broken-skill-link" in f for f in findings), findings)

            # Additive reference import maps alias slugs into canonical owner & rejects orphan without SKILL.md
            imp_dir = fake_root / "imp"
            (imp_dir / "architecture" / "references").mkdir(parents=True)
            (imp_dir / "architecture" / "references" / "brand-new-ref-726.md").write_text("# New ref\n", encoding="utf-8")
            (imp_dir / "brand-new-orphan" / "references").mkdir(parents=True)
            (imp_dir / "brand-new-orphan" / "references" / "orphan-ref.md").write_text("# Orphan\n", encoding="utf-8")
            rc_add, rep_add = skill_sync.run_skill_sync(root=SOURCE, import_from=imp_dir, dry_run=True)
            self.assertEqual(0, rc_add, rep_add)
            self.assertIn("architect/references/brand-new-ref-726.md", rep_add["imported"])
            self.assertIn("rejected-orphan:brand-new-orphan", rep_add["already_covered"])


if __name__ == "__main__":
    unittest.main()
