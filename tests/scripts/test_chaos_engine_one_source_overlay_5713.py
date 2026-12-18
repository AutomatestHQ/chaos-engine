"""One source-controlled harness tree; generated overlay; origin gitignore (#5713)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path

from tests.scripts.test_validate_chaos_engine_readme import copy_checkout, _ignore_repo_copy

import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import install_doc, installer_entry, references_root, runtime_root  # noqa: E402
HOSTS = runtime_root(ROOT) / "hosts.py"
INSTALL = installer_entry(ROOT, "install.py")
INVENTORY = ROOT / "scripts/ci/skill_inventory.py"
OVERLAY_TEMP = ROOT / "scripts/ci/overlay_in_temp.py"


def _copy_origin_tree(destination: Path) -> None:
    copy_checkout(ROOT, destination, ignore=_ignore_repo_copy)


def load(path: Path, name: str):
    specification = importlib.util.spec_from_file_location(name, path)
    if specification is None or specification.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class OneSourceOverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hosts = load(HOSTS, "ce_hosts_5713")
        # The port left these paths behind. Inventory has no module in this
        # checkout; the overlay helper lives under tests/scripts/.
        cls.inventory = load(INVENTORY, "ce_skill_inventory_5713") if INVENTORY.is_file() else None
        overlay_path = OVERLAY_TEMP if OVERLAY_TEMP.is_file() else ROOT / "tests/scripts/overlay_in_temp.py"
        cls.overlay = load(overlay_path, "ce_overlay_temp_5713")

    def test_adopter_gitignore_runtime_does_not_force_include_overlay(self):
        """Install dir is local; RUNTIME no longer allowlists `.chaos-engine/` (#5839)."""
        text = self.hosts.gitignore_content(None).decode("utf-8")
        runtime = text.split(self.hosts.GITIGNORE_END, 1)[0]
        self.assertNotIn("!.chaos-engine/", runtime)
        self.assertNotIn("!.chaos-engine/**", runtime)
        self.assertIn(".chaos-engine/**/__pycache__/", runtime)
        self.assertIn("!.agents/", text)
        self.assertIn(self.hosts.GITIGNORE_START, text)
        self.assertIn(self.hosts.GITIGNORE_END, text)
        self.assertNotIn(self.hosts.ORIGIN_OVERLAY_START, text)

    def test_installer_preserves_origin_extra_ignore_after_ce_block(self):
        extra = (f"{self.hosts.ORIGIN_OVERLAY_START}\n" ".chaos-engine/\n" f"{self.hosts.ORIGIN_OVERLAY_END}\n")
        before = self.hosts.gitignore_content(None) + extra.encode()
        after = self.hosts.gitignore_content(before).decode("utf-8")
        self.assertIn(self.hosts.ORIGIN_OVERLAY_START, after)
        self.assertGreater(after.index(self.hosts.ORIGIN_OVERLAY_START), after.index(self.hosts.GITIGNORE_END))
        self.assertIn(".chaos-engine/", after.split(self.hosts.GITIGNORE_END, 1)[1])

    def test_origin_gitignore_extra_ignore_is_after_ce_block(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".chaos-engine/", text)
        self.assertNotIn("!.chaos-engine/", text)
        self.assertNotIn("!.chaos-engine/**", text)
        if self.hosts.GITIGNORE_END in text and self.hosts.ORIGIN_OVERLAY_START in text:
            self.assertGreater(text.index(self.hosts.ORIGIN_OVERLAY_START), text.index(self.hosts.GITIGNORE_END))
            runtime = text.split(self.hosts.GITIGNORE_END, 1)[0]
            self.assertNotIn("!.chaos-engine/", runtime)
            overlay = text.split(self.hosts.ORIGIN_OVERLAY_START, 1)[1]
            self.assertIn(".chaos-engine/", overlay.split(self.hosts.ORIGIN_OVERLAY_END, 1)[0])

    def test_origin_does_not_track_generated_overlay(self):
        result = subprocess.run(  # nosec B607 - fixed git argv against this checkout.
            ["git", "ls-files", "--", ".chaos-engine", ".agents", ".claude",
             ".claude-plugin", ".codex", ".gemini", ".grok/hooks",
             ".github/skills", ".github/hooks", "plugins/chaos-engine",
             "plugins/caveman", "plugins/ponytail", "agent-plugins/chaos-engine"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        tracked = [line for line in result.stdout.splitlines() if line]
        allowed = {"agent-plugins/chaos-engine/CHANGELOG.md", "agent-plugins/chaos-engine/COMPATIBILITY.md", ".agents/skills/README.md", ".claude-plugin/marketplace.json", }
        self.assertEqual(set(tracked) - allowed, set())

    def test_marker_bodies_are_policy_identical(self):
        errors = self.hosts.competing_policy_errors(ROOT)
        self.assertEqual(errors, [])

    def test_mutated_agents_marker_is_policy_drift(self):
        rules = load(runtime_root(ROOT) / "rules_source.py", "ce_rules_source_5713")
        self.assertEqual([], rules.policy_drift())
        self.assertEqual([], self.hosts.competing_policy_errors(ROOT))
        agents = ROOT / "AGENTS.md"
        original = agents.read_bytes()
        mutated = original.replace(b"Before every task", b"Before some tasks", 1)
        self.assertNotEqual(original, mutated)
        try:
            agents.write_bytes(mutated)
            self.assertIn("AGENTS.md: policy sentence drifted", rules.policy_drift())
            self.assertIn("AGENTS.md: policy sentence drifted", self.hosts.competing_policy_errors(ROOT))
        finally:
            agents.write_bytes(original)
        with _TD() as temporary:
            project = Path(temporary)
            (project / "AGENTS.md").write_text(self.hosts.instruction_block().replace("Before every task", "Before some tasks", 1), encoding="utf-8")
            (project / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
            self.assertIn("AGENTS.md: policy sentence drifted", self.hosts.competing_policy_errors(project))
            self.assertEqual([], rules.policy_drift())
            self.assertEqual([], self.hosts.competing_policy_errors(ROOT))

    def test_claude_md_has_no_graphify_essay(self):
        text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertNotIn("graphify-out/", text)
        # The repository CLAUDE.md is a one-line import of the single AGENTS.md root.
        self.assertEqual("@AGENTS.md", text.strip())

    def test_skill_inventory_passes_on_source_tree(self):
        if self.inventory is None:
            self.skipTest("skill inventory module is not in this tree")
        errors = self.inventory.validate_skill_inventory(ROOT)
        self.assertEqual(errors, [])

    def test_skill_inventory_fails_orphan_and_divergent(self):
        if self.inventory is None:
            self.skipTest("skill inventory module is not in this tree")
        with _TD() as temporary:
            root = Path(temporary)
            skill = root / "chaos-engine/skills/chaos-engine/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("canonical\n", encoding="utf-8")
            overlay = root / ".chaos-engine/skills/chaos-engine/SKILL.md"
            overlay.parent.mkdir(parents=True)
            overlay.write_text("divergent\n", encoding="utf-8")
            orphan = root / ".agents/skills/orphan-skill/SKILL.md"
            orphan.parent.mkdir(parents=True)
            orphan.write_text("orphan\n", encoding="utf-8")
            plugin = root / "plugins/chaos-engine/skills/chaos-engine/SKILL.md"
            plugin.parent.mkdir(parents=True)
            plugin.write_text("plugin-divergent\n", encoding="utf-8")
            merged = root / "chaos-engine/shaft-skills/SKILL.md"
            merged.parent.mkdir(parents=True)
            merged.write_text("merged\n", encoding="utf-8")
            errors = self.inventory.validate_skill_inventory(root)
            codes = {item["code"] for item in errors}
            self.assertIn("skill-body-divergent", codes)
            self.assertIn("skill-orphan", codes)
            self.assertIn("skill-product-pack", codes)

    def test_ensure_overlay_does_not_mutate_origin_readme(self):
        with _TD() as temporary:
            root = Path(temporary)
            _copy_origin_tree(root / "chaos-engine")
            readme = root / ".agents/skills/README.md"
            readme.parent.mkdir(parents=True)
            readme.write_text("origin harness map\n", encoding="utf-8")
            overlay_root = self.overlay.ensure_overlay(root)
            self.assertNotEqual(overlay_root, root)
            self.assertFalse((root / ".agents/skills/chaos-engine/SKILL.md").is_file())
            self.assertEqual(readme.read_text(encoding="utf-8"), "origin harness map\n")
            self.assertTrue((overlay_root / ".agents/skills/chaos-engine/SKILL.md").is_file())
            self.overlay.cleanup_overlay(overlay_root)

    def test_empty_project_tracks_generated_overlay(self):
        with _TD() as temporary:
            project = Path(temporary) / "empty"
            project.mkdir()
            subprocess.run(["git", "init"], cwd=project, check=True, capture_output=True)  # nosec B607 - fixed git argv in a temp repo.
            installer = load(INSTALL, "ce_install_5713")
            installer.install_with_dependencies(project, ROOT, "0" * 40, provisioner=lambda *_a, **_k: None)
            ignored = subprocess.run(  # nosec B607 - fixed git argv in a temp repo.
                ["git", "check-ignore", "-v", ".chaos-engine/skills/chaos-engine/SKILL.md"],
                cwd=project,
                capture_output=True,
                text=True,
            )
            detail = ignored.stdout + ignored.stderr
            # RUNTIME no longer force-includes `.chaos-engine/`; adopters may
            # still track it when nothing ignores the install tree (#5839).
            self.assertNotEqual(0, ignored.returncode, detail)
            subprocess.run(["git", "add", "-A"], cwd=project, check=True, capture_output=True)  # nosec B607 - fixed git argv in a temp repo.
            listed = subprocess.run(  # nosec B607 - fixed git argv in a temp repo.
                ["git", "ls-files"],
                cwd=project,
                check=True,
                capture_output=True,
                text=True,
            )
            for relative in (".chaos-engine/skills/chaos-engine/SKILL.md", ".agents/skills/chaos-engine/SKILL.md", ".claude/skills/chaos-engine/SKILL.md"):
                self.assertIn(relative, listed.stdout, listed.stdout)
            gitignore = (project / ".gitignore").read_text(encoding="utf-8")
            self.assertNotIn(self.hosts.ORIGIN_OVERLAY_START, gitignore)

    def test_overlay_in_temp_materializes_skill(self):
        overlay_root = self.overlay.materialize_overlay(ROOT, copy_pom=True)
        try:
            skill = overlay_root / ".chaos-engine/skills/chaos-engine/SKILL.md"
            self.assertTrue(skill.is_file(), skill)
            mcp = (overlay_root / ".mcp.json").read_text(encoding="utf-8")
            self.assertIn("mcpServers", mcp)
            if (ROOT / "pom.xml").is_file():
                self.assertIn("maven-tools-mcp", mcp)
                self.assertTrue((overlay_root / "pom.xml").is_file())
        finally:
            self.overlay.cleanup_overlay(overlay_root)

    def test_extra_load_outside_marker_is_competing_policy(self):
        with _TD() as temporary:
            project = Path(temporary)
            block = self.hosts.instruction_block(".chaos-engine")
            (project / "AGENTS.md").write_text(block, encoding="utf-8")
            (project / "CLAUDE.md").write_text("Load [ChaosEngine](.claude/skills/chaos-engine/SKILL.md)\n" + block, encoding="utf-8")
            (project / "GEMINI.md").write_text(block, encoding="utf-8")
            errors = self.hosts.competing_policy_errors(project)
            self.assertTrue(any("extra ChaosEngine Load" in item for item in errors))

    def test_install_docs_path_table(self):
        text = install_doc(ROOT).read_text(encoding="utf-8")
        self.assertIn("Source vs generated paths", text)
        for name in ("chaos-engine/", ".chaos-engine/", ".agents/", ".claude/", ".codex/", ".gemini/", ".grok/", ".github/skills/", "plugins/chaos-engine/", "AGENTS.md", "CLAUDE.md", "GEMINI.md"):
            self.assertIn(name, text)

    def test_kanban_is_default_method(self):
        text = (references_root(ROOT) / "process-owner-scrum-master.md").read_text(encoding="utf-8")
        self.assertIn("Kanban", text)
        self.assertIn("process-owner is the role name", text.casefold())
        self.assertIn("alias only when the user explicitly asks", text.casefold())
        self.assertNotIn("is the process owner and Scrum-master", text)

    def test_root_pom_still_is_reactor_aggregator(self):
        pom = ROOT / "pom.xml"
        if not pom.is_file():
            self.assertFalse(pom.exists())
            return
        text = pom.read_text(encoding="utf-8")
        self.assertIn("<packaging>pom</packaging>", text)
        self.assertIn("reactor aggregator", text)


class OriginTreeCopyTests(unittest.TestCase):
    def test_root_temp_directory_is_left_out_of_the_origin_copy(self):
        """A live repo-root tmp directory must not be copied. Nested tmp names stay."""
        with tempfile.TemporaryDirectory(dir=ROOT) as root_tmp, tempfile.TemporaryDirectory(dir=ROOT / "tests", prefix="tmp") as nested_tmp:
            root_name = Path(root_tmp).name
            nested_name = Path(nested_tmp).name
            self.assertTrue(root_name.startswith("tmp"), root_name)
            self.assertTrue(nested_name.startswith("tmp"), nested_name)
            with _TD() as temporary:
                copied = Path(temporary) / "chaos-engine"
                _copy_origin_tree(copied)
                self.assertTrue((copied / "tests" / nested_name).is_dir(), nested_name)
                self.assertFalse((copied / root_name).exists(), root_name)


if __name__ == "__main__":
    unittest.main()
