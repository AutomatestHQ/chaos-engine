"""Installer immediate UX, scope display, user-scope self-heal parity, and once-per-session updates (#858)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import pty
import select
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class InstallerUxAndUserParityTests(unittest.TestCase):
    def _clean_repo(self, td: str) -> Path:
        repo = Path(td) / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test User"], check=True)
        (repo / "README.md").write_text("# demo\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)
        return repo

    def _run_pty_stderr(self, args: list[str], cwd: Path, env: dict[str, str]) -> tuple[int, str]:
        master, slave = pty.openpty()
        try:
            proc = subprocess.Popen(
                args,
                cwd=str(cwd),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=slave,
                close_fds=True,
            )
            os.close(slave)
            chunks: list[bytes] = []
            while True:
                ready, _, _ = select.select([master], [], [], 0.2)
                if ready:
                    try:
                        data = os.read(master, 65536)
                    except OSError:
                        break
                    if not data:
                        break
                    chunks.append(data)
                elif proc.poll() is not None:
                    break
            rc = proc.wait(timeout=30)
            if proc.stdout is not None:
                proc.stdout.close()
            return rc, b"".join(chunks).decode("utf-8", errors="replace")
        finally:
            with contextlib.suppress(OSError):
                os.close(master)

    @unittest.skipIf(os.name == "nt", "POSIX shell & PTY test")
    def test_install_sh_emits_scope_and_download_status_before_fetch(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = root / "empty-proj"
            proj.mkdir()
            (proj / "big.txt").write_text("x", encoding="utf-8")
            script = root / "install.sh"
            script.write_text((ROOT / "install.sh").read_text(encoding="utf-8"), encoding="utf-8")
            script.chmod(0o755)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            snap_log = root / "snap.log"
            py_spy = bin_dir / "python3"
            py_spy.write_text(
                f"#!/bin/sh\nif [ \"${{1:-}}\" = \"-c\" ] && printf '%s' \"${{2:-}}\" | grep -q 'chaos-engine-snapshot'; then echo SNAP >> {snap_log}; fi\nexec {sys.executable} \"$@\"\n",
                encoding="utf-8",
            )
            py_spy.chmod(0o755)
            curl = bin_dir / "curl"
            curl.write_text(
                "#!/bin/sh\nout=\nwhile [ $# -gt 0 ]; do\n"
                "  if [ \"$1\" = \"-o\" ]; then out=$2; shift 2; continue; fi\n"
                "  shift\ndone\n"
                "echo CURL_DOWNLOAD_CALLED >&2\n"
                "printf '%s\\n' 'raise SystemExit(0)' > \"$out\"\n",
                encoding="utf-8",
            )
            curl.chmod(0o755)
            env = {k: v for k, v in os.environ.items() if k not in {"CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_SCOPE", "JAVA_HOME"}}
            env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
            rc, err = self._run_pty_stderr(["sh", str(script)], proj, env)
            self.assertEqual(0, rc, err)
            self.assertIn("ChaosEngine: starting user-scoped installation", err)
            self.assertIn("ChaosEngine: downloading installer bootstrap...", err)
            self.assertLess(err.index("ChaosEngine: starting user-scoped installation"), err.index("CURL_DOWNLOAD_CALLED"))
            self.assertLess(err.index("ChaosEngine: downloading installer bootstrap..."), err.index("CURL_DOWNLOAD_CALLED"))
            self.assertFalse(snap_log.exists(), "user-scope must skip project snapshot")

            rc_q, err_q = self._run_pty_stderr(["sh", str(script), "--quiet"], proj, env)
            self.assertEqual(0, rc_q, err_q)
            self.assertNotIn("ChaosEngine: starting", err_q)

    def test_install_ps1_has_utf8_no_bom_and_scope_immediate_status(self):
        raw = (ROOT / "install.ps1").read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8")
        self.assertIn("Write-ChaosEngineImmediateStatus", text)
        self.assertIn("$effectiveScope", text)
        self.assertIn('if ($effectiveScope -ne "user")', text)
        self.assertNotIn("$skipProjectSnapshot", text)

    def test_bootstrap_announces_logo_and_scope_before_version_resolution(self):
        boot = _load("ce_boot_ux_858", ROOT / "installer" / "bootstrap.py")
        events: list[str] = []
        stream = io.StringIO()
        reporter = boot.InstallReporter(stream=stream, clock=lambda: 1.0, environ={"TERM": "xterm-256color"})
        orig_announce = reporter.announce

        def spy_announce(*args, **kwargs):
            events.append(f"announce:{reporter.scope}:{reporter.user_scope}")
            return orig_announce(*args, **kwargs)

        def spy_resolve(*_args, **_kwargs):
            events.append("resolve_announced_version")

        reporter.announce = spy_announce  # type: ignore[method-assign]
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            install_args = type("Args", (), {"_resolved_scope": "user", "_user_scope": True})()
            with (
                mock.patch.object(boot, "_resolve_announced_version", side_effect=spy_resolve),
                mock.patch.object(boot, "_run_core_install", side_effect=boot.DryRunDone([], "a" * 40)),
                mock.patch.dict(os.environ, {"CHAOS_ENGINE_SKIP_TOOLS": "1"}, clear=False),
            ):
                res = boot.install_latest(
                    proj,
                    repository="ShaftHQ/chaos-engine",
                    branch="main",
                    skip_tools=True,
                    reporter=reporter,
                    install_args=install_args,
                )
        self.assertEqual("dry-run", res["status"])
        self.assertEqual(["announce:user:True", "resolve_announced_version"], events)
        header = "\n".join(reporter._header_lines())
        self.assertIn("Scope", header)
        self.assertIn("user-scoped (global)", header)
        self.assertIn("ChaosEngine", stream.getvalue())

        proj_report = boot.format_install_report(
            project=Path("/tmp/p"),
            doctor_status="healthy",
            healthy=1,
            total=1,
            commit="a" * 40,
            clients={},
            repository="ShaftHQ/chaos-engine",
            source_label="ShaftHQ/chaos-engine@main",
            elapsed="00:01",
            scope="project",
        )
        both_report = boot.format_install_report(
            project=Path("/tmp/p"),
            doctor_status="healthy",
            healthy=1,
            total=1,
            commit="a" * 40,
            clients={},
            repository="ShaftHQ/chaos-engine",
            source_label="ShaftHQ/chaos-engine@main",
            elapsed="00:01",
            scope="both",
        )
        self.assertIn("Project-scoped (.chaos-engine in this workspace)", proj_report)
        self.assertIn("Project + user-scoped (overlay + global)", both_report)

    def test_tool_self_heal_wires_git_hooks_cleanly_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._clean_repo(td)
            pre = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "self-heal", "--check", "--project", str(repo), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(1, pre.returncode, pre.stderr)
            self.assertEqual("needs-heal", json.loads(pre.stdout)["status"])
            proc = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "self-heal", "--project", str(repo), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, proc.returncode, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual("installed", payload["status"])
            self.assertEqual("user", payload["scope"])
            hooks_dir = repo / ".git" / "chaos-engine-hooks"
            for name in ("secret_guard.py", "commit_identity.py", "git_hooks.py", "pre-commit", "pre-push", "pre-rebase"):
                self.assertTrue((hooks_dir / name).is_file(), name)
            self.assertIn('$(dirname "$0")/commit_identity.py', (hooks_dir / "pre-commit").read_text(encoding="utf-8"))
            self.assertEqual("", subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"], text=True).strip())

            check = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "self-heal", "--check", "--project", str(repo), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, check.returncode, check.stderr)
            self.assertEqual("pass", json.loads(check.stdout)["status"])

            nongit = Path(td) / "plain"
            nongit.mkdir()
            sk = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "self-heal", "--project", str(nongit), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, sk.returncode, sk.stderr)
            self.assertEqual("skipped", json.loads(sk.stdout)["status"])

    def test_skills_and_user_layer_reference_self_heal_and_update_check(self):
        user_layer = _load("ce_user_layer_858", HARNESS / "runtime" / "user_layer.py")
        data = Path("/tmp/ce-ul-data")
        tool = data / "current" / "tool.py"
        for text in (
            user_layer.unified_user_skill_markdown(tool, data),
            user_layer._command_markdown(tool, data),
            user_layer.gemini_command_toml(tool, data),
            (HARNESS / "skills" / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8"),
        ):
            self.assertIn("self-heal", text)
            self.assertIn("update-check --once", text)

    def test_update_check_once_per_session_and_user_parity_session_start(self):
        uc = _load("ce_uc_858", HARNESS / "runtime" / "update_check.py")
        lc = _load("ce_lc_858", HARNESS / "hooks" / "lifecycle.py")
        calls = 0

        def fake_fetch():
            nonlocal calls
            calls += 1
            return "9.9.9"

        with tempfile.TemporaryDirectory() as td:
            repo = self._clean_repo(td)
            state_dir = repo / ".chaos-engine-state"
            first = uc.session_update_check_once("sess-a", state_dir, fetcher=fake_fetch, installed="1.0.0")
            second = uc.session_update_check_once("sess-a", state_dir, fetcher=fake_fetch, installed="1.0.0")
            third = uc.session_update_check_once("sess-b", state_dir, fetcher=fake_fetch, installed="1.0.0")
            self.assertEqual("update available: 9.9.9", first)
            self.assertEqual("skipped", second)
            self.assertEqual("update available: 9.9.9", third)
            self.assertEqual(2, calls)
            self.assertIn("tool.py upgrade", uc.format_update_offer(first))

            env = {
                **os.environ,
                "CHAOS_ENGINE_STATE_DIR": str(state_dir),
                "CHAOS_ENGINE_RELEASE_VERSION": "9.9.9",
                "CHAOS_ENGINE_HOOK_LAYER": "user",
                "CHAOS_ENGINE_HOOK_EVENT": "SessionStart",
                "CHAOS_ENGINE_STORE_REFRESH": "0",
            }
            with mock.patch.dict(os.environ, env, clear=True):
                ctx1 = lc.session_start_context("tok", "Follow SKILL", session_id="sess-hook-1", project=repo, hook_event="SessionStart")
                ctx2 = lc.session_start_context("tok", "Follow SKILL", session_id="sess-hook-1", project=repo, hook_event="SessionStart")
                ctx_sub = lc.session_start_context("tok", "Follow SKILL", session_id="sess-hook-2", project=repo, hook_event="SubagentStart")
            env_no_event = {k: v for k, v in env.items() if k != "CHAOS_ENGINE_HOOK_EVENT"}
            with mock.patch.dict(os.environ, env_no_event, clear=True):
                ctx_empty = lc.session_start_context("tok", "Follow SKILL", session_id="sess-hook-3", project=repo, hook_event="")
                ctx_compact = lc.session_start_context("tok", "Follow SKILL", session_id="sess-hook-4", project=repo, hook_event="PreCompact")
            self.assertIn("9.9.9", ctx1)
            self.assertIn("upgrade", ctx1)
            self.assertIn("User-scope parity:", ctx1)
            self.assertIn("self-heal", ctx1)
            for muted in (ctx2, ctx_sub, ctx_empty, ctx_compact):
                self.assertNotIn("9.9.9", muted)
            for non_session_start in (ctx_sub, ctx_empty, ctx_compact):
                self.assertNotIn("User-scope parity:", non_session_start)

            upaths = _load("ce_up_858", HARNESS / "runtime" / "user_paths.py")
            base_cli_env = {k: v for k, v in os.environ.items() if k not in (*upaths.SESSION_ID_ENV_KEYS, "CHAOS_ENGINE_RESOLVED_IDENTITY")}
            base_cli_env["CHAOS_ENGINE_RELEASE_VERSION"] = "9.9.9"

            cli1 = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "update-check", "--once", "--session", "cli-1", "--project", str(repo), "--json"],
                env=base_cli_env,
                capture_output=True,
                text=True,
                check=False,
            )
            cli2 = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "update-check", "--once", "--session", "cli-1", "--project", str(repo), "--json"],
                env=base_cli_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, cli1.returncode, cli1.stderr)
            self.assertEqual(0, cli2.returncode, cli2.stderr)
            self.assertEqual("update available: 9.9.9", json.loads(cli1.stdout)["status"])
            self.assertIn("tool.py upgrade", json.loads(cli1.stdout)["offer"])
            self.assertEqual("skipped", json.loads(cli2.stdout)["status"])

            codex_env = {**base_cli_env, "CODEX_THREAD_ID": "thread-858"}
            codex1 = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "update-check", "--once", "--project", str(repo), "--json"],
                env=codex_env,
                capture_output=True,
                text=True,
                check=False,
            )
            codex2 = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "update-check", "--once", "--project", str(repo), "--json"],
                env=codex_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, codex1.returncode, codex1.stderr)
            self.assertEqual(0, codex2.returncode, codex2.stderr)
            self.assertEqual("update available: 9.9.9", json.loads(codex1.stdout)["status"])
            self.assertEqual("skipped", json.loads(codex2.stdout)["status"])

            with tempfile.TemporaryDirectory() as td2:
                repo2 = self._clean_repo(td2)
                plain1 = subprocess.run(
                    [sys.executable, str(HARNESS / "tool.py"), "update-check", "--once", "--project", str(repo2), "--json"],
                    env=base_cli_env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                plain2 = subprocess.run(
                    [sys.executable, str(HARNESS / "tool.py"), "update-check", "--once", "--project", str(repo2), "--json"],
                    env=base_cli_env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(0, plain1.returncode, plain1.stderr)
                self.assertEqual(0, plain2.returncode, plain2.stderr)
                self.assertEqual("update available: 9.9.9", json.loads(plain1.stdout)["status"])
                self.assertEqual("skipped", json.loads(plain2.stdout)["status"])


if __name__ == "__main__":
    unittest.main()
