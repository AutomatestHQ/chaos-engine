"""Tests for thin video_restore_relight chaos://chaos-cut delegation (#1221)."""
# assert-justified: issue #1221 deduplicates retired ArtCraft relight CLI to chaos://chaos-cut delegation; tests updated to cover the new delegator contract.
from __future__ import annotations
import importlib.util, io, json, sys, tempfile, unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import harness_index, skill_overlay  # noqa: E402
AD = ROOT / "addons" / "artcraft-suite"
SCRIPT = AD / "scripts" / "video_restore_relight.py"
def _load():
 spec = importlib.util.spec_from_file_location("video_restore_relight", SCRIPT)
 assert spec and spec.loader
 mod = importlib.util.module_from_spec(spec)
 spec.loader.exec_module(mod)
 return mod
class VideoRestoreRelightTests(unittest.TestCase):
 def test_delegates_when_resolved_and_forwards_args(self) -> None:
  mod = _load()
  with tempfile.TemporaryDirectory() as td:
   target = Path(td) / "restore_and_relight_presenter.py"
   target.write_text("import sys; raise SystemExit(0 if sys.argv[1:] == ['--check'] else 3)\n", encoding="utf-8")
   with mock.patch.object(skill_overlay, "resolve_chaos_uri", create=True, return_value={"status": "RESOLVED", "path": str(target)}):
    self.assertEqual(0, mod.main(["--check"]))
    self.assertEqual(3, mod.main(["--other"]))
 def test_fails_closed_when_absent_or_broken_or_unwired(self) -> None:
  mod = _load()
  for ret, expect in (({"status": "OPTIONAL_ABSENT", "path": None, "reason": "repo-not-mounted"}, "OPTIONAL_ABSENT"), ({"status": "BROKEN", "path": None, "reason": "missing-target"}, "BROKEN")):
   with self.subTest(status=expect), mock.patch.object(skill_overlay, "resolve_chaos_uri", create=True, return_value=ret):
    buf = io.StringIO()
    with redirect_stderr(buf):
     self.assertEqual(2, mod.main(["--help"]))
    doc = json.loads(buf.getvalue())
    self.assertEqual(expect, doc["status"])
    self.assertEqual(mod.TARGET_URI, doc["uri"])
  with mock.patch.object(skill_overlay, "resolve_chaos_uri", create=True, new=None):
   buf = io.StringIO()
   with redirect_stderr(buf):
    self.assertEqual(2, mod.main([]))
   self.assertEqual("OPTIONAL_ABSENT", json.loads(buf.getvalue())["status"])
 def test_skill_links_reachability_and_zero_upstream_duplication(self) -> None:
  sk = AD / "skills" / "video-restore-relight" / "SKILL.md"
  ref = AD / "references" / "video-restore-relight-pipeline.md"
  self.assertTrue(sk.is_file() and ref.is_file())
  self.assertLess(sk.stat().st_size, 2000)
  self.assertIn("chaos://chaos-cut/skills/presenter-plate-cleanup/SKILL.md", sk.read_text(encoding="utf-8"))
  for upstream in ("lightcraft", "filmcraft", "effectcraft", "photocraft"):
   self.assertFalse((AD / "skills" / upstream).exists())
  self.assertEqual([], harness_index.verify_skill_entrypoints_and_links(ROOT))
if __name__ == "__main__":
 unittest.main()
