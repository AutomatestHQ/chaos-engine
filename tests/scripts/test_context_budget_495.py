"""#495 REQ-1: Context-Budget Mode, Read-Only Detection, and Prefix-Order Invariant."""

from __future__ import annotations

import http.server
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, runtime_root, tool_entry, harness_root  # noqa: E402
CONTEXT_BUDGET = runtime_root(ROOT) / "context_budget.py"
LIFECYCLE = hooks_root(ROOT) / "lifecycle.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class ContextBudget495Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cb = _load(CONTEXT_BUDGET, "ce_context_budget_495")
        cls.lc = _load(LIFECYCLE, "ce_lifecycle_495")

    def _isolated_env(self, root: Path, **extra: str) -> dict[str, str]:
        for name in ("mempalace", "graphify", "registry", "tasks", "home"):
            (root / name).mkdir(exist_ok=True)
        env = os.environ.copy()
        env["CHAOS_ENGINE_MEMPALACE"] = str(root / "mempalace")
        env["CHAOS_ENGINE_GRAPHIFY_OUT"] = str(root / "graphify")
        env["CHAOS_ENGINE_STORE_REGISTRY"] = str(root / "registry")
        env["CHAOS_ENGINE_TASKS_DIR"] = str(root / "tasks")
        env["HOME"] = str(root / "home")
        env["USERPROFILE"] = str(root / "home")
        for key in ("CHAOS_ENGINE_CONTEXT_WINDOW", "CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD", "CHAOS_ENGINE_TOKEN_BUDGET", "CHAOS_ENGINE_HOST_CONFIG", "CHAOS_ENGINE_LOOPBACK_URL"):
            env.pop(key, None)
        env.update(extra)
        return env

    def test_req1_ac1_env_and_threshold_detection(self) -> None:
        with _TD() as td:
            root = Path(td)
            r60 = subprocess.run([sys.executable, str(tool_entry(ROOT)), "entry", "--full"], cwd=ROOT, env=self._isolated_env(root, CHAOS_ENGINE_CONTEXT_WINDOW="60000"), capture_output=True, text=True, check=True)
            self.assertIn("context-budget: on (window 60000, source env)", r60.stdout)

            r300 = subprocess.run([sys.executable, str(tool_entry(ROOT)), "entry", "--full"], cwd=ROOT, env=self._isolated_env(root, CHAOS_ENGINE_CONTEXT_WINDOW="300000"), capture_output=True, text=True, check=True)
            self.assertIn("context-budget: off (window 300000, source env)", r300.stdout)

            r_thresh = subprocess.run(
                [sys.executable, str(tool_entry(ROOT)), "entry", "--full"],
                cwd=ROOT,
                env=self._isolated_env(root, CHAOS_ENGINE_CONTEXT_WINDOW="200000", CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD="128000"),
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("context-budget: off (window 200000, source env)", r_thresh.stdout)

    def test_req1_ac2_explicit_token_budget_override(self) -> None:
        with _TD() as td:
            root = Path(td)
            env_default = self._isolated_env(root, CHAOS_ENGINE_CONTEXT_WINDOW="60000")
            self.assertEqual("ultra-lean", self.lc.resolve_token_budget_mode(env_default, root))

            env_deep = self._isolated_env(root, CHAOS_ENGINE_CONTEXT_WINDOW="60000", CHAOS_ENGINE_TOKEN_BUDGET="deep")
            self.assertEqual("deep", self.lc.resolve_token_budget_mode(env_deep, root))
            r_deep = subprocess.run([sys.executable, str(tool_entry(ROOT)), "entry", "--full"], cwd=ROOT, env=env_deep, capture_output=True, text=True, check=True)
            self.assertIn("Token budget: deep", r_deep.stdout)

    def test_req1_ac3_host_config_readonly_mtime_unchanged(self) -> None:
        with _TD() as td:
            root = Path(td)
            cfg = root / "opencode.json"
            cfg.write_text(json.dumps({"provider": {"local": {"models": {"q": {"limit": {"context": 60000}}}}}}), encoding="utf-8")
            before = cfg.stat().st_mtime_ns
            env = self._isolated_env(root, CHAOS_ENGINE_HOST_CONFIG=str(cfg))
            info = self.cb.detect_context_budget(root, environ=env)
            after = cfg.stat().st_mtime_ns
            self.assertEqual(before, after)
            self.assertTrue(info["enabled"])
            self.assertEqual(60000, info["window"])
            self.assertEqual("host-config", info["source"])

    def test_req1_loopback_props_detection(self) -> None:
        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.path == "/props":
                    body = json.dumps({"default_generation_settings": {"n_ctx": 65536}}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *args):
                return

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            port = srv.server_address[1]
            with _TD() as td:
                env = self._isolated_env(Path(td), CHAOS_ENGINE_LOOPBACK_URL=f"http://127.0.0.1:{port}")
                info = self.cb.detect_context_budget(Path(td), environ=env)
            self.assertTrue(info["enabled"])
            self.assertEqual(65536, info["window"])
            self.assertEqual("loopback", info["source"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_req1_ac4_and_ac5_token_cap_safety_blocks_and_prefix_order(self) -> None:
        with _TD() as td:
            root = Path(td)
            env = self._isolated_env(root, CHAOS_ENGINE_CONTEXT_WINDOW="60000")
            # Seed an unfinished task in isolated tasks dir to test Prefix-Order Invariant.
            tasks_dir = Path(env["CHAOS_ENGINE_TASKS_DIR"])
            (tasks_dir / "t1.jsonl").write_text(json.dumps({"t": 1700000000, "step": "s1", "workdir": str(ROOT), "next": "finish I1"}) + "\n", encoding="utf-8")
            small_out = subprocess.check_output([sys.executable, str(tool_entry(ROOT)), "entry", "--full"], cwd=ROOT, env=env, text=True)
            # AC4: entry + loop card <= 1200 tokens (chars / 4).
            static_only = small_out.split("Unfinished tasks", 1)[0]
            self.assertLessEqual(len(static_only) // 4, 1200)
            self.assertIn("# Micro-Worker Loop Card", small_out)

            # Prefix-Order Invariant: static safety/loop cards MUST appear before dynamic Unfinished tasks.
            self.assertLess(small_out.index("<!-- CHAOSENGINE-IDENTITY-TRUTH:START -->"), small_out.index("Unfinished tasks"))
            self.assertLess(small_out.index("# Micro-Worker Loop Card"), small_out.index("Unfinished tasks"))

            # AC5: protected safety blocks byte-identical between lean and default profiles.
            identity = (harness_root(ROOT) / "identity.md").read_text(encoding="utf-8")
            start = identity.index("<!-- CHAOSENGINE-IDENTITY-TRUTH:START -->")
            end = identity.index("<!-- CHAOSENGINE-IDENTITY-TRUTH:END -->") + len("<!-- CHAOSENGINE-IDENTITY-TRUTH:END -->")
            truth_block = identity[start:end]
            ethics_block = (harness_root(ROOT) / "companions" / "ethics-card.md").read_text(encoding="utf-8").strip()

            default_out = subprocess.check_output([sys.executable, str(tool_entry(ROOT)), "entry", "--full"], cwd=ROOT, env=self._isolated_env(root), text=True)
            self.assertIn(truth_block, small_out)
            self.assertIn(truth_block, default_out)
            self.assertIn(ethics_block, small_out)
            self.assertIn(ethics_block, default_out)


class ProductReadBudget545Test(unittest.TestCase):
    """Issue 545: warn at 25 product reads, deny at 50, exempt retrieve."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._saved = {key: os.environ.get(key) for key in ("TMPDIR", "TEMP", "TMP")}
        for key in self._saved:
            os.environ[key] = self._tmpdir.name
        self.cb = _load(CONTEXT_BUDGET, "ce_context_budget_545")
        self.session = "issue-545-budget"

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmpdir.cleanup()

    def _read(self, name: str = "Read", mode: str = "orchestrated") -> None:
        note = self.cb.product_read_post_note(self.session, name, {"file_path": "harness/identity.md"}, (), execution_mode=mode)
        self.notes.append(note)

    def test_soft_warning_at_25_and_hard_deny_at_50(self) -> None:
        self.notes: list[str] = []
        for _ in range(24):
            self._read()
        self.assertTrue(all(note == "" for note in self.notes))
        self.assertIsNone(self.cb.product_read_block_reason(self.session, "Read", {"file_path": "harness/identity.md"}, (), execution_mode="orchestrated"))
        warning = self.cb.product_read_post_note(self.session, "Read", {"file_path": "harness/identity.md"}, (), execution_mode="orchestrated")
        self.assertIn("25", warning)
        self.assertIn("dispatch a scoped writer or consultant", warning.casefold())
        self.assertEqual("", self.cb.product_read_post_note(self.session, "Grep", {"pattern": "budget"}, (), execution_mode="orchestrated"))
        for _ in range(23):
            self.cb.product_read_post_note(self.session, "Read", {"file_path": "README.md"}, (), execution_mode="orchestrated")
        denied = self.cb.product_read_block_reason(self.session, "Read", {"file_path": "README.md"}, (), execution_mode="orchestrated")
        self.assertIsNotNone(denied)
        assert denied is not None
        self.assertIn("50", denied)
        self.assertIn("dispatch a scoped writer or consultant", denied.casefold())

    def test_retrieve_is_exempt_and_does_not_consume_the_deny(self) -> None:
        for _ in range(49):
            self.cb.product_read_post_note(self.session, "Read", {"file_path": "README.md"}, (), execution_mode="orchestrated")
        command = ("python3 harness/tool.py retrieve --store graphify",)
        self.assertIsNone(self.cb.product_read_block_reason(self.session, "Shell", {"command": command[0]}, command, execution_mode="orchestrated"))
        self.assertEqual("", self.cb.product_read_post_note(self.session, "Shell", {"command": command[0]}, command, execution_mode="orchestrated"), )
        denied = self.cb.product_read_block_reason(self.session, "Read", {"file_path": "README.md"}, (), execution_mode="orchestrated")
        self.assertIsNotNone(denied)

    def test_dispatch_stops_the_budget(self) -> None:
        for _ in range(49):
            self.cb.product_read_post_note(self.session, "Read", {"file_path": "README.md"}, (), execution_mode="orchestrated")
        self.assertIsNone(self.cb.product_read_block_reason(self.session, "Task", {}, (), execution_mode="orchestrated"))
        self.assertIsNone(self.cb.product_read_block_reason(self.session, "Read", {"file_path": "README.md"}, (), execution_mode="orchestrated"))

    def test_session_card_lists_titles_and_loads_at_most_five_topics(self) -> None:
        with _TD() as td:
            topics = Path(td) / ".memory" / "topics"
            topics.mkdir(parents=True)
            for index in range(1, 8):
                title = f"Loaded {index}" if index <= 5 else f"SECRET-{index}"
                (topics / f"{index:02d}-topic.md").write_text(f"# {title}\nbody\n", encoding="utf-8")
            note = self.cb.memory_session_note(Path(td))
        self.assertLessEqual(note["loaded"], 5)
        self.assertEqual(5, note["loaded"])
        self.assertEqual(7, note["listed"])
        self.assertIn("Loaded 1", note["text"])
        self.assertIn("Loaded 5", note["text"])
        self.assertIn("06-topic", note["text"])
        self.assertNotIn("SECRET-6", note["text"])
        self.assertNotIn("SECRET-7", note["text"])

    def test_fast_read_respects_execution_mode_at_the_hard_budget(self) -> None:
        launch = _load(hooks_root(ROOT) / "launch.py", "ce_launch_fast_budget")
        for mode, expect_allowed in (("single", True), ("orchestrated", False)):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "notes.txt").write_text("hi\n", encoding="utf-8")
                if mode == "orchestrated":
                    state = root / ".chaos-engine-state"
                    state.mkdir()
                    (state / "session-mode.json").write_text('{"mode": "orchestrated"}\n', encoding="utf-8")
                session_id = f"fast-budget-{mode}"
                payload = {"hook_event_name": "PreToolUse", "tool_name": "Read", "session_id": session_id, "tool_input": {"file_path": "notes.txt"}, }
                for _ in range(55):
                    self.cb.product_read_post_note(session_id, "Read", payload["tool_input"], execution_mode="orchestrated")
                allowed = launch._fast_handled(json.dumps(payload), root)
                self.assertEqual(expect_allowed, allowed)

    def _hook_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["TMPDIR"] = self._tmpdir.name
        env["TEMP"] = self._tmpdir.name
        env["TMP"] = self._tmpdir.name
        env["CHAOS_ENGINE_STORE_REFRESH"] = "0"
        env["CHAOS_ENGINE_PROTECTED_CHECKOUTS"] = str(ROOT)
        env.pop("CHAOS_ENGINE_HOST", None)
        return env

    def _run_hook(self, event: dict) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps(event), capture_output=True, text=True, check=False, env=self._hook_env(), cwd=str(ROOT))

    def test_hook_warns_at_25_denies_at_50_in_orchestrated_and_exempts_single(self) -> None:
        with _TD() as td:
            project = Path(td)
            state = project / ".chaos-engine-state"
            state.mkdir()
            (state / "session-mode.json").write_text('{"mode": "orchestrated"}\n', encoding="utf-8")
            for _ in range(24):
                self.cb.product_read_post_note(self.session, "Read", {"file_path": "README.md"}, (), root=project)
            warned = self._run_hook({"hook_event_name": "PostToolUse", "tool_name": "Read", "tool_input": {"file_path": "README.md"}, "session_id": self.session, "cwd": str(project), })
            self.assertEqual(0, warned.returncode, warned.stderr)
            self.assertIn("25", warned.stdout)
            self.assertIn("dispatch a scoped writer or consultant", warned.stdout.casefold())
            for _ in range(24):
                self.cb.product_read_post_note(self.session, "Read", {"file_path": "README.md"}, (), root=project)
            denied = self._run_hook({"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "README.md"}, "session_id": self.session, "cwd": str(project), })
            self.assertEqual(2, denied.returncode, denied.stdout + denied.stderr)
            self.assertIn("50", denied.stdout)
            retrieve = self._run_hook({"hook_event_name": "PreToolUse", "tool_name": "Shell", "tool_input": {"command": "python3 harness/tool.py retrieve --store graphify"}, "session_id": self.session, "cwd": str(project), })
            self.assertEqual(0, retrieve.returncode, retrieve.stdout + retrieve.stderr)
            self.assertNotIn("product read budget", retrieve.stdout.casefold())
            # Switch back to single mode (default): >50 reads and rg shells succeed without budget block.
            for tool_name, tool_input in (("Read", {"file_path": "README.md"}), ("Shell", {"command": "rg README.md"})):
                blocked = self._run_hook({"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input, "session_id": self.session, "cwd": str(project), })
                self.assertEqual(2, blocked.returncode, blocked.stdout + blocked.stderr)
            (state / "session-mode.json").write_text('{"mode": "single"}\n', encoding="utf-8")
            for tool_name, tool_input in (("Read", {"file_path": "README.md"}), ("Shell", {"command": "rg README.md"})):
                with self.subTest(tool=tool_name):
                    allowed = self._run_hook({"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input, "session_id": self.session, "cwd": str(project), })
                    self.assertEqual(0, allowed.returncode, allowed.stdout + allowed.stderr)
                    self.assertNotIn("product read budget", allowed.stdout.casefold())

    def test_hook_session_start_lists_memory_titles(self) -> None:
        with _TD() as td:
            project = Path(td)
            topics = project / ".memory" / "topics"
            topics.mkdir(parents=True)
            (topics / "01-alpha.md").write_text("# Loaded Alpha\n", encoding="utf-8")
            for index in range(2, 6):
                (topics / f"{index:02d}-topic.md").write_text(f"# Loaded {index}\n", encoding="utf-8")
            (topics / "06-topic.md").write_text("# SECRET-6\n", encoding="utf-8")
            result = self._run_hook({"hook_event_name": "SessionStart", "session_id": self.session, "cwd": str(project), })
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertLessEqual(len(result.stdout.encode("utf-8")), 4096)
        self.assertIn("Memory titles:", result.stdout)
        self.assertIn("Loaded Alpha", result.stdout)
        self.assertIn("06-topic", result.stdout)
        self.assertNotIn("SECRET-6", result.stdout)

    def test_dead_reference_fails_until_the_path_is_removed(self) -> None:
        script = ROOT / "scripts" / "ci" / "dead_reference.py"
        with _TD() as td:
            root = Path(td)
            skill_dir = root / "harness" / "skills" / "demo"
            skill_dir.mkdir(parents=True)
            skill = skill_dir / "SKILL.md"
            skill.write_text("See [missing](references/missing.md).\n", encoding="utf-8")
            (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            failed = subprocess.run([sys.executable, str(script), str(root)], capture_output=True, text=True, check=False)
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("references/missing.md", failed.stderr)
            skill.write_text("See the local [skill](SKILL.md).\n", encoding="utf-8")
            passed = subprocess.run([sys.executable, str(script), str(root)], capture_output=True, text=True, check=False)
            self.assertEqual(0, passed.returncode, passed.stderr)
        live = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False, cwd=str(ROOT))
        self.assertEqual(0, live.returncode, live.stderr)


if __name__ == "__main__":
    unittest.main()
