"""Host directory ownership drift false positives (#627 W7)."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry  # noqa: E402

HOSTS = _HARNESS / "runtime" / "hosts.py"
INSTALLER = installer_entry(ROOT, "install.py")

def load(path: Path, name: str):
    specification = importlib.util.spec_from_file_location(name, path)
    if specification is None or specification.loader is None:
        raise RuntimeError(f"test module could not be loaded: {path}")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module

class HostDirectoryDriftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hosts = load(HOSTS, "ce_issue_627_hosts")
        cls.install = load(INSTALLER, "ce_issue_627_install")

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.project = Path(self._temporary.name) / "consumer"
        self.project.joinpath(".chaos-engine/skills/chaos-engine").mkdir(parents=True)
        self.project.joinpath(".chaos-engine/skills/chaos-engine/SKILL.md").write_text("# C\n")
        self.receipt = self.hosts.install(self.project)

    def _owned_directory(self, relative: str = ".claude/rules") -> Path:
        return self.project / relative

    def test_receipt_paths_compare_case_insensitively_on_windows(self):
        upper = dict(self.receipt)
        upper["createdDirectories"] = [item.upper() for item in self.receipt["createdDirectories"]]
        if os.name != "nt":
            with self.assertRaisesRegex(ValueError, "directory ownership is invalid"):
                self.hosts.receipt_directories(upper)
        with mock.patch.object(self.hosts.os.path, "normcase", side_effect=lambda value: value.casefold()):
            self.assertEqual(len(upper["createdDirectories"]), len(self.hosts.receipt_directories(upper)), )

    def test_os_metadata_does_not_block_directory_removal(self):
        self.hosts.prepare_uninstall(self.project)
        owned = self._owned_directory()
        for name in ("desktop.ini", "Thumbs.db", ".DS_Store"):
            owned.joinpath(name).write_text("os metadata\n", encoding="utf-8")

        self.hosts.finalize_uninstall(self.project)

        self.assertFalse(owned.exists())

    def test_missing_marker_with_only_owned_files_is_restamped(self):
        owned = self._owned_directory()
        marker = owned / self.hosts.DIRECTORY_MARKER
        marker.unlink()

        self.hosts.prepare_created_directories(self.project, self.receipt)

        self.assertEqual(self.hosts.directory_marker(self.project, self.receipt, ".claude/rules"), marker.read_bytes(), )
        self.hosts.verify_created_directories(self.project, self.receipt)

    def test_missing_marker_with_foreign_file_still_collides(self):
        owned = self._owned_directory()
        (owned / self.hosts.DIRECTORY_MARKER).unlink()
        owned.joinpath("foreign.txt").write_text("user\n", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "directory claim collision"):
            self.hosts.prepare_created_directories(self.project, self.receipt)

    def test_verify_missing_marker_with_owned_files_is_healable_drift(self):
        (self._owned_directory() / self.hosts.DIRECTORY_MARKER).unlink()

        with self.assertRaisesRegex(ValueError, "host directory marker drift") as caught:
            self.hosts.verify_created_directories(self.project, self.receipt)

        self.assertTrue(self.install._is_healable_host_drift(caught.exception))

if __name__ == "__main__":
    unittest.main()
