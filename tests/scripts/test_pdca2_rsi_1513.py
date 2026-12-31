"""Regression tests for PDCA-2 RSI (#1513): CodeQL #80/#81/#84, two-strike-hotfix scoping, plan_pane dead branch, Windows Errno 13, hygiene_shrink exclusions."""
from __future__ import annotations
import base64, errno, hashlib, io, json, os, stat, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
for p in (str(ROOT / "harness"), str(ROOT / "scripts" / "ci")):
 if p not in sys.path:
  sys.path.insert(0, p)
from runtime import architect_escalation, architect_intake, atomic_io, cob_crush, git_consolidate, memory_provenance, plan_pane  # noqa: E402
import hygiene_shrink  # noqa: E402
class TestPdca2Rsi1513(unittest.TestCase):
 def test_cob_crush_oauth_encrypted_at_rest_hardened(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   state = Path(td)
   tok = {"access_token": "secret-access-token-1513", "refresh_token": "refresh-1513"}
   out = cob_crush.store_oauth_token(state, tok)
   key_p = state / "mcp-oauth.key"
   if os.name == "posix":
    self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
    self.assertEqual(stat.S_IMODE(key_p.stat().st_mode), 0o600)
   raw = out.read_text(encoding="utf-8")
   self.assertNotIn("secret-access-token-1513", raw)
   self.assertNotIn("refresh-1513", raw)
   doc = json.loads(raw)
   self.assertEqual(doc["v"], 1)
   self.assertEqual(cob_crush.load_oauth_token(state), tok)
   # Tampered ciphertext, non-ASCII MAC (no TypeError), bad nonce len, bool v, and silent downgrade fail closed
   for bad in (
    dict(doc, ct="AAAA"),
    dict(doc, mac="é" * 64),
    dict(doc, nonce=base64.b64encode(b"short").decode("ascii")),
    dict(doc, v=True),
    {"access_token": "downgrade-bypass"},
   ):
    out.write_text(json.dumps(bad), encoding="utf-8")
    self.assertEqual(cob_crush.load_oauth_token(state), {})
   # Symlinked token file rejected
   out.unlink()
   target = state / "real.json"
   target.write_text("{}", encoding="utf-8")
   out.symlink_to(target)
   self.assertEqual(cob_crush.load_oauth_token(state), {})
   with self.assertRaises(OSError):
    cob_crush.store_oauth_token(state, tok)
 def test_memory_provenance_and_git_consolidate_cli_outputs(self) -> None:
  buf = io.StringIO()
  with redirect_stdout(buf):
   rc = memory_provenance.main(["stamp", "--origin", "owner", "--trust", "trusted"])
  self.assertEqual(rc, 0)
  parsed = json.loads(buf.getvalue())
  self.assertEqual(parsed["trust"], "trusted")
  self.assertEqual(parsed["origin"], "owner")
  err = io.StringIO()
  with redirect_stderr(err):
   rc_bad = memory_provenance.main(["stamp", "--origin", "owner", "--trust", "bogus"])
  self.assertNotEqual(rc_bad, 0)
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
   self.assertEqual(architect_intake.write_block("Edit", proj, sibling_b, is_subagent=True), "")
   self.assertEqual(architect_intake.write_block("Bash", proj, sibling_b, is_subagent=True, commands=("adb -s 13ec0e21 shell dumpsys package",)), "")
   self.assertIn("architect replan", architect_intake.write_block("Edit", proj, child_a, is_subagent=True))
   self.assertEqual(architect_intake.write_block("Bash", proj, child_a, is_subagent=True, commands=("adb -s 13ec0e21 shell dumpsys package org.demo",)), "")
   for bad_adb in (
    "adb -s 13ec0e21 shell rm -rf /data/local/tmp/x",
    "adb -s 13ec0e21 shell logcat -d -f /data/local/tmp/out.log",
    "adb -s 13ec0e21 shell logcat -d -fout.log",
    "adb -s 13ec0e21 shell logcat -d -G2M",
    "adb -s 13ec0e21 shell logcat -d -dc",
    "adb -s 13ec0e21 shell logcat -d -df/data/local/tmp/out.log",
    "adb -s 13ec0e21 shell logcat -d --buffer-size=1M",
    "adb -s 13ec0e21 shell logcat -d -c",
    "adb -s 13ec0e21 shell dumpsys batterystats --reset",
    "adb -s 13ec0e21 shell dumpsys procstats --clear",
   ):
    self.assertIn("architect replan", architect_intake.write_block("Bash", proj, child_a, is_subagent=True, commands=(bad_adb,)))
   self.assertEqual(architect_intake.write_block("Bash", proj, child_a, is_subagent=True, commands=("adb -s 13ec0e21 shell wm size reset",)), "")
   # scope_event_session supports whitespace session_id -> conversation_id fallback and already-scoped :agent: subagent flag
   sc1, sub1 = architect_intake.scope_event_session({"conversation_id": "conv-child-1513"}, "   ", "parent-1513")
   self.assertTrue(sub1)
   self.assertTrue(sc1.startswith("parent-1513:agent:"))
   sc2, sub2 = architect_intake.scope_event_session({}, "parent-1513:agent:abc123def456", "")
   self.assertTrue(sub2)
   self.assertEqual(sc2, "parent-1513:agent:abc123def456")
   # Lineage matches raw/hashed child with verified parent, rejects sibling, unverified parent, and stale env override
   raw_child_a = "child-uuid-a-1513"
   hashed_child_a = f"b95c9065-parent:agent:{hashlib.sha256(raw_child_a.encode('utf-8')).hexdigest()[:24]}"
   self.assertTrue(architect_escalation._matches_lineage(child_a, "f46b5eab9424", "b95c9065-parent"))
   self.assertTrue(architect_escalation._matches_lineage(hashed_child_a, raw_child_a, "b95c9065-parent"))
   self.assertFalse(architect_escalation._matches_lineage(hashed_child_a, raw_child_a, ""))
   self.assertFalse(architect_escalation._matches_lineage(hashed_child_a, "ae2fbb5d9999", "b95c9065-parent"))
   self.assertFalse(architect_escalation._matches_lineage("p1:agent:worker-1", "worker-1", ""))
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_PARENT_SESSION_ID": "P2"}, clear=False):
    self.assertEqual(architect_escalation._lineage_parent_id(proj, "P1:agent:abc123def456"), "P1")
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
     err.winerror = 32 if calls["n"] % 2 == 0 else 5  # type: ignore[attr-defined]
     raise err
    return real_replace(s, d)
   with mock.patch.object(atomic_io.os, "name", "nt"), mock.patch.object(atomic_io.os, "replace", side_effect=flaky_replace), mock.patch.object(atomic_io.time, "sleep"):
    atomic_io._replace(src, dst)
   self.assertEqual(calls["n"], 5)
   self.assertEqual(dst.read_text(encoding="utf-8"), "ok")
   # Exhaustion raises after 6 Windows attempts; POSIX fails fast on attempt 1
   src2 = Path(td) / "c.tmp"
   src2.write_text("x", encoding="utf-8")
   def always_deny(s, d):
    err = PermissionError(errno.EACCES, "locked")
    err.winerror = 5  # type: ignore[attr-defined]
    raise err
   with mock.patch.object(atomic_io.os, "name", "nt"), mock.patch.object(atomic_io.os, "replace", side_effect=always_deny) as m_nt, mock.patch.object(atomic_io.time, "sleep"):
    with self.assertRaises(PermissionError):
     atomic_io._replace(src2, dst)
    self.assertEqual(m_nt.call_count, 6)
   with mock.patch.object(atomic_io.os, "name", "posix"), mock.patch.object(atomic_io.os, "replace", side_effect=PermissionError(errno.EACCES, "denied")) as m_px:
    with self.assertRaises(PermissionError):
     atomic_io._replace(src2, dst)
    self.assertEqual(m_px.call_count, 1)
 def test_hygiene_shrink_excludes_protected_paths(self) -> None:
  for rel in (
   "harness/vendor/ponytail/hooks/x.py",
   "installer\\install_parts\\01.py",
   "evals/foo/fixture/sample.py",
   "tests/scripts/test_session_identity_809.py",
   "tests/secrets/demo.py",
  ):
   self.assertTrue(hygiene_shrink._excl(rel), f"expected excluded: {rel}")
if __name__ == "__main__":
 unittest.main()
