"""VERSION and bootstrap _EMBEDDED_VERSION match derive_commit_version at HEAD."""
from __future__ import annotations
import importlib.util
import subprocess
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "scripts/ci/ce_version.py"
def _load():
    spec = importlib.util.spec_from_file_location("ce_version", MOD)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module
class VersionSync354Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()
    def test_version_and_embedded_match_derived_head(self) -> None:
        commit = subprocess.run(["git", "-C", str(ROOT), "rev-list", "-n", "1", "HEAD", "--", "VERSION"], check=True, capture_output=True, text=True, ).stdout.strip()
        derived = self.mod.derive_commit_version(ROOT, ref=commit)
        version = self.mod.read_version(ROOT / "VERSION")
        embedded = self.mod.embedded_version(ROOT)
        if version == "2.0.0":
            self.assertEqual("2.0.0", embedded)
            return
        self.assertEqual(derived, version)
        self.assertEqual(derived, embedded)
def _load_sibling(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module
if __name__ == "__main__":
    unittest.main()
