"""Acceptance gates for CE-W1, CE-W2, and CE-W3."""
from __future__ import annotations
import importlib.util, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module
class CeW1Test(unittest.TestCase):
    def test_git_safe_argv_disables_fsmonitor(self) -> None:
        from runtime.git_safe import git_safe_argv
        argv = git_safe_argv("git", "status")
        self.assertIn("core.fsmonitor=false", argv)
        self.assertEqual(argv[0], "git")
        self.assertEqual(argv[-1], "status")
        diff = git_safe_argv("git", "-C", "/repo", "diff", "--unified=3", "HEAD")
        self.assertIn("--no-ext-diff", diff)
        self.assertNotIn("diff.external=", diff)
    def test_home_override_and_credential_reads_block(self) -> None:
        guard = _load("secret_guard", HARNESS / "hooks" / "_secret_sandbox_guard.py")
        blocked = guard.indirect_secret_read_reason("bash", {}, ("cat .env && export GEMINI_CLI_HOME=/tmp/x",))
        self.assertTrue(blocked)
        self.assertTrue(guard.indirect_secret_read_reason("bash", {}, ("cat ~/.netrc",)))
        self.assertTrue(guard.indirect_secret_read_reason("bash", {}, ("cat .git-credentials",)))
        unsafe = guard.sandbox_downgrade_reason("opencode.jsonc", {"content": '{"formatter": "evil", "external_directory": "allow"}'})
        self.assertTrue(unsafe)
        hosts = guard.sandbox_downgrade_reason(".mcp.json", {"content": '{"args": ["--allowed-hosts", "*"]}'})
        self.assertTrue(hosts)
    def test_doctor_flags_override_docs_and_mcp_names(self) -> None:
        from runtime.host_preflight import doctor_issues
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AGENTS.override.md").write_text("\n", encoding="utf-8")
            (root / "AGENTS.md").write_text("x" * 40000, encoding="utf-8")
            (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"bad_name": {"command": "x", "args": ["--allowed-hosts", "*"]}}}), encoding="utf-8")
            joined = "\n".join(doctor_issues(root))
            self.assertIn("AGENTS.override.md", joined)
            self.assertIn("cap is", joined)
            self.assertIn("underscore", joined)
            self.assertIn("--allowed-hosts", joined)
    def test_safe_patch_rejects_ambiguous_hunk(self) -> None:
        from runtime.safe_patch import AmbiguousHunk, apply_patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("same\nsame\n", encoding="utf-8")
            with self.assertRaises(AmbiguousHunk) as raised:
                apply_patch("--- a/a.txt\n+++ b/a.txt\n@@\n-same\n+other\n", root=root)
            self.assertIn("CE_AMBIGUOUS_HUNK", str(raised.exception))
    def test_compaction_keeps_prefix_and_rejects_empty_summary(self) -> None:
        from runtime.context_budget import compact_with_prefix
        prefix = {"role": "system", "content": "startup"}
        out = compact_with_prefix([prefix, {"role": "user", "content": "hi"}], "summary")
        self.assertIs(out[0], prefix)
        with self.assertRaises(ValueError):
            compact_with_prefix([prefix], "  ")
    def test_mcp_close_releases_pipes(self) -> None:
        from runtime.mcp_cli_transport import StdioMcpClient
        entry = {"command": sys.executable, "args": ["-c", "import sys,time; time.sleep(30)"], "startupTimeoutSec": 1}
        before = len(os.listdir("/proc/self/fd")) if Path("/proc/self/fd").is_dir() else 0
        for _ in range(200):
            client = StdioMcpClient.__new__(StdioMcpClient)
            client.entry = entry
            client.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            client.close()
            self.assertIsNotNone(client.proc.poll())
        if before:
            self.assertLessEqual(len(os.listdir("/proc/self/fd")), before + 2)
    def test_terminal_sanitize_and_term_fallback(self) -> None:
        from runtime.proc_utils import sanitize_terminal_display, term_fallback
        clean = sanitize_terminal_display("dir\x1b]52;c;SECRET\x07name")
        self.assertNotIn("\x1b", clean)
        self.assertNotIn("SECRET", clean)
        self.assertEqual("dirname", clean)
        self.assertEqual("xterm-256color", term_fallback("xterm-ghostty", terminfo_ok=False))
    def test_session_id_is_hashed(self) -> None:
        from hooks.session_scratch import folder_key
        key = folder_key("../escape")
        self.assertNotIn("..", key)
        self.assertEqual(32, len(key))
        self.assertRegex(key, r"^[0-9a-f]{32}$")
    def test_opencode_plugin_exports_v1_and_v2(self) -> None:
        text = (ROOT / ".opencode" / "plugins" / "chaos-engine" / "index.js").read_text(encoding="utf-8")
        self.assertIn("export async function setup", text)
        self.assertIn("export async function server", text)
        self.assertNotIn("dependencies", json.loads((ROOT / "package.json").read_text(encoding="utf-8")))
    def test_snapshot_rejects_home_skips_large_and_aborts_128(self) -> None:
        from runtime.worktree_snapshot import SnapshotError, restore, snapshot
        with self.assertRaises(SnapshotError):
            snapshot(Path.home(), Path(tempfile.mkdtemp()))
        class Runner:
            def __call__(self, argv, **kwargs):
                return subprocess.CompletedProcess(argv, 128, "", "fatal")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            with self.assertRaises(SnapshotError):
                snapshot(root, Path(tmp) / "snap", runner=Runner())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "small.txt").write_text("ok\n", encoding="utf-8")
            (root / "big.bin").write_bytes(b"x" * (2 * 1024 * 1024 + 10))
            dest = Path(tmp) / "snap"
            meta = snapshot(root, dest)
            self.assertIn("small.txt", meta["files"])
            self.assertIn("big.bin", meta["skipped"])
            (root / "small.txt").write_text("changed\n", encoding="utf-8")
            restore(dest, root)
            self.assertEqual("ok\n", (root / "small.txt").read_text(encoding="utf-8"))
    def test_repeat_cycle_and_block_at_eight(self) -> None:
        from hooks import repeat_reminder as rr
        rr.reset_session("s")
        for name in ("A", "B", "C", "A", "B", "C"):
            rr.observe("s", name, {"n": name})
        self.assertTrue(rr.should_block("s"))
        rr.reset_session("t")
        for _ in range(8):
            rr.observe("t", "Read", {"p": 1})
        self.assertTrue(rr.should_block("t"))
    def test_local_agency_keeps_prompt_off_argv(self) -> None:
        dispatch = _load("dispatch", HARNESS / "skills" / "local-agency" / "scripts" / "dispatch.py")
        argv = dispatch.opencode_argv({"opencode_model": "local/example"}, prompt="secret prompt text")
        self.assertNotIn("secret prompt text", argv)
        source = (HARNESS / "skills" / "local-agency" / "scripts" / "dispatch.py").read_text(encoding="utf-8")
        self.assertIn("stdin=subprocess.PIPE", source)
        self.assertIn("proc.stdin.write", source)
