"""Regression tests for PDCA-2 RSI (#1513): CodeQL #80/#81/#84, two-strike-hotfix scoping, plan_pane dead branch, Windows Errno 13, hygiene_shrink exclusions."""
from __future__ import annotations
import errno, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
SCRIPTS_CI = ROOT / "scripts" / "ci"
for p in (str(HARNESS), str(SCRIPTS_CI)):
 if p not in sys.path:
  sys.path.insert(0, p)

from runtime import architect_escalation, architect_intake, atomic_io, cob_crush, git_consolidate, memory_provenance, plan_pane  # noqa: E402
import hygiene_shrink  # noqa: E402

class TestPdca2Rsi1513(unittest.TestCase):
 def test_cob_crush_oauth_encrypted_at_rest_and_roundtrips(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   state = Path(td)
   tok = {"access_token": "secret-access-token-1513", "refresh_token": "refresh-1513"}
   out = cob_crush.store_oauth_token(state, tok)
   raw = out.read_text(encoding="utf-8")
   self.assertNotIn("secret-access-token-1513", raw)
   self.assertNotIn("refresh-1513", raw)
   doc = json.loads(raw)
   self.assertEqual(doc["v"], 1)
   self.assertEqual(cob_crush.load_oauth_token(state), tok)
   # Tampered MAC fails closed
   doc["ct"] = "AAAA"
   out.write_text(json.dumps(doc), encoding="utf-8")
   self.assertEqual(cob_crush.load_oauth_token(state), {})

 def test_memory_provenance_and_git_consolidate_cli_outputs(self) -> None:
  import io
  from contextlib import redirect_stdout
  buf = io.StringIO()
  with redirect_stdout(buf):
   rc = memory_provenance.main(["stamp", "--origin", "owner", "--trust", "trusted"])
  self.assertEqual(rc, 0)
  parsed = json.loads(buf.getvalue())
  self.assertEqual(parsed["trust"], "trusted")
  self.assertEqual(parsed["origin"], "owner")
  with tempfile.TemporaryDirectory() as td:
   src = Path(td) / "demo"
   src.mkdir()
   (src / "readme.txt").write_text("clean\n", encoding="utf-8")
   buf2 = io.StringIO()
   with redirect_stdout(buf2):
    rc2 = git_consolidate.main(["--source", str(src), "--target", str(Path(td) / "out")])
   self.assertEqual(rc2, 0)
   res2 = json.loads(buf2.getvalue())
   self.assertEqual(res2["status"], "PASS")
   self.assertEqual(res2["secret_hits"], [])

 def test_two_strike_hotfix_scoping_adb_ro_and_lineage_parity(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   proj = Path(td)
   child_a = "b95c9065-parent:agent:f46b5eab9424"
   sibling_b = "b95c9065-parent:agent:ae2fbb5d9999"
   architect_intake.mark_escalation(proj, child_a, reason="two-strike-hotfix")
   # Unrelated sibling is never blocked by child A's escalation
   self.assertEqual(architect_intake.write_block("Edit", proj, sibling_b, is_subagent=True), "")
   self.assertEqual(architect_intake.write_block("Bash", proj, sibling_b, is_subagent=True, commands=("adb -s 13ec0e21 shell dumpsys package",)), "")
   # Escalated child A is blocked on writes, allowed on read-only adb dumpsys
   self.assertIn("architect replan", architect_intake.write_block("Edit", proj, child_a, is_subagent=True))
   self.assertEqual(architect_intake.write_block("Bash", proj, child_a, is_subagent=True, commands=("adb -s 13ec0e21 shell dumpsys package org.demo",)), "")
   # Mutating adb shell command stays blocked on escalated child A
   self.assertIn("architect replan", architect_intake.write_block("Bash", proj, child_a, is_subagent=True, commands=("adb -s 13ec0e21 shell rm -rf /data/local/tmp/x",)))
   # Lineage matches child A's raw or sha256-hashed agent scope without parent env, rejects unrelated sibling B
   import hashlib
   raw_child_a = "child-uuid-a-1513"
   hashed_child_a = f"b95c9065-parent:agent:{hashlib.sha256(raw_child_a.encode('utf-8')).hexdigest()[:24]}"
   self.assertTrue(architect_escalation._matches_lineage(child_a, "f46b5eab9424", ""))
   self.assertTrue(architect_escalation._matches_lineage(hashed_child_a, raw_child_a, ""))
   self.assertFalse(architect_escalation._matches_lineage(hashed_child_a, "ae2fbb5d9999", ""))
   self.assertFalse(architect_escalation._matches_lineage(child_a, "ae2fbb5d9999", ""))

 def test_plan_pane_spawn_clean_branch_and_atomic_io_windows_retry(self) -> None:
  with mock.patch.object(plan_pane, "_spawn_desktop", return_value="desktop-ok") as m_desk, mock.patch.object(plan_pane, "_spawn_native", return_value="native-ok") as m_nat:
   self.assertEqual(plan_pane._spawn(["echo"], {}, mode="window"), "desktop-ok")
   self.assertEqual(plan_pane._spawn(["echo"], {}, mode="auto"), "native-ok")
   m_desk.assert_called_once()
   m_nat.assert_called_once()
  with tempfile.TemporaryDirectory() as td:
   src = Path(td) / "a.tmp"
   dst = Path(td) / "b.json"
   src.write_text("ok", encoding="utf-8")
   calls = {"n": 0}
   real_replace = os.replace
   def flaky_replace(s, d):
    calls["n"] += 1
    if calls["n"] <= 4:
     err = PermissionError(errno.EACCES, "denied")
     err.winerror = 5  # type: ignore[attr-defined]
     raise err
    return real_replace(s, d)
   with mock.patch.object(atomic_io.os, "name", "nt"), mock.patch.object(atomic_io.os, "replace", side_effect=flaky_replace), mock.patch.object(atomic_io.time, "sleep"):
    atomic_io._replace(src, dst)
   self.assertEqual(calls["n"], 5)
   self.assertEqual(dst.read_text(encoding="utf-8"), "ok")

 def test_hygiene_shrink_excludes_protected_paths(self) -> None:
  for rel in (
   "harness/vendor/ponytail/hooks/x.py",
   "installer/install_parts/01.py",
   "evals/foo/fixture/sample.py",
   "tests/scripts/test_session_identity_809.py",
   "tests/scripts/test_secret_guard.py",
  ):
   self.assertTrue(hygiene_shrink._excl(rel), f"expected excluded: {rel}")

if __name__ == "__main__":
 unittest.main()
