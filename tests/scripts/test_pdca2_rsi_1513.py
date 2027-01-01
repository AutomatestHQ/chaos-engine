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
 def test_1539_user_aided_rsi_closing_brief_contract_and_validator(self) -> None:
  from runtime import enhancement_disposition as ed
  skill_txt = (ROOT / "harness" / "skills" / "self-improve" / "SKILL.md").read_text(encoding="utf-8")
  proc_txt = (ROOT / "harness" / "skills" / "self-improve" / "references" / "session-procedure.md").read_text(encoding="utf-8")
  self.assertIn("User-Aided RSI Closing Brief", skill_txt)
  self.assertIn("## User-Gated Decisions", skill_txt)
  self.assertIn("## User-Gated Decisions", proc_txt)
  self.assertIn("None — zero undecided user-gated decisions", proc_txt)
  # Missing section fails
  missing_note = "## Enhancements\n- nothing actionable\n"
  self.assertTrue(ed.user_gated_decisions_errors(missing_note))
  self.assertTrue(ed.rsi_closing_brief_errors(missing_note))
  # Explicit none passes
  none_note = "## Enhancements\nnothing actionable\n\n## User-Gated Decisions\nNone — zero undecided user-gated decisions\n"
  self.assertEqual(ed.user_gated_decisions_errors(none_note), [])
  self.assertEqual(ed.rsi_closing_brief_errors(none_note), [])
  # Populated table passes
  tbl_note = (
   "## Enhancements\n- tracked: https://github.com/AutomatestHQ/chaos-engine/issues/1539\n\n"
   "## User-Gated Decisions\n"
   "| Decision | Options | Recommendation |\n"
   "| --- | --- | --- |\n"
   "| D1 | A / B | A (safer) |\n"
  )
  self.assertEqual(ed.user_gated_decisions_errors(tbl_note), [])
  self.assertEqual(ed.rsi_closing_brief_errors(tbl_note), [])
  # Header without rows fails
  empty_tbl = "## User-Gated Decisions\n| Decision | Options | Recommendation |\n| --- | --- | --- |\n"
  self.assertTrue(ed.user_gated_decisions_errors(empty_tbl))
  # R1 hardening: HTML comment bypass, negated None, contradictory None+table, extra separator, empty cell, escaped pipe
  self.assertTrue(ed.user_gated_decisions_errors("## User-Gated Decisions\n<!-- None — zero undecided user-gated decisions -->\n"))
  self.assertTrue(ed.user_gated_decisions_errors("## User-Gated Decisions\nNOT None — zero undecided user-gated decisions\n"))
  self.assertTrue(ed.user_gated_decisions_errors(
   "## User-Gated Decisions\nNone — zero undecided user-gated decisions\n"
   "| Decision | Options | Recommendation |\n| --- | --- | --- |\n| D1 | A | B |\n"
  ))
  self.assertTrue(ed.user_gated_decisions_errors(
   "## User-Gated Decisions\n| Decision | Options | Recommendation |\n| --- | --- | --- |\n| --- | --- | --- |\n"
  ))
  self.assertTrue(ed.user_gated_decisions_errors(
   "## User-Gated Decisions\n| Decision | Options | Recommendation |\n| --- | --- | --- |\n| D1 | A | B |\n| D2 |  | C |\n"
  ))
  escaped_tbl = (
   "## User-Gated Decisions\n"
   "| Decision | Options | Recommendation |\n"
   "| --- | --- | --- |\n"
   r"| D1 | A \| B | A |" + "\n"
  )
  self.assertEqual(ed.user_gated_decisions_errors(escaped_tbl), [])
  # R2 P2: fenced example heading before real section + backtick/TBD placeholder cells
  fenced_before_real = (
   "```markdown\n## User-Gated Decisions\nplaceholder\n```\n\n"
   "## User-Gated Decisions\nNone — zero undecided user-gated decisions\n"
  )
  self.assertEqual(ed.user_gated_decisions_errors(fenced_before_real), [])
  self.assertTrue(ed.user_gated_decisions_errors("## User-Gated Decisions\n| Decision | Options | Recommendation |\n| --- | --- | --- |\n| `` | `` | `` |\n"))
  self.assertTrue(ed.user_gated_decisions_errors("## User-Gated Decisions\n| Decision | Options | Recommendation |\n| --- | --- | --- |\n| TBD | N/A | x |\n"))
 def test_1517_code_quality_preflight_java_relativize_and_host_toolchain(self) -> None:
  import code_quality_preflight as cqp
  mixed_java = (
   "import java.nio.file.Path;\n"
   "class Demo {\n"
   "  Path bad(Path root, Path target) throws Exception {\n"
   "    Path realTarget = target.toRealPath();\n"
   "    return root.relativize(realTarget);\n"
   "  }\n"
   "}\n"
  )
  hits = cqp.check_java_mixed_relativize("src/main/java/Demo.java", mixed_java)
  self.assertEqual(len(hits), 1)
  self.assertEqual(hits[0]["code"], "java-mixed-canonical-relativize")
  clean_java = (
   "import java.nio.file.Path;\n"
   "class Demo {\n"
   "  Path ok(Path root, Path target) throws Exception {\n"
   "    Path realRoot = root.toRealPath();\n"
   "    Path realTarget = target.toRealPath();\n"
   "    return realRoot.relativize(realTarget);\n"
   "  }\n"
   "  Path other(Path realRoot, Path otherPath) {\n"
   "    return realRoot.relativize(otherPath);\n"
   "  }\n"
   "}\n"
  )
  # Per-method scoping avoids cross-method FP on `realRoot`
  self.assertEqual(cqp.check_java_mixed_relativize("src/main/java/Demo.java", clean_java), [])
  # R2 P1+P2: == null-check preserves real_vars, odd " in text block, nested-paren receiver, depth-1 class field, inner-class scoping
  r2_java = (
   "class DemoR2 {\n"
   "  private final Path realRoot = root.toRealPath();\n"
   "  void before() { int x = 1; }\n"
   '  void tb() { String s = """\nhello "world\n"""; }\n'
   "  Path nullCheck(Path r, Path t) throws Exception {\n"
   "    Path realTarget = t.toRealPath();\n"
   "    if (realTarget == null) { return null; }\n"
   "    return r.relativize(realTarget);\n"
   "  }\n"
   "  Path nestedRecv(Path r, Path t) throws Exception {\n"
   '    return r.resolve(Path.of("sub")).relativize(t.toRealPath());\n'
   "  }\n"
   "  Path fieldHit(Path t) { return realRoot.relativize(t); }\n"
   "  static class Inner {\n"
   "    Path m1(Path a, Path b) throws Exception { Path r = a.toRealPath(); return r.relativize(b.toRealPath()); }\n"
   "    Path m2(Path r, Path b) { return r.relativize(b); }\n"
   "  }\n"
   "}\n"
  )
  self.assertEqual(len(cqp.check_java_mixed_relativize("src/main/java/DemoR2.java", r2_java)), 3)
  bad_test_java = (
   "class SimRunnerTest {\n"
   "  // TODO: isMac check later; verify(x)\n"
   "  void testBoot() {\n"
   '    verify(true);\n'
   '    new ProcessBuilder("xcrun", "simctl", "boot", "iPhone").start();\n'
   '    new ProcessBuilder("lsof").start();\n'
   "  }\n"
   "}\n"
  )
  thits = cqp.check_java_unisolated_host_toolchain("src/test/java/SimRunnerTest.java", bad_test_java)
  self.assertEqual(len(thits), 2)
  self.assertEqual(thits[0]["code"], "java-unisolated-host-toolchain")
  guarded_test_java = (
   "import org.junit.jupiter.api.condition.EnabledOnOs;\n"
   "class SimRunnerTest {\n"
   "  @EnabledOnOs(OS.MAC)\n"
   "  void testBoot() {\n"
   '    new ProcessBuilder("xcrun", "simctl", "boot", "iPhone").start();\n'
   "  }\n"
   "}\n"
  )
  self.assertEqual(cqp.check_java_unisolated_host_toolchain("src/test/java/SimRunnerTest.java", guarded_test_java), [])
  # Bad --base fails closed with rc=2; dot-prefixed dir preserved by scan_paths
  with tempfile.TemporaryDirectory() as td:
   err_buf = io.StringIO()
   with redirect_stderr(err_buf):
    self.assertEqual(cqp.main(["--root", td, "--base", "nonexistent-ref-1517"]), 2)
   dot_dir = Path(td) / ".hidden"
   dot_dir.mkdir()
   (dot_dir / "Demo.java").write_text(mixed_java, encoding="utf-8")
   self.assertEqual(len(cqp.scan_paths(Path(td), [".hidden/Demo.java"])), 1)
  rubric = (ROOT / "harness" / "skills" / "pre-done-self-review" / "references" / "iteration-diff-gap-analysis.md").read_text(encoding="utf-8")
  self.assertIn("Files.createSymbolicLink", rubric)
  self.assertIn("xcrun simctl", rubric)
 def test_1529_secret_guard_tokens_ternary_and_replan_root_meta_lineage(self) -> None:
  import time
  from hooks import _secret_sandbox_guard as ssg
  from rules.operation_boundary_pkg import policy as ob_policy
  from runtime import secret_guard, ticket_evidence
  import watch_upstream_pins as wup
  # Legitimate design-token ternaries (including nested namespace, acronym prefix, 3-digit scale)
  for ok_swift in (
   b"let bg = darkTheme ? CaliberVr" + b"Tokens.darkSurfaceL1Hex : CaliberVr" + b"Tokens.lightSurfaceL1Hex\n",
   b"let bg = dark ? Design" + b"Tokens.dark.surfaceL1Hex : Design" + b"Tokens.light.surfaceL1Hex\n",
   b"let bg = dark ? UI" + b"Tokens.darkSurfaceL1Hex : UI" + b"Tokens.lightSurfaceL1Hex\n",
   b"let c = dark ? CaliberVr" + b"Tokens.surface500 : CaliberVr" + b"Tokens.surface900\n",
  ):
   self.assertEqual(secret_guard.findings("CaliberVrKit.swift", ok_swift, set(), []), [], ok_swift)
  # Real high-entropy token + dotted quoted/unquoted secret bypasses STILL caught (R1+R2 P1)
  for payload in (
   b'auth_token = "' + b"x9KmP2qR7v" + b"L4nW8zB3cF6yT1" + b'"\n',
   b'auth_token = "' + b"Acme.x9KmP2qR7v" + b"L4nW8zB3cF6yT1" + b'"\n',
   b"auth_token: " + b"Acme.x9KmP2qR7v" + b"L4nW8zB3cF6yT1" + b"\n",
   b"auth_token = " + b"ProdToken.mySuperSecret" + b"Key12\n",
   b"bearer_token: " + b"AuthTokens.xKmPqRvAbc1" + b"L2nWzBcFyT\n",
   b"private_key = " + b"AppToken.k9mPqRvAbc" + b"L4nWzBcFyT\n",
   b"credential = " + b"UserTokens.myRealProd" + b"Cred99\n",
  ):
   self.assertEqual(secret_guard.findings("Config.yaml", payload, set(), []), ["high-entropy generic API key"], payload)
  # R2 P1 #1: absolute-path tool.py delete-check must NOT trigger relayed-delete-code
  self.assertIsNone(ob_policy.relayed_delete_block('python3 /home/mohab/.local/share/chaos-engine/current/tool.py delete-check --code ABC123 --command "rm -rf -- build"'))
  # R1+R2 P1: _secret_sandbox_guard chained wrappers, flags, post-env assign, xargs base64, and linear ReDoS
  for bypass_cmd in (
   "command /bin/cat .env",
   "command -p cat .env",
   "command -- cat .env",
   "env /usr/bin/cat .env",
   "env -i cat .env",
   "env FOO=1 cat .env",
   "/usr/bin/env -i cat .env",
   "command env cat .env",
   "//bin/cat .env",
   "xargs -I - cat .env",
   "xargs -I {} base64 .env",
  ):
   self.assertTrue(ssg.indirect_secret_read_reason("Bash", {}, (bypass_cmd,)), f"expected block: {bypass_cmd}")
  t0 = time.monotonic()
  ssg._READ_TOOL_RE.search("`/" + "//" * 100 + "x")
  ssg._READ_TOOL_RE.search("`xargs\t-!" + "\t-!\t-!" * 60 + "x")
  ssg._READ_TOOL_RE.search("env " + "-i " * 80 + "x")
  self.assertLess(time.monotonic() - t0, 0.25)
  # #1529 item 3 + R1+R2: verified conversationId binding, empty-parent guard, scoped :agent:<raw> lineage hash
  with tempfile.TemporaryDirectory() as td:
   proj = Path(td)
   raw_child = "c4bc028a-child"
   parent_id = "root-parent-1529"
   scoped = f"{parent_id}:agent:{hashlib.sha256(raw_child.encode('utf-8')).hexdigest()[:24]}"
   self.assertEqual(architect_escalation._lineage_parent_ids(proj, ":agent:foo"), [])
   self.assertTrue(architect_escalation._matches_lineage(scoped, f"{parent_id}:agent:{raw_child}", parent_id))
   architect_intake.mark_escalation(proj, scoped, reason="two-strike-hotfix")
   self.assertIsNotNone(architect_intake.escalation_state(proj, scoped))
   # Forged/missing conversationId in metadata MUST NOT resolve parent_id or clear victim escalation
   forged_meta = json.dumps({"conversationId": "other-conv", "parent_conversation_id": parent_id})
   with mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": raw_child, "ANTIGRAVITY_SOURCE_METADATA": forged_meta, "ANTIGRAVITY_ROOT_CONVERSATION_ID": parent_id}, clear=False):
    self.assertEqual(architect_escalation._lineage_parent_ids(proj, raw_child), [])
   missing_conv_meta = json.dumps({"parent_conversation_id": parent_id})
   with mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": raw_child, "ANTIGRAVITY_SOURCE_METADATA": missing_conv_meta, "ANTIGRAVITY_ROOT_CONVERSATION_ID": parent_id}, clear=False):
    self.assertEqual(architect_escalation._lineage_parent_ids(proj, raw_child), [])
   # Verified conversationId matches raw_child -> clears scoped escalation
   good_meta = json.dumps({"conversationId": raw_child, "rootConversationId": parent_id})
   with mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": raw_child, "ANTIGRAVITY_SOURCE_METADATA": good_meta}, clear=False):
    out = io.StringIO()
    with redirect_stdout(out):
     rc = architect_escalation.main(["replan", "--rca", "root cause fixed", "--project", str(proj)])
    self.assertEqual(rc, 0)
   self.assertIsNone(architect_intake.escalation_state(proj, scoped))
   self.assertEqual(architect_intake.write_block("Edit", proj, scoped, is_subagent=True), "")
  # #1529 CodeQL #85 & #45-#48/#87 + R2 malformed IPv6 URL guard
  self.assertTrue(ticket_evidence._has_github_issue_url("tracked https://github.com/AutomatestHQ/chaos-engine/issues/1529"))
  self.assertFalse(ticket_evidence._has_github_issue_url("https://evil.example/github.com/a/b/issues/1529"))
  self.assertFalse(ticket_evidence._has_github_issue_url("see https://[invalid-ipv6"))
  self.assertEqual(wup._channel_kind("https://api.github.com/repos/a/b/releases/latest", "1.0.0"), "github-tag")
  self.assertIsNone(wup._channel_kind("https://evil.example/api.github.com/releases/latest", "1.0.0"))
  self.assertIsNone(wup._channel_kind("https://evil.example/pypi.org/pkg", "1.0.0"))
  self.assertIsNone(wup._channel_kind("https://[invalid-ipv6/pypi.org", "1.0.0"))
 def test_1521_dependabot_vulnerability_alerts_audit(self) -> None:
  import check_dependabot_guardrail as dg
  self.assertEqual(dg.audit_vulnerability_alerts(["AutomatestHQ/chaos-engine"], checker=lambda _r: (True, "HTTP/2.0 204 No Content")), [])
  bad = dg.audit_vulnerability_alerts(["AutomatestHQ/demo"], checker=lambda _r: (False, "HTTP/2.0 404 Not Found"))
  self.assertEqual(len(bad), 1)
  self.assertIn("vulnerability-alerts[AutomatestHQ/demo]", bad[0])
  # R1 P2 #7: reject path-traversal slugs & anchor HTTP 204 regex
  for bad_slug in ("../..", "./repo", "owner/..", "owner/."):
   ok, msg = dg._gh_check_vulnerability_alerts(bad_slug)
   self.assertFalse(ok)
   self.assertIn("invalid repo slug", msg)
  self.assertTrue(dg._HTTP_204_RE.match("HTTP/2.0 204 No Content"))
  self.assertFalse(dg._HTTP_204_RE.match("HTTP/2.0 404 Not Found 204"))
if __name__ == "__main__":
 unittest.main()
