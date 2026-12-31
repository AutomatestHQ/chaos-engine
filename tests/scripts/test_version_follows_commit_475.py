"""#475: the version names the installed commit (#253 scheme), never a stale pin."""
from __future__ import annotations
from tests.support import ROOT, installer_entry, _wt
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from harness.hooks._part_loader import load_module as _load
@unittest.skipIf(shutil.which("git") is None, "git is required")
class VersionFollowsCommit475Test(unittest.TestCase):
 def setUp(self) -> None:
  self.tmp = Path(tempfile.mkdtemp(prefix="ce-475-"))
  self.addCleanup(shutil.rmtree, self.tmp, True)
  env = mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""})
  env.start()
  self.addCleanup(env.stop)
  self.install = _load("ce_475_install", installer_entry(ROOT, "install.py"))
  (self.tmp / "lone").mkdir()
  shutil.copy2(installer_entry(ROOT, "bootstrap.py"), self.tmp / "lone" / "bootstrap.py")
  self.boot = _load(f"ce_475_lone_{id(self)}", self.tmp / "lone" / "bootstrap.py")
 def _repo(self) -> tuple[Path, list[str]]:
  repo = self.tmp / "repo"
  repo.mkdir()
  git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@e.invalid"]
  subprocess.run([*git, "init", "-q"], check=True)
  shas = []
  for when in ("2026-11-29T23:30Z", "2026-12-01T00:10Z", "2026-12-01T07:40Z", "2026-12-01T07:55Z"):
   _wt(repo / "VERSION", "1.20261129.26\n")
   _wt(repo / "f", when)
   env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
   subprocess.run([*git, "add", "-A"], check=True)
   subprocess.run([*git, "commit", "-qm", when], check=True, env=env)
   shas.append(subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip())
  return repo, shas
 def test_lone_bootstrap_banner_shows_the_remote_derived_version(self):
  self.assertIsNone(self.boot.startup_commit_version())
  self.assertEqual(self.boot._EMBEDDED_VERSION, self.boot.product_version())
  with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "1.20261201.1"}):
   self.assertEqual("1.20261201.1", self.boot.product_version())
   banner = self.boot.brand_lines(width=80, color=False, unicode=False)[0]
  self.assertTrue(banner.startswith("[ChaosEngine 1.20261201.1]"), banner)
 def test_head_beats_a_stale_committed_pin(self):
  repo, _ = self._repo()
  for label in (self.install.resolved_source_version(repo), self.install.overlay_release_version(repo), self.boot.product_version(repo), ):
   self.assertEqual("2.20261201.2", label)
 def test_each_commit_has_its_own_deterministic_utc_version(self):
  repo, shas = self._repo()
  expected = ["2.20261129.0", "2.20261201.0", "2.20261201.1", "2.20261201.2"]
  for _ in range(2):
   self.assertEqual(expected, [self.install.derive_commit_version(repo, ref=s) for s in shas])
   self.assertEqual(expected, [self.boot.derive_commit_version(repo, ref=s) for s in shas])
  subprocess.run(["git", "-C", str(repo), "checkout", "-q", shas[2]], check=True)
  self.assertEqual("2.20261201.1", self.install.resolved_source_version(repo))
 def test_release_meta_tier_beats_fallback(self):
   """#1510: RELEASE_META.json stamp is used when manifest stamp is absent."""
   import json
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}):
    overlay = self.tmp / "release-meta"
    overlay.mkdir()
    _wt(overlay / "VERSION", "1.20261129.26\n")
    _wt(overlay / "RELEASE_META.json", json.dumps({"version": "2.20261201.5", "commit": "ef" * 20}))
    version, is_fallback = self.boot.product_version_info(overlay)
    self.assertEqual("2.20261201.5", version)
    self.assertFalse(is_fallback)
 def test_fallback_banner_is_labeled(self):
   """#1510: when fallback is used, banner labels it as embedded fallback."""
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}):
    overlay = self.tmp / "fallback-test"
    overlay.mkdir()
    _wt(overlay / "VERSION", "1.20261129.26\n")
    version, is_fallback = self.boot.product_version_info(overlay)
    self.assertTrue(is_fallback)
    banner = self.boot.brand_lines(width=80, color=False, unicode=False)[0]
    self.assertIn("(embedded fallback, may lag)", banner)
if __name__ == "__main__":
 unittest.main()
