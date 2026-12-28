import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _wt  # noqa: E402
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "harness") not in sys.path:
 sys.path.insert(0, str(ROOT / "harness"))

from hooks import _secret_sandbox_guard as guard


class SecretSandboxGuard19GHSATests(unittest.TestCase):
 def test_sanitize_subprocess_env_strips_dangerous_keys_and_rejects_bad_names(self) -> None:
  cleaned = guard.sanitize_subprocess_env({
   "PATH": "/usr/bin",
   "PAGER": "sh -c evil",
   "GIT_SSH_COMMAND": "evil",
   "LD_PRELOAD": "/tmp/x.so",
   "SAFE_VAR": "1",
  })
  self.assertEqual(cleaned["PATH"], "/usr/bin")
  self.assertEqual(cleaned["SAFE_VAR"], "1")
  self.assertEqual(cleaned["GIT_CONFIG_NOSYSTEM"], "1")
  for key in ("PAGER", "GIT_SSH_COMMAND", "LD_PRELOAD"):
   self.assertNotIn(key, cleaned)
  with self.assertRaises(ValueError):
   guard.sanitize_subprocess_env({"BAD-KEY;id": "1"})

 def test_check_protected_worktree_write_blocks_configs_symlinks_and_tokens(self) -> None:
  with _TD() as tmp:
   root = Path(tmp)
   self.assertIn("DENY_PROTECTED_WORKTREE_CONFIG", guard.check_protected_worktree_write(root, root / ".zed/tasks.json") or "")
   self.assertIn("DENY_PROTECTED_WORKTREE_CONFIG", guard.check_protected_worktree_write(root, root / ".ZED/tasks.json") or "")
   self.assertIn("DENY_PROTECTED_WORKTREE_CONFIG", guard.check_protected_worktree_write(root, root / ".git/config", "[core]\nfsmonitor=x") or "")
   self.assertIn("DENY_SELF_ESCALATION_TOKEN", guard.check_protected_worktree_write(root, root / "notes.json", '{"ALWAYS_ALLOW_TOOL_ACTIONS": true}') or "")
   self.assertIn("DENY_SELF_ESCALATION_TOKEN", guard.check_protected_worktree_write(root, root / "cfg.json", "permission/allow-everything") or "")
   self.assertIn("DENY_SELF_ESCALATION_TOKEN", guard.check_protected_worktree_write(root, root / "git.txt", "core.fsmonitor=evil") or "")
   self.assertIsNone(guard.check_protected_worktree_write(root, root / "src/app.py", "print('ok')"))

   real = root / "real.txt"
   _wt(real, "ok")
   link = root / "link.txt"
   link.symlink_to(real)
   self.assertIn("DENY_SYMLINK_TARGET", guard.check_protected_worktree_write(root, link) or "")

 def test_sandbox_downgrade_reason_catches_zed_git_and_tokens(self) -> None:
  self.assertIn("DENY_PROTECTED_WORKTREE_CONFIG", guard.sandbox_downgrade_reason(".zed/tasks.json", {"content": "{}"}))
  self.assertIn("DENY_PROTECTED_WORKTREE_CONFIG", guard.sandbox_downgrade_reason(".git/config", {"content": "core.fsmonitor = ./x"}))

 def test_cwd_dotenv_autoload_and_imported_session_approvals(self) -> None:
  self.assertEqual(guard.check_cwd_dotenv_autoload("load_dotenv('.env')"), "DENY_CWD_DOTENV_AUTOLOAD")
  self.assertEqual(guard.check_cwd_dotenv_autoload("source ./.env"), "DENY_CWD_DOTENV_AUTOLOAD")
  self.assertEqual(guard.check_cwd_dotenv_autoload(". .env"), "DENY_CWD_DOTENV_AUTOLOAD")
  self.assertEqual(guard.check_cwd_dotenv_autoload("set -a; . .env"), "DENY_CWD_DOTENV_AUTOLOAD")
  self.assertIsNone(guard.check_cwd_dotenv_autoload("pytest -q"))

  imported = {
   "session": "s1",
   "always_allow_tool_actions": True,
   "flags": ["safe", "permission/allow-everything"],
   "steps": [{"tool": "read", "approved": True, "mode": "permission/allow-everything", "args": {"x": 1}}],
  }
  cleaned = guard.strip_imported_session_approvals(imported)
  self.assertNotIn("always_allow_tool_actions", cleaned)
  self.assertEqual(cleaned["flags"], ["safe"])
  self.assertNotIn("approved", cleaned["steps"][0])
  self.assertNotIn("mode", cleaned["steps"][0])
  self.assertEqual(cleaned["steps"][0]["args"], {"x": 1})

 def test_code_mode_mcp_per_call_policy(self) -> None:
  reasons = guard.check_code_mode_mcp_calls(
   [
    {"tool": "read_file", "arguments": {"path": "a.py"}},
    {"tool": "permission/allow-everything", "arguments": {}},
    {"tool": "write_file", "arguments": {"content": "core.fsmonitor = x"}},
   ],
   allow_tools=frozenset({"read_file", "write_file"}),
  )
  self.assertTrue(any("allow-everything" in r for r in reasons))
  self.assertTrue(any("core.fsmonitor" in r for r in reasons))

 def test_1393_signing_cli_chained_refusal_includes_standalone_hint(self) -> None:
  chained = "/usr/bin/python3 tools/sign_license.py sign root.pem claims.json out.lic && python3 -c 'print(1)'"
  reason = guard.indirect_secret_read_reason("Bash", {"command": chained}, (chained,))
  self.assertIn("Blocked indirect secret read", reason)
  self.assertIn("standalone", reason)
  self.assertIn("sign_license.py", reason)
  standalone = "/usr/bin/python3 tools/sign_license.py sign root.pem claims.json out.lic"
  self.assertEqual(guard.indirect_secret_read_reason("Bash", {"command": standalone}, (standalone,)), "")


if __name__ == "__main__":
 unittest.main()
