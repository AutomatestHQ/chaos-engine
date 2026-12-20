"""Golden path calls the shipped installer CLI."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry  # noqa: E402

class InstallGoldenPathTests(unittest.TestCase):
    def test_install_help_exits_zero_and_offers_dry_run(self) -> None:
        completed = subprocess.run([sys.executable, str(installer_entry(ROOT, "install.py")), "install", "--help"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=60, )
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("--dry-run", completed.stdout)
        self.assertIn("--offline", completed.stdout)

if __name__ == "__main__":
    unittest.main()
