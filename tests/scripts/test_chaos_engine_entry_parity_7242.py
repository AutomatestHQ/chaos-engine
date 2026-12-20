"""#7242 chunk 1: host entry files are pointers to one canonical set, never restated policy.

Copilot Chat on github.com reads only .github/copilot-instructions.md, so that file keeps
the managed ChaosEngine block; everything else in it must be a pointer to AGENTS.md.
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import harness_root, runtime_root, skills_root, tool_entry  # noqa: E402
HOSTS = runtime_root(ROOT) / "hosts.py"


def load(path: Path, name: str):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def outside_block(text: str, start: str, end: str) -> list[str]:
    if start in text:
        text = text[: text.index(start)] + text[text.index(end) + len(end):]
    return [line.strip() for line in text.splitlines() if line.strip()]


class EntryParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hosts = load(HOSTS, "ce_hosts_7242")

    def test_fresh_import_pointers_are_exactly_one_import(self):
        for relative in self.hosts.IMPORT_POINTER_FILES:
            self.assertEqual(b"@AGENTS.md\n", self.hosts.import_pointer_instruction(None, relative=relative), relative, )

    def test_fresh_copilot_file_is_only_the_managed_block(self):
        merged = self.hosts.merge_instruction(None, self.hosts.copilot_instruction_block(), relative=".github/copilot-instructions.md", ).decode()
        self.assertEqual([], outside_block(merged, self.hosts.START, self.hosts.END))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_tracked_pointer_files_do_not_restate_policy.

    def test_ethics_card_is_in_bot_entry_and_linked_from_core_card(self):
        tool = load(tool_entry(ROOT), "ce_tool_7242")
        self.assertIn("companions/ethics-card.md", tool.CORE_ENTRY_FILES)
        card = harness_root(ROOT) / "companions/ethics-card.md"
        # #7983: the card cap is 1024 bytes so the person-only bullets fit.
        self.assertLess(len(card.read_bytes()), 1024)
        self.assertIn("references/ethical-conduct.md", card.read_text(encoding="utf-8"))
        core = (skills_root(ROOT) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("companions/ethics-card.md", core)


# assert-justified: #684 remove SHAFT_ENGINE-only ShaftSkillsEntryLinkTest referencing absent shaft-skills tree.
if __name__ == "__main__":
    unittest.main()
