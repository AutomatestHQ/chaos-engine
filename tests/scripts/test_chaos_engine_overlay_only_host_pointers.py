"""Generated host pointers always name the installed overlay (#5727)."""
from __future__ import annotations
from tests.support import ROOT, _TD, load_path_nr as load, runtime_root, _wt
import unittest
from pathlib import Path
HOSTS = runtime_root(ROOT) / "hosts.py"
class OverlayOnlyHostPointerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hosts = load(HOSTS, "ce_hosts_5727")
    def test_guidance_tree_is_overlay_on_origin_checkout(self):
        self.assertEqual(".chaos-engine", self.hosts.guidance_tree(ROOT))
        self.assertEqual(".chaos-engine", self.hosts.guidance_tree(None))
    def test_instruction_block_ignores_source_tree_name(self):
        block = self.hosts.instruction_block("chaos-engine")
        self.assertIn(".chaos-engine/skills/chaos-engine/SKILL.md", block)
        self.assertIn("`.chaos-engine/tool.py`", block)
        self.assertNotIn("(chaos-engine/", block)
        self.assertNotIn("`chaos-engine/tool.py`", block)
    def test_copilot_rewrite_does_not_mangle_nested_skill_segment(self):
        block = self.hosts.copilot_instruction_block()
        self.assertIn("../AGENTS.md", block)
        self.assertLessEqual(len(block.splitlines()), 10)
        self.assertNotIn("SKILL.md", block)
        self.assertNotIn("skills/../chaos-engine", block)
        self.assertNotIn("../chaos-engine/", block.replace("../.chaos-engine/", ""))
    def test_origin_style_markers_share_one_normalized_policy(self):
        with _TD() as temporary:
            project = Path(temporary)
            agents = self.hosts.instruction_block()
            copilot = self.hosts.copilot_instruction_block()
            _wt(project / "AGENTS.md", agents)
            _wt(project / "CLAUDE.md", agents)
            _wt(project / "GEMINI.md", agents)
            github = project / ".github"
            github.mkdir()
            _wt(github / "copilot-instructions.md", copilot)
            self.assertEqual([], self.hosts.competing_policy_errors(project))
    def test_desired_content_on_source_checkout_writes_overlay_pointers(self):
        with _TD() as temporary:
            project = Path(temporary)
            skill = project / "chaos-engine/skills/chaos-engine/SKILL.md"
            skill.parent.mkdir(parents=True)
            _wt(skill, "canonical\n")
            profile = project / "shaft-skills/ce-pack/entrypoint.md"
            profile.parent.mkdir(parents=True)
            _wt(profile, "profile\n")
            _wt(profile.with_name("profile.json"), '{"name": "shaft"}\n')
            before = {key: None for key in self.hosts.managed_paths()}
            after = self.hosts.desired_content(before, maven_runtime=None, project_name="probe", project=project, )
            agents = after["AGENTS.md"].decode("utf-8")
            copilot = after[".github/copilot-instructions.md"].decode("utf-8")
            adapter = after[".agents/skills/chaos-engine/SKILL.md"].decode("utf-8")
            self.assertIn(".chaos-engine/skills/chaos-engine/SKILL.md", agents)
            self.assertNotIn("(chaos-engine/", agents)
            self.assertIn("../AGENTS.md", copilot)
            self.assertLessEqual(len(copilot.splitlines()), 10)
            self.assertNotIn("SKILL.md", copilot)
            self.assertNotIn("skills/../chaos-engine", copilot)
            self.assertIn("../../../.chaos-engine/skills/chaos-engine/SKILL.md", adapter)
            self.assertIn("packs/shaft/entrypoint.md", adapter)
if __name__ == "__main__":
    unittest.main()
