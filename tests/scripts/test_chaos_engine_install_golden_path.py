"""Golden path calls the shipped installer CLI."""
from __future__ import annotations
from tests.support import ROOT, installer_entry
import subprocess
import sys
import unittest
class InstallGoldenPathTests(unittest.TestCase):
    def test_install_help_exits_zero_and_offers_dry_run(self) -> None:
        completed = subprocess.run([sys.executable, str(installer_entry(ROOT, "install.py")), "install", "--help"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=60, )
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("--dry-run", completed.stdout)
        self.assertIn("--offline", completed.stdout)
if __name__ == "__main__":
    unittest.main()
