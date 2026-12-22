"""Doctor, receipt, banner, and payload VERSION share one release string (#436)."""
from __future__ import annotations
import sys
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry  # noqa: E402
def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
class ReleaseLabel436Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.install = _load("ce_release_436_install", installer_entry(ROOT, "install.py"))
        cls.bootstrap = _load("ce_release_436_bootstrap", installer_entry(ROOT, "bootstrap.py"))
        cls.payload = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    def test_labels_follow_the_derived_version_not_a_stale_payload_pin(self) -> None:
        """#475 supersedes #436: one derived release string; a stale VERSION never wins."""
        if (ROOT / ".git" / "shallow").is_file():
            self.skipTest("shallow checkout has no first-parent history")
        derived = self.install.derive_commit_version(ROOT)
        expected = self.payload if self.payload == "2.0.0" else derived
        with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}):
            for label in (self.install.resolved_source_version(ROOT), self.install.source_intended_version(ROOT), self.install.overlay_release_version(ROOT), self.bootstrap.product_version(), ):
                self.assertEqual(expected, label)
            self.assertEqual(derived, self.bootstrap.startup_commit_version())
            report = self.install.format_health_report({"kind": "doctor", "status": "healthy", "commit": "ab" * 20})
            self.assertIn(f"release: {expected}", report)
        stale = "1.20261129.26"
        remote = "1.20261201.1"
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": remote}):
            overlay = Path(temporary) / ".chaos-engine"
            overlay.mkdir()
            (overlay / "VERSION").write_text(stale + "\n", encoding="utf-8")
            self.assertEqual(remote, self.install.resolved_source_version(overlay))
            (overlay / "manifest.json").write_text(json.dumps({"source": {"version": remote, "commit": "cd" * 20}}), encoding="utf-8", )
            receipt_version = self.bootstrap.product_version(overlay)
            banner = "\n".join(self.bootstrap.brand_lines(width=80, color=False, unicode=False))
            os.environ["CHAOS_ENGINE_DERIVED_VERSION"] = ""
            self.assertEqual(remote, self.install.overlay_release_version(overlay))
            self.assertEqual(remote, self.bootstrap.product_version(overlay))
            nested = Path(temporary) / "chaos-engine"
            nested.mkdir()
            (nested / "VERSION").write_text(stale + "\n", encoding="utf-8")
            row = self.install._ce_version_after_upgrade_finding(Path(temporary), overlay)
            self.assertEqual("healthy", row["status"], row)
            (nested / "VERSION").write_text("1.20261130.3\n", encoding="utf-8")
            row = self.install._ce_version_after_upgrade_finding(Path(temporary), overlay)
            self.assertEqual("invalid", row["status"], row)
        self.assertEqual(remote, receipt_version)
        self.assertIn(expected if self.payload == "2.0.0" else remote, banner)
    def test_stale_untracked_pin_still_derives(self) -> None:
        """A VERSION that history did not write still loses to derive(HEAD)."""
        import subprocess
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "harness"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True)
            (repo / "VERSION").write_text("1.20261120.0\n", encoding="utf-8")
            (repo / "revision").write_text("1\n", encoding="utf-8")
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test User",
                "GIT_AUTHOR_EMAIL": "test@example.invalid",
                "GIT_COMMITTER_NAME": "Test User",
                "GIT_COMMITTER_EMAIL": "test@example.invalid",
                "GIT_AUTHOR_DATE": "2026-11-26T01:00:00Z",
                "GIT_COMMITTER_DATE": "2026-11-26T01:00:00Z",
            }
            subprocess.run(["git", "-C", str(repo), "add", "revision"], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "first"], check=True, env=env)
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}, clear=False):
                os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION", None)
                self.assertEqual("1.20261126.0", self.install.source_version(repo))
                self.assertEqual("1.20261126.0", self.install.resolved_source_version(repo))
    def test_stale_committed_pin_loses_on_the_release_line(self) -> None:
        """A committed commit-date pin that does not match its writer loses to derive."""
        import subprocess
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "harness"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True)
            (repo / "VERSION").write_text("1.20261120.0\n", encoding="utf-8")
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test User",
                "GIT_AUTHOR_EMAIL": "test@example.invalid",
                "GIT_COMMITTER_NAME": "Test User",
                "GIT_COMMITTER_EMAIL": "test@example.invalid",
                "GIT_AUTHOR_DATE": "2026-11-26T01:00:00Z",
                "GIT_COMMITTER_DATE": "2026-11-26T01:00:00Z",
            }
            subprocess.run(["git", "-C", str(repo), "add", "VERSION"], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "pin"], check=True, env=env)
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}, clear=False):
                os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION", None)
                self.assertEqual("1.20261126.0", self.install.source_version(repo))
                self.assertEqual("1.20261126.0", self.install.overlay_release_version(repo))
                self.assertEqual("1.20261126.0", self.bootstrap.product_version(repo))
                with mock.patch.object(self.bootstrap, "__file__", str(repo / "bootstrap.py")):
                    self.assertEqual("1.20261126.0", self.bootstrap.product_version())
                report = self.install.format_health_report({"kind": "doctor", "status": "healthy", "commit": "ab" * 20}, release_root=repo, )
            self.assertIn("release: 1.20261126.0", report)
            self.assertNotIn("1.20261120.0", report)
if __name__ == "__main__":
    unittest.main()
