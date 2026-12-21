"""Router contract reads host files through the shared helper."""

from __future__ import annotations

import unittest

from tests.scripts.ce_host_files import host_file_text

class AgentRouterContractTest(unittest.TestCase):
    def test_rendered_host_skill_is_readable(self) -> None:
        text = host_file_text(".agents/skills/chaos-engine/SKILL.md")
        self.assertTrue(text)

if __name__ == "__main__":
    unittest.main()
