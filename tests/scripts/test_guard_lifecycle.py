"""Lifecycle guard reads host files through the shared helper."""

from __future__ import annotations

import unittest

from tests.scripts.ce_host_files import host_file_text

class GuardLifecycleTest(unittest.TestCase):
    def test_rendered_claude_settings_are_readable(self) -> None:
        text = host_file_text(".claude/settings.json")
        self.assertTrue(text)

if __name__ == "__main__":
    unittest.main()
