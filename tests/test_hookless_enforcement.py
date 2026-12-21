"""Tests for deterministic hookless bot enforcement (Phases 1-7)."""
from __future__ import annotations
import hashlib, hmac, json, os, sqlite3, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "harness"))
from hooks import entry_gate
from hooks import guard, launch
from runtime import aider_host, cob_openbot, git_hooks, grok_bot_host, hook_surfaces, hookless_adapters, hosts, mcp_entry_gate_server, openbot_host, verify_turn
import tool as ce_tool

class TestHooklessEnforcement(unittest.TestCase):
    def test_phase1_receipt_and_nonce(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            r = Path(t)
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "openbot"}, clear=False):
                self.assertIsNotNone(entry_gate.check_pretool("Write", {"path": "a"}, session_id="", root=r))
            sid = entry_gate.derive_fallback_session_id("openbot", r, 123)
            st, _, info = entry_gate.verify_or_rotate_epoch_nonce(sid, "", root=r, host="openbot")
            self.assertEqual((st, info["epochNonce"].startswith("CE-EPOCH-")), ("uninitialized", True))
            entry_gate.mark_entrypoint_acked(sid, root=r, host_id="openbot", epoch_nonce=info["epochNonce"])
            self.assertEqual(entry_gate.verify_or_rotate_epoch_nonce(sid, info["epochNonce"], root=r)[0], "ok")
            cst, cstate, cinfo = entry_gate.verify_or_rotate_epoch_nonce(sid, "bad", root=r)
            self.assertEqual((cst, cinfo["code"]), ("compacted", "NONCE_EVICTED_BY_COMPACTION"))
            self.assertNotEqual(cstate["epochNonce"], info["epochNonce"])

    def test_phase2_mcp_gate(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            r = Path(t)
            self.assertIn("SESSION_UNINITIALIZED", mcp_entry_gate_server.handle_tool_call("chaos_status", {"session_id": "s1"}, root=r)["content"][0]["text"])
            n = json.loads(mcp_entry_gate_server.handle_tool_call("chaos_bootstrap", {"session_id": "s1"}, root=r)["content"][0]["text"])["epochNonce"]
            self.assertFalse(mcp_entry_gate_server.handle_tool_call("chaos_status", {"session_id": "s1", "ce_nonce": n}, root=r)["isError"])
            ev = json.loads(mcp_entry_gate_server.handle_tool_call("chaos_status", {"session_id": "s1", "ce_nonce": "bad"}, root=r)["content"][0]["text"])
            self.assertEqual(ev["code"], "NONCE_EVICTED_BY_COMPACTION")
            self.assertLessEqual(len(ev["capsule"]), 400)

    def test_phase3_openbot(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            r = Path(t)
            self.assertIn(".openbot/bin/chaos-acp-shim", openbot_host.emit_openbot_bundle(r))
            con = sqlite3.connect(r / "openbot.sqlite")
            try:
                con.execute("CREATE TABLE t (x INT)"); con.commit()
            finally:
                con.close()
            self.assertEqual(openbot_host.sync_openbot_sqlite_mcp(r)["status"], "ok")
            self.assertEqual(cob_openbot.export_tenant(r / "ten", [{"id": "s1", "skill_tools": ["read"]}])["cedar_policy"], "chaos-entry-gate.cedar")
            self.assertEqual(cob_openbot.evict_aged([{"kind": "skill"}, {"kind": "t"}, {"kind": "t"}, {"kind": "t"}], cob_openbot.AGED_TOOL_TOKENS + 1)[0]["kind"], "skill")

    def test_phase4_5_6_7(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            r = Path(t)
            aider_host.emit_aider_bundle(r)
            self.assertIn("git-commit-verify: true", (r / ".aider.conf.yml").read_text())
            (r / "d").mkdir()
            self.assertTrue(aider_host.validate_read_entries(["d"], r))
            grok_bot_host.emit_grok_bot_bundle(r)
            sig = hmac.new(b"whsec_k", b"{}", hashlib.sha256).hexdigest()
            self.assertTrue(grok_bot_host.verify_inference_signature(b"{}", f"sha256={sig}", "whsec_k"))
            self.assertEqual(hook_surfaces.PROVIDER_SPECS_2026["grok"]["pretool_fail_closed_exit"], 2)
            em = hookless_adapters.emit_adapters(r, "all-hookless")
            for rel in (".muse/hooks.json", ".crush.json", ".goosehints", ".junie/AGENTS.md", ".windsurf/hooks.json", ".rules", ".clinerules", ".roo/rules/chaos-engine.md"):
                self.assertIn(rel, em)
            self.assertFalse(hosts._path_allowed_for_hosts(".openbot/chaos-engine.json", frozenset({"claude"})))
            self.assertTrue(hosts._path_allowed_for_hosts(".aider.conf.yml", frozenset({"aider"})))
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "aider", "CHAOS_ENGINE_SESSION_ID": "g1"}):
                self.assertFalse(git_hooks.check_hookless_entry_receipt(r)[0])
                entry_gate.mark_entrypoint_acked("g1", root=r, host_id="aider")
                self.assertTrue(git_hooks.check_hookless_entry_receipt(r)[0])
        self.assertEqual(json.loads((REPO / "harness/manifests/always-loaded-budget.json").read_text())["bytes"], 7086)
        self.assertEqual(hosts.competing_policy_errors(REPO), [])

    def test_live_entrypoints_enforce_hookless_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            r = Path(t)
            blank = {"hook_event_name": "PreToolUse", "cwd": str(r), "tool_name": "Write", "tool_input": {"path": "a.py"}}
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "crush"}, clear=False):
                self.assertIn("entry gate", guard.entry_gate_pretool_reason(blank, "PreToolUse"))
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "claude"}, clear=False):
                self.assertEqual(guard.entry_gate_pretool_reason(blank, "PreToolUse"), "")
            self.assertIn("--check-hookless-receipt", git_hooks.hook_text("pre-commit"))
            self.assertIn("secret_guard.py", git_hooks.hook_text("pre-commit"))
            emitted = hookless_adapters.emit_adapters(r, "all-hookless")
            self.assertTrue(emitted)
            crush = json.loads((r / ".crush.json").read_text(encoding="utf-8"))
            muse = json.loads((r / ".muse/hooks.json").read_text(encoding="utf-8"))
            goose = json.loads((r / ".goose/plugins/chaos-engine/hooks/hooks.json").read_text(encoding="utf-8"))
            windsurf = json.loads((r / ".windsurf/hooks.json").read_text(encoding="utf-8"))
            commands = [
                crush["hooks"]["PreToolUse"]["command"],
                muse["hooks"]["PreToolUse"][0]["command"],
                goose["PreToolUse"][0]["command"],
                windsurf["hooks"]["pre_write_code"][0]["command"],
            ]
            for command in commands:
                self.assertNotIn("--host", command)
                host = command.rsplit(" ", 1)[-1]
                parsed = launch._launch_options(["launch.py", *command.split()[2:]])
                self.assertEqual(parsed[0], host)
            self.assertEqual(launch._launch_options(["launch.py", "--host", "crush", "PreToolUse"])[0], "crush")
            self.assertIn("verify-turn --host aider", (r / ".aider.conf.yml").read_text(encoding="utf-8"))
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "aider"}, clear=False):
                cwd = os.getcwd()
                try:
                    os.chdir(r)
                    self.assertEqual(verify_turn.main(["--host", "aider"]), 2)
                    entry_gate.mark_entrypoint_acked(entry_gate.derive_fallback_session_id(host="aider", cwd=r), root=r, host_id="aider")
                    self.assertEqual(verify_turn.main(["--host", "aider"]), 0)
                finally:
                    os.chdir(cwd)
            missing = Path(t) / "no-gate"
            missing.mkdir()
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "openbot"}, clear=False):
                self.assertEqual(ce_tool.require_entry_receipt(missing, "pre-done", []), 2)
            copied = r / "chaos-engine-hooks"
            copied.mkdir()
            (copied / "git_hooks.py").write_bytes((REPO / "harness/runtime/git_hooks.py").read_bytes())
            import importlib.util
            spec = importlib.util.spec_from_file_location("ce_copied_git_hooks", copied / "git_hooks.py")
            copied_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(copied_mod)
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "crush"}, clear=False):
                self.assertFalse(copied_mod.check_hookless_entry_receipt(REPO)[0])

if __name__ == "__main__":
    unittest.main()
