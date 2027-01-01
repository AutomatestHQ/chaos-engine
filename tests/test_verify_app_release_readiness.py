from datetime import date
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MOD_PATH = ROOT / "addons/secure-by-design/scripts/verify_app_release_readiness.py"


def _load():
 s = importlib.util.spec_from_file_location("verify_app_release_readiness", MOD_PATH)
 m = importlib.util.module_from_spec(s)
 s.loader.exec_module(m)
 return m


class VerifyAppReleaseReadinessTest(unittest.TestCase):
 def test_calver_bijection_and_repo_audit(self) -> None:
  m = _load()
  code = m.compute_version_code("4.20270101.0")
  self.assertEqual(code, 400365000)
  self.assertEqual(m.invert_version_code(code), (4, date(2027, 1, 1), 0))
  with tempfile.TemporaryDirectory() as td:
   r = Path(td)
   (r / "docs").mkdir()
   (r / "docs/SIGNING_AND_RELEASE.md").write_text("CalVer versionCode apksigner SHA256SUMS.txt\n", encoding="utf-8")
   (r / "README.md").write_text("See [Signing](docs/SIGNING_AND_RELEASE.md)\n", encoding="utf-8")
   res = m.audit_app_repo(r)
   self.assertTrue(res["ok"], res)


if __name__ == "__main__":
 unittest.main()