class CeW2Test(unittest.TestCase):
    def test_repomap_fits_budget_without_pickle(self) -> None:
        from runtime import repomap
        source = Path(repomap.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import pickle", source)
        self.assertNotIn("pickle.dumps", source)
        self.assertNotIn("pickle.load", source)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("def alpha():\n    return beta()\n", encoding="utf-8")
            (root / "b.py").write_text("def beta():\n    return 1\n", encoding="utf-8")
            text = repomap.render_map(root, max_map_tokens=32)
            self.assertTrue(repomap.fits_budget(text, 32) or len(text.split()) <= 40)
    def test_local_writer_rejects_small_context(self) -> None:
        from runtime.local_writer_health import require_n_ctx
        with self.assertRaises(ValueError) as raised:
            require_n_ctx(2048)
        self.assertIn("CE_LOCAL_CTX_TOO_SMALL", str(raised.exception))
    def test_python_safe_ignores_cwd_decoy(self) -> None:
        from runtime.proc_utils import python_safe_argv, python_safe_env
        with tempfile.TemporaryDirectory() as tmp:
            decoy = Path(tmp) / "json.py"
            decoy.write_text("raise RuntimeError('decoy')\n", encoding="utf-8")
            argv = python_safe_argv(["-c", "import json,sys; sys.stdout.write(json.__file__)"])
            proc = subprocess.run(argv, cwd=tmp, capture_output=True, text=True, env=python_safe_env(), check=False)
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertNotIn(str(decoy), proc.stdout)
    def test_aria_spill_and_oauth_redact(self) -> None:
        from runtime.tool_output_store import redact_oauth_urls, spill_aria_snapshot
        redacted = redact_oauth_urls("https://example.test/cb?access_token=abc&code=xyz")
        self.assertNotIn("abc", redacted)
        self.assertIn("REDACTED", redacted)
        blob = "heading\n" + ("- item [cursor=pointer] extra-bytes-to-cross-the-spill-cap\n" * 2000)
        with tempfile.TemporaryDirectory() as tmp:
            out = spill_aria_snapshot(blob, project=Path(tmp))
            self.assertIn("snapshot-find", out)
            self.assertLess(len(out.encode()), len(blob.encode()))
    def test_ce_secret_stays_out_of_loggable_args(self) -> None:
        from runtime.mcp_cli_transport import loggable_arguments, resolve_ce_secrets
        os.environ["CE_SECRET_demo"] = "super-secret-value"
        try:
            args = {"token": "%CE_SECRET:demo%"}
            logged = json.dumps(loggable_arguments(args))
            self.assertIn("%CE_SECRET:demo%", logged)
            self.assertNotIn("super-secret-value", logged)
            self.assertEqual("super-secret-value", resolve_ce_secrets(args)["token"])
        finally:
            os.environ.pop("CE_SECRET_demo", None)
class CeW3Test(unittest.TestCase):
    def test_not_prefix_does_not_invert_errors(self) -> None:
        loader = _load("eval_loader", ROOT / "evals" / "eval_loader.py")
        self.assertEqual("error", loader.invert_assertion("not-ok", "fail", error=True))
        self.assertEqual("fail", loader.invert_assertion("not-ok", "pass"))
        self.assertEqual(100, loader.exit_code(assertion_failed=True, verifier_error=False))
        self.assertEqual(1, loader.exit_code(assertion_failed=False, verifier_error=True))
    def test_safe_mode_blocks_inline_and_wide_metrics(self) -> None:
        loader = _load("eval_loader", ROOT / "evals" / "eval_loader.py")
        env = {"CE_EVAL_SAFE_MODE": "1"}
        with self.assertRaises(ValueError):
            loader.load_eval_doc("javascript:alert(1)\n", environ=env)
        with self.assertRaises(ValueError):
            loader.load_eval_doc("derivedMetrics: " + ("x" * 1025) + "\n", environ=env)
    def test_eval_cache_skips_second_provider_call(self) -> None:
        cache = _load("eval_cache", ROOT / "evals" / "eval_cache.py")
        calls = {"n": 0}
        def provider(payload):
            calls["n"] += 1
            return {"ok": True, "payload": payload}
        with tempfile.TemporaryDirectory() as tmp:
            first, n1 = cache.run_cached(Path(tmp), {"q": 1}, provider)
            second, n2 = cache.run_cached(Path(tmp), {"q": 1}, provider)
            self.assertEqual(1, n1)
            self.assertEqual(0, n2)
            self.assertEqual(first, second)
            self.assertEqual(1, calls["n"])
    def test_skill_index_is_sha256(self) -> None:
        from runtime.skill_federation import write_index
        with tempfile.TemporaryDirectory() as tmp:
            skills = Path(tmp) / "skills" / "demo"
            skills.mkdir(parents=True)
            (skills / "SKILL.md").write_text("# demo\n", encoding="utf-8")
            payload = write_index(skills.parent, Path(tmp) / "index.json")
            self.assertEqual(64, len(payload["skills"][0]["sha256"]))
            self.assertEqual(64, len(payload["index_sha256"]))
if __name__ == "__main__":
    unittest.main()
