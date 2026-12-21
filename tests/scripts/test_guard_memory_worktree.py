"""Memory worktree guard reads host files through the shared helper."""

from __future__ import annotations

import unittest

from tests.scripts.ce_host_files import host_file_text

class GuardMemoryWorktreeTest(unittest.TestCase):
    def test_rendered_codex_config_is_readable(self) -> None:
        text = host_file_text(".codex/config.toml")
        self.assertTrue(text)

if __name__ == "__main__":
    unittest.main()
