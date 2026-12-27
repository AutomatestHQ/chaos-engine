"""Same-commit payload drift rematerializes instead of fail-closing (#5839)."""
from __future__ import annotations
from tests.support import ROOT, _TD, installer_entry, load_mod, _rt, _wt
import json
import shutil
import unittest
from pathlib import Path
INSTALLER = installer_entry(ROOT, "install.py")
SOURCE = ROOT
TEST_COMMIT = "a" * 40
MODULE = load_mod('chaos_engine_installer_5839', INSTALLER, register=False)
def copy_source(destination: Path) -> Path:
    patterns = shutil.ignore_patterns("__pycache__", "*.pyc")
    def ignored(directory, names):
        skipped = set(patterns(directory, names))
        if Path(directory).resolve() == SOURCE.resolve():
            skipped.update(name for name in names if name.startswith("tmp"))
        return skipped
    try:
        copied = Path(shutil.copytree(SOURCE, destination, ignore=ignored))
    except shutil.Error as error:
        rows = error.args[0] if error.args else []
        if not rows or any(not (isinstance(row, tuple) and len(row) >= 3 and Path(str(row[0])).name.startswith("tmp") and "No such file or directory" in str(row[2])) for row in rows):
            raise
        copied = Path(destination)
    ce_pack = SOURCE.parent / "shaft-skills/ce-pack"
    if ce_pack.is_dir():
        shutil.copytree(ce_pack, copied.parent / "shaft-skills/ce-pack", ignore=ignored, dirs_exist_ok=True, )
    return copied
class SameCommitPayloadHeal5839Test(unittest.TestCase):
    def test_same_commit_payload_drift_rematerializes_preserving_host_token(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source_a = copy_source(root / "source-a")
            source_b = copy_source(root / "source-b")
            record = {"kind": "git", "commit": TEST_COMMIT, "repository": "shafthq/shaft_engine", "branch": "main", }
            installed = MODULE.install(project, source_a, TEST_COMMIT, source_record=record, distribution="repository", )
            manifest = json.loads(_rt(installed / "manifest.json"))
            host_token = manifest["hostToken"]
            identity = installed / "identity.md"
            identity.chmod(identity.stat().st_mode | 0o200)
            _wt(identity, _rt(identity) + "\n# overlay-drift\n")
            rewritten = json.loads(_rt(installed / "manifest.json"))
            rewritten["files"] = MODULE.installed_payload(installed)
            _wt(installed / "manifest.json", json.dumps(rewritten, indent=2, sort_keys=True) + "\n")
            MODULE.verify_install(installed)
            drifted = (source_b / "harness" if (source_b / "harness").is_dir() else source_b) / "identity.md"
            _wt(drifted, _rt(drifted) + "\n# resolved-source\n")
            healed = MODULE.install(project, source_b, TEST_COMMIT, source_record=record, distribution="repository", )
            MODULE.verify_install(healed)
            after = json.loads(_rt(healed / "manifest.json"))
            self.assertEqual(host_token, after["hostToken"])
            self.assertEqual(TEST_COMMIT, after["source"]["commit"])
            self.assertEqual(MODULE.file_sha256(drifted), after["files"]["identity.md"], )
            self.assertIn("# resolved-source", _rt(healed / "identity.md"))
    def test_identical_same_commit_install_remains_noop(self):
        with _TD() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            before = (installed / "manifest.json").read_bytes()
            again = MODULE.install(project, SOURCE, TEST_COMMIT)
            self.assertEqual(installed, again)
            self.assertEqual(before, (again / "manifest.json").read_bytes())
if __name__ == "__main__":
    unittest.main()
