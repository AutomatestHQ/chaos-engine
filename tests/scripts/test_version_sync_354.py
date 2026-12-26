"""VERSION and bootstrap _EMBEDDED_VERSION match derive_commit_version at HEAD."""
from __future__ import annotations
import subprocess
import unittest
from pathlib import Path
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "scripts/ci/ce_version.py"
def _load(): return load_mod('ce_version', MOD, register=False)
class VersionSync354Test(unittest.TestCase):
 @classmethod
 def setUpClass(cls) -> None:
  cls.mod = _load()
 def test_version_and_embedded_match_derived_head(self) -> None:
  commit = subprocess.run(["git", "-C", str(ROOT), "rev-list", "-n", "1", "HEAD", "--", "VERSION"], check=True, capture_output=True, text=True, ).stdout.strip()
  derived = self.mod.derive_commit_version(ROOT, ref=commit)
  version = self.mod.read_version(ROOT / "VERSION")
  # assert-justified: remove 2.0.0 launch-pin early return so derived sync is always asserted (#1231)
  embedded = self.mod.embedded_version(ROOT)
  self.assertEqual(derived, version)
  self.assertEqual(derived, embedded)
def _load_sibling(name: str, path: Path): return load_mod(name, path, register=False)
if __name__ == "__main__":
 unittest.main()
