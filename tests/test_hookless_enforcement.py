"""Tests for deterministic hookless bot enforcement (Phases 1-7)."""
from __future__ import annotations
import hashlib, hmac, json, os, sqlite3, subprocess, sys, tempfile, unittest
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
                dry = "python3 /x/tool.py install --scope user --dry-run"
                self.assertIsNone(entry_gate.check_pretool("Shell", {"command": dry}, session_id="", root=r))
                for bad in (dry + "; rm -rf a", dry + " > f", "rm -rf a --dry-run", "python3 /x/tool.py install --scope user"):
                    self.assertIsNotNone(entry_gate.check_pretool("Shell", {"command": bad}, session_id="", root=r), bad)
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
        with tempfile.TemporaryDirectory() as zed_tmp:
            zed = Path(zed_tmp)
            (zed / ".rules").write_text("@AGENTS.md\nRead `.chaos-engine/references/bot-entry.md`\n", encoding="utf-8")
            cleared = {k: v for k, v in os.environ.items() if k != "CHAOS_ENGINE_HOST"}
            with mock.patch.dict(os.environ, cleared, clear=True):
                ok, reason = git_hooks.check_hookless_entry_receipt(zed)
                self.assertFalse(ok)
                self.assertIn("zed", reason)
            with mock.patch.dict(os.environ, {**cleared, "CLAUDECODE": "1"}, clear=True):
                self.assertTrue(git_hooks.check_hookless_entry_receipt(zed)[0])
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "crush", "CHAOS_ENGINE_SESSION_ID": "s-new"}):
                entry_gate.mark_entrypoint_acked("s-old", root=zed, host_id="crush")
                entry_gate.mark_session_injected("s-new", root=zed, heal_chaosbrain=False)
                self.assertFalse(git_hooks.check_hookless_entry_receipt(zed)[0])
                self.assertIsNotNone(entry_gate.check_pretool("Write", {"path": "a"}, session_id="s-new", root=zed))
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
                parsed = launch._launch_options(["launch.py", *command.split()[2:]])
                self.assertIn(parsed[0], {"crush", "muse-code", "goose", "windsurf"})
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
        with tempfile.TemporaryDirectory() as copied_tmp:
            copied_root = Path(copied_tmp)
            (copied_root / "harness").symlink_to(REPO / "harness", target_is_directory=True)
            copied = copied_root / "chaos-engine-hooks"
            copied.mkdir()
            (copied / "git_hooks.py").write_bytes((REPO / "harness/runtime/git_hooks.py").read_bytes())
            import importlib.util
            spec = importlib.util.spec_from_file_location("ce_copied_git_hooks", copied / "git_hooks.py")
            copied_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(copied_mod)
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "crush"}, clear=False):
                self.assertFalse(copied_mod.check_hookless_entry_receipt(copied_root)[0])
            self.assertEqual(verify_turn.main(["--host", "ader"]), 2)
            self.assertEqual(
                entry_gate.derive_fallback_session_id("crush", copied_root, 1),
                entry_gate.derive_fallback_session_id("crush", copied_root, 99),
            )

    def _hookless_project(self, root: Path) -> Path:
        (root / "harness").symlink_to(REPO / "harness", target_is_directory=True)
        (root / "VERSION").write_text("0\n", encoding="utf-8")
        (root / ".git").mkdir()
        return root

    def _launch(self, root: Path, host: str, payload: dict, extra_env: dict | None = None) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["CHAOS_ENGINE_HOST"] = host
        env["CHAOS_ENGINE_IDENTITY_POLICY"] = "degrade"
        env.pop("CHAOS_ENGINE_SESSION_ID", None)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(REPO / "harness/hooks/launch.py"), host, "PreToolUse"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=root,
            env=env,
            check=False,
        )

    def test_live_guard_and_launch_deny_without_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            root = self._hookless_project(Path(t))
            blank = {"hook_event_name": "PreToolUse", "cwd": str(root), "tool_name": "Write", "tool_input": {"path": "a.py", "content": "x"}}
            first = self._launch(root, "crush", blank)
            self.assertEqual(first.returncode, 2, first.stderr + first.stdout)
            self.assertIn("entry gate", (first.stderr + first.stdout).casefold())
            for _ in range(4):
                again = self._launch(root, "crush", blank)
                self.assertEqual(again.returncode, 2, again.stderr + again.stdout)
            openbot = self._launch(root, "openbot", blank)
            self.assertEqual(openbot.returncode, 2, openbot.stderr + openbot.stdout)
            windsurf_payload = {"agent_action_name": "pre_write_code", "tool_info": {"file_path": str(root / "a.py"), "content": "x"}, "cwd": str(root)}
            env = os.environ.copy()
            env["CHAOS_ENGINE_HOST"] = "windsurf"
            env["CHAOS_ENGINE_IDENTITY_POLICY"] = "degrade"
            windsurf = subprocess.run(
                [sys.executable, str(REPO / "harness/hooks/launch.py"), "windsurf"],
                input=json.dumps(windsurf_payload),
                text=True,
                capture_output=True,
                cwd=root,
                env=env,
                check=False,
            )
            self.assertEqual(windsurf.returncode, 2, windsurf.stderr + windsurf.stdout)
            self.assertIn("entry gate", (windsurf.stderr + windsurf.stdout).casefold())
            native = (
                {"agent_action_name": "pre_write_code", "tool_info": {"file_path": str(root / "a.py"), "edits": []}},
                {"agent_action_name": "pre_run_command", "tool_info": {"command_line": "rm -rf a.py", "cwd": str(root)}},
            )
            for payload in native:
                live = self._launch(root, "windsurf", payload)
                self.assertEqual(live.returncode, 2, live.stderr + live.stdout)
            shimmed = self._launch(root, "openbot", blank, {"CLAUDE_CODE_ENTRYPOINT": "openbot", "CODEX_THREAD_ID": "x"})
            self.assertEqual(shimmed.returncode, 2, shimmed.stderr + shimmed.stdout)
            sid = entry_gate.derive_fallback_session_id(host="crush", cwd=root)
            entry_gate.mark_entrypoint_acked(sid, root=root, host_id="crush")
            acked = self._launch(root, "crush", blank)
            self.assertNotIn("entry gate", (acked.stderr + acked.stdout).casefold())
            missing = Path(t) / "missing-gate"
            missing.mkdir()
            self._hookless_project(missing)
            gate = missing / "harness" / "hooks" / "entry_gate.py"
            # live missing-gate proof uses a copied overlay so the repo file stays put
            overlay = missing / ".chaos-engine"
            overlay.mkdir()
            for rel in ("hooks", "runtime"):
                src = REPO / "harness" / rel
                dst = overlay / rel
                dst.mkdir(parents=True)
                for item in src.iterdir():
                    target = dst / item.name
                    if item.is_dir():
                        target.symlink_to(item, target_is_directory=True)
                    else:
                        target.symlink_to(item)
            (overlay / "hooks" / "entry_gate.py").unlink()
            denied = self._launch(missing, "crush", {"hook_event_name": "PreToolUse", "cwd": str(missing), "tool_name": "Write", "tool_input": {"path": "a.py"}})
            self.assertEqual(denied.returncode, 2, denied.stderr + denied.stdout)

    def test_copied_hook_session_id_uses_identity_file(self) -> None:
        import builtins
        real_import = builtins.__import__

        def blocked(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "runtime" or name.startswith("runtime."):
                raise ImportError(name)
            return real_import(name, globals, locals, fromlist, level)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "harness").symlink_to(REPO / "harness", target_is_directory=True)
            copied = root / "chaos-engine-hooks"
            copied.mkdir()
            (copied / "git_hooks.py").write_bytes((REPO / "harness" / "runtime" / "git_hooks.py").read_bytes())
            spec = __import__("importlib.util", fromlist=["util"]).spec_from_file_location("ce_copied_sid_hooks", copied / "git_hooks.py")
            copied_mod = __import__("importlib.util", fromlist=["util"]).module_from_spec(spec)
            spec.loader.exec_module(copied_mod)
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_SESSION_ID": "copied-sid"}):
                with mock.patch("builtins.__import__", side_effect=blocked):
                    self.assertEqual(copied_mod._strong_hookless_session_id(root), "copied-sid")

    def test_copied_hook_session_id_uses_user_payload(self) -> None:
        import builtins
        real_import = builtins.__import__

        def blocked(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "runtime" or name.startswith("runtime."):
                raise ImportError(name)
            return real_import(name, globals, locals, fromlist, level)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            user = root / "user"
            payload = user / "payload" / "abc" / "runtime"
            payload.mkdir(parents=True)
            (payload / "session_identity.py").symlink_to(REPO / "harness" / "runtime" / "session_identity.py")
            (user / "user-receipt.json").write_text('{"commit":"abc"}\n', encoding="utf-8")
            copied = root / "hooks"
            copied.mkdir()
            (copied / "git_hooks.py").write_bytes((REPO / "harness" / "runtime" / "git_hooks.py").read_bytes())
            util = __import__("importlib.util", fromlist=["util"])
            spec = util.spec_from_file_location("ce_copied_user_payload_hooks", copied / "git_hooks.py")
            copied_mod = util.module_from_spec(spec)
            spec.loader.exec_module(copied_mod)
            env = {"CHAOS_ENGINE_USER_DIR": str(user), "CHAOS_ENGINE_SESSION_ID": "payload-sid"}
            with mock.patch.dict(os.environ, env):
                with mock.patch("builtins.__import__", side_effect=blocked):
                    self.assertEqual(copied_mod._strong_hookless_session_id(root / "project"), "payload-sid")

if __name__ == "__main__":
    unittest.main()
