"""`install --commit HEAD` names the real problem instead of 'source record is invalid'."""
from __future__ import annotations
from tests.support import ROOT, _TD, installer_entry
import subprocess  # nosec B404 - runs the repository's own installer with fixed arguments
import sys
import unittest
class InstallCommitRefTest(unittest.TestCase):
    def run_install(self, commit: str) -> subprocess.CompletedProcess[str]:
        with _TD() as project:
            return subprocess.run(  # nosec B603 - fixed argv
                [sys.executable, str(installer_entry(ROOT, "install.py")), "install", "--project", project, "--source", str(ROOT), "--commit", commit, "--skip-tools"],
                capture_output=True, text=True, timeout=120, check=False)
    def test_symbolic_ref_is_refused_with_the_fix(self):
        result = self.run_install("HEAD")
        output = result.stdout + result.stderr
        self.assertNotEqual(0, result.returncode)
        self.assertTrue("hex sha" in output.casefold() or "40-hex" in output.casefold(), msg=output, )
        self.assertIn("git rev-parse HEAD", output)
        self.assertIn("HEAD is not accepted", output)
        self.assertNotIn("source record is invalid", output)
    def test_unresolvable_short_sha_fails_closed(self):
        result = self.run_install("deadbeef")
        self.assertNotEqual(0, result.returncode)
        output = result.stdout + result.stderr
        self.assertTrue("could not be resolved" in output or "hex sha" in output.casefold(), msg=output, )
        self.assertNotIn("source record is invalid", output)
if __name__ == "__main__":
    unittest.main()
