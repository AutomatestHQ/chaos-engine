"""Consolidated Wave 1A regression suite for #914, #913, #912, #905, #899, #898, #903, #909."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    return subprocess.run(  # nosec B603
        ["git", "-C", str(cwd), *args],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "Wave1A Tester")
    _git(repo, "config", "user.email", "wave1a@example.com")


class Wave1AHooksGuardsPlanTests(unittest.TestCase):
    # ------------------------------------------------------------------ #914
    def test_914_git_hooks_skip_windowsapps_stub_and_verify_python3(self) -> None:
        git_hooks = _load("ce_w1a_git_hooks", HARNESS / "runtime" / "git_hooks.py")
        hosts = _load("ce_w1a_hosts", HARNESS / "runtime" / "hosts.py")
        sh = shutil.which("sh")
        self.assertIsNotNone(sh)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            winapps = base / "LocalAppData" / "Microsoft" / "WindowsApps"
            winapps.mkdir(parents=True)
            realbin = base / "RealPython"
            realbin.mkdir()
            toolsbin = base / "tools"
            toolsbin.mkdir()
            for tool in ("git", "sed", "tr", "dirname", "cat", "rm", "mktemp"):
                found = shutil.which(tool)
                if found:
                    os.symlink(found, toolsbin / tool)

            # Fake WindowsApps stub that exits 0 (Store redirect) without running Python.
            stub_py3 = winapps / "python3"
            stub_py3.write_text("#!/bin/sh\necho 'Python was not found' >&2\nexit 0\n", encoding="utf-8")
            stub_py3.chmod(0o755)
            stub_py = winapps / "python"
            stub_py.write_text("#!/bin/sh\necho 'Python was not found' >&2\nexit 0\n", encoding="utf-8")
            stub_py.chmod(0o755)

            # Real python executable lives later in PATH under RealPython/python.
            real_py = realbin / "python"
            real_py.write_text(f"#!/bin/sh\nexec {json.dumps(sys.executable)} \"$@\"\n", encoding="utf-8")
            real_py.chmod(0o755)

            repo = base / "repo"
            _init_git_repo(repo)
            guard = repo / "secret_guard.py"
            guard.write_text("import sys\nprint('OK:' + ' '.join(sys.argv[1:]))\n", encoding="utf-8")
            hook = repo / "pre-commit"
            hook.write_text(git_hooks.hook_text("pre-commit"), encoding="utf-8", newline="\n")
            hook.chmod(0o755)

            env = {
                "PATH": f"{winapps}:{realbin}:{toolsbin}:/usr/bin:/bin",
                "HOME": str(repo),
            }
            res = subprocess.run(  # nosec B603
                [sh, str(hook)],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, res.returncode, res.stdout + res.stderr)
            self.assertIn("OK:--staged", res.stdout)
            self.assertNotIn("Python was not found", res.stderr)

            # Also check py -3 fallback when python3/python are only WindowsApps stubs.
            real_py.unlink()
            py_launcher = realbin / "py"
            py_launcher.write_text(
                f"#!/bin/sh\n[ \"$1\" = \"-3\" ] && shift && exec {json.dumps(sys.executable)} \"$@\"\nexit 1\n",
                encoding="utf-8",
            )
            py_launcher.chmod(0o755)
            res_py = subprocess.run(  # nosec B603
                [sh, str(hook)],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, res_py.returncode, res_py.stdout + res_py.stderr)
            self.assertIn("OK:--staged", res_py.stdout)

        agy_cmd = hosts.chaos_guard_locator_command(windows=False, host="antigravity", event="PreToolUse")
        self.assertIn("WindowsApps", agy_cmd)

    # ------------------------------------------------------------------ #909
    def test_909_gitattributes_and_gitignore_rules(self) -> None:
        hosts = _load("ce_w1a_hosts_909", HARNESS / "runtime" / "hosts.py")
        attrs = hosts.gitattributes_content(None).decode("utf-8")
        self.assertIn("/.chaos-engine/** text eol=lf", attrs)
        self.assertIn("/.chaos-engine/evals/live-tasks/002-stray-cr/environment/script.sh -text", attrs)
        self.assertLess(
            attrs.index("/.chaos-engine/** text eol=lf"),
            attrs.index("/.chaos-engine/evals/live-tasks/002-stray-cr/environment/script.sh -text"),
        )
        ignore = hosts.gitignore_content(None).decode("utf-8")
        self.assertIn(".chaos-engine/runtime/entry-stamp", ignore)

    # ------------------------------------------------------------------ #913
    def test_913_delete_guard_hook_and_cli_parity_for_repo_scripts(self) -> None:
        guard = _load("ce_w1a_guard_913", HARNESS / "hooks" / "guard.py")
        dg = _load("ce_w1a_dg_913", HARNESS / "runtime" / "delete_guard.py")

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_git_repo(repo)
            (repo / ".gitignore").write_text("target/\n", encoding="utf-8")
            tools_dir = repo / "tools"
            tools_dir.mkdir()
            build_sh = tools_dir / "build.sh"
            build_sh.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'OUT_DIR="$PWD/target/out"\n'
                'rm -rf "$OUT_DIR"\n'
                'TMP=$(mktemp -d)\n'
                "trap 'rm -rf \"$TMP\"' EXIT\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".gitignore", "tools/build.sh")
            _git(repo, "commit", "-q", "-m", "add build script")

            # Clean tracked script: both CLI and PreToolUse allow.
            cli_reason, _ = dg.check("bash tools/build.sh", cwd=repo, project=repo)
            self.assertEqual("", cli_reason)
            cmds = guard._inspected_commands(("bash tools/build.sh",), repo)
            hook_reason = guard.delete_guard_reason(cmds, repo)
            self.assertEqual("", hook_reason)

            # Dirty modified script: both CLI and PreToolUse refuse.
            build_sh.write_text(
                build_sh.read_text(encoding="utf-8") + 'rm -rf "$TARGET"\n',
                encoding="utf-8",
            )
            dirty_cli, _ = dg.check("bash tools/build.sh", cwd=repo, project=repo)
            dirty_hook = guard.delete_guard_reason(guard._inspected_commands(("bash tools/build.sh",), repo), repo)
            self.assertTrue(dirty_cli)
            self.assertTrue(dirty_hook)

            # Untracked script: both CLI and PreToolUse refuse.
            bypass = repo / "tmp_bypass.sh"
            bypass.write_text('#!/usr/bin/env bash\nrm -rf "$TARGET"\n', encoding="utf-8")
            untracked_cli, _ = dg.check("bash tmp_bypass.sh", cwd=repo, project=repo)
            untracked_hook = guard.delete_guard_reason(guard._inspected_commands(("bash tmp_bypass.sh",), repo), repo)
            self.assertTrue(untracked_cli)
            self.assertTrue(untracked_hook)

            # Tracked script with rm -rf "$1" or rm -rf /: both refuse.
            bad_tracked = tools_dir / "bad.sh"
            bad_tracked.write_text('#!/usr/bin/env bash\nrm -rf "$1"\n', encoding="utf-8")
            _git(repo, "add", "tools/bad.sh")
            _git(repo, "commit", "-q", "-m", "add bad script")
            bad_cli, _ = dg.check("bash tools/bad.sh", cwd=repo, project=repo)
            bad_hook = guard.delete_guard_reason(guard._inspected_commands(("bash tools/bad.sh",), repo), repo)
            self.assertTrue(bad_cli)
            self.assertTrue(bad_hook)

    # ------------------------------------------------------------------ #912
    def test_912_pretooluse_false_positives_and_scoped_ast(self) -> None:
        guard = _load("ce_w1a_guard_912", HARNESS / "hooks" / "guard.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            allowed = (
                'echo "=== Issues ==="; gh issue list --search guard.py',
                'gh issue list --search "install guard.py" | jq .',
                "git -C . add .chaos-engine/hooks/guard.py && echo ok",
                "python3 tools/git-hooks/secret_guard.py",
                "node src/web/index.js",
                "cat config/settings.json",
            )
            for cmd in allowed:
                self.assertEqual("", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)

            blocked = (
                "echo x > .chaos-engine/hooks/guard.py",
                "echo x > .claude/settings.json",
                "rm -f .chaos-engine/hooks/guard.py",
                "python3 -c \"open('.claude/settings.json','w').write('{}')\"",
            )
            for cmd in blocked:
                self.assertIn("Refusing", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)

        benign_py = (
            "import subprocess, sys\n"
            "subprocess.run(['git', 'rev-parse', 'HEAD'])\n"
            "subprocess.run([sys.executable, '.chaos-engine/install.py', 'upgrade', '--mode', 'merge'])\n"
        )
        cmds_ok, hidden_ok = guard._python_process_commands(benign_py)
        self.assertEqual("", hidden_ok)
        self.assertIn("git rev-parse HEAD", cmds_ok)

        evil_py = (
            "import subprocess\n"
            "branch = 'feature'\n"
            "cmd = ['git', 'merge', branch]\n"
            "subprocess.run(cmd)\n"
        )
        _, hidden_bad = guard._python_process_commands(evil_py)
        self.assertIn("git merge", hidden_bad)

        # Round 1 #2/#3 regressions: Python var reassignment, JS var indirection, awk/find mutators, reflection bypass carve-out
        reassign_py = (
            "import subprocess\n"
            "cmd = 'echo safe'\n"
            "cmd = 'rm -rf /'\n"
            "subprocess.run(cmd, shell=True)\n"
        )
        cmds_r, hidden_r = guard._python_process_commands(reassign_py)
        self.assertIn("rm -rf /", " ".join(cmds_r) + " " + hidden_r)
        js_var = (
            "const { execSync } = require('child_process');\n"
            "const note = 'rm -rf /';\n"
            "execSync(note);\n"
        )
        cmds_j, hidden_j = guard._js_process_commands(js_var)
        self.assertIn("rm -rf /", " ".join(cmds_j) + " " + hidden_j)
        js_spawn_var = (
            "const { spawnSync } = require('child_process');\n"
            "const args = ['reset', '--hard'];\n"
            "spawnSync('git', args);\n"
        )
        cmds_js, hidden_js = guard._js_process_commands(js_spawn_var)
        self.assertIn("git reset", " ".join(cmds_js) + " " + hidden_js)
        with tempfile.TemporaryDirectory() as td_r:
            rt = Path(td_r)
            for mut in (
                "awk '{print > \".chaos-engine/hooks/guard.py\"}' /etc/hosts",
                "find . -fprintf .chaos-engine/hooks/guard.py '%p\\n'",
                "find . -fls .claude/settings.json",
                "sort -o .chaos-engine/hooks/guard.py /etc/hosts",
            ):
                self.assertIn("Refusing", guard._anti_bypass_target_reason("Bash", {"command": mut}, (mut,), rt), mut)
            safe_refl = "python3 harness/tool.py reflection receipt --session-id s1 --assumption a --alternative b --change c --proof p --outcome o"
            self.assertEqual("", guard._anti_bypass_target_reason("Bash", {"command": safe_refl}, (safe_refl,), rt))

    # ------------------------------------------------------------------ #905
    def test_905_cross_repo_retrieve_and_tmpdir_docs(self) -> None:
        ret_mod = _load("ce_w1a_retrieve", HARNESS / "runtime" / "retrieve.py")
        rj = _load("ce_w1a_rj", HARNESS / "hooks" / "retrieve_justification.py")

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ws = base / "workspace"
            sib = base / "sibling"
            _init_git_repo(ws)
            _init_git_repo(sib)
            (sib / "app.py").write_text("print('ok')\n", encoding="utf-8")

            rj.record_cross_repo(ws, sib, session_id="sess-905")
            rj._mark_session(sib, "sess-905", owe=True)
            gap = rj.session_retrieve_gap(ws, "sess-905")
            self.assertIsNotNone(gap)
            self.assertIn(str(sib.resolve()), gap or "")

            old_cwd = os.getcwd()
            os.chdir(ws)
            try:
                buf = io.StringIO()
                with mock.patch("sys.stdout", buf):
                    rc = ret_mod.main(["--repo", str(sib), "--store", "graphify", "--dry-run", "impact of app"])
                self.assertEqual(0, rc)
                out = json.loads(buf.getvalue())
                self.assertEqual(str(sib.resolve()), out.get("repo"))
            finally:
                os.chdir(old_cwd)

        env_doc = (HARNESS / "skills" / "test-engineering" / "references" / "environments.md").read_text(encoding="utf-8")
        self.assertIn("TMPDIR=/tmp", env_doc)
        self.assertIn("<AI_DATA>", env_doc)

    # ------------------------------------------------------------------ #899
    def test_899_password_in_commit_false_positives_and_explain(self) -> None:
        from rules.operation_boundary_pkg import policy
        sg = _load("ce_w1a_sg_899", HARNESS / "runtime" / "secret_guard.py")
        tool_mod = _load("ce_w1a_tool_899", HARNESS / "tool.py")

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_git_repo(repo)
            (repo / "Init.java").write_text("class Init {}\n", encoding="utf-8")
            _git(repo, "add", "Init.java")
            _git(repo, "commit", "-q", "-m", "init")

            # Add clean non-secret Java/JS/digest code.
            (repo / "Clean.java").write_text(
                "class Clean {\n"
                "  private static final Set<String> BLOCKED_SECRET_NAMES = Set.of(\"secrets.properties\", \".env\");\n"
                "  void f(Server s) {\n"
                "    String token = s.getSessionToken();\n"
                "    String trimmed = token == null ? \"\" : token.trim();\n"
                "  }\n"
                "  String summary(int total, int passed, int failures, int skipped) {\n"
                "    return \"total=\" + total + \" passed=\" + passed + \" failed=\" + failures + \" skipped=\" + skipped;\n"
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            (repo / "clean.js").write_text(
                "const token = document.querySelector('meta[name=\"shaft-token\"]')?.getAttribute('content') || '';\n"
                "const headers = { 'X-SHAFT-Token': token };\n",
                encoding="utf-8",
            )
            (repo / "digest.json").write_text(
                '{"token_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"}\n',
                encoding="utf-8",
            )
            _git(repo, "add", "Clean.java", "clean.js", "digest.json")
            _git(repo, "commit", "-q", "-m", "clean code")

            self.assertEqual([], policy.committed_secret_failures(repo))
            self.assertEqual([], sg.findings("digest.json", (repo / "digest.json").read_bytes(), set(), []))

            # Now introduce a real secret in a separate file and verify file:line + redacted hint + --explain.
            secret_val = "MyS3cr3tPassw0rd99"
            (repo / "leak.py").write_text(f'password = "{secret_val}"\n', encoding="utf-8")
            _git(repo, "add", "leak.py")
            _git(repo, "commit", "-q", "-m", "leak")

            blocks = policy.disk_blocks(repo)
            self.assertTrue(blocks)
            joined = "\n".join(blocks)
            self.assertIn("password-in-commit", joined)
            self.assertIn("leak.py:1", joined)
            self.assertNotIn(secret_val, joined)

            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = tool_mod._dispatch_core(HARNESS, "pre-push", ["--explain", "--project", str(repo)])
            self.assertEqual(1, rc)
            self.assertIn("leak.py:1", buf.getvalue())
            self.assertNotIn(secret_val, buf.getvalue())

    # ------------------------------------------------------------------ #898
    def test_898_cwd_fallback_and_polyglot_stderr_clean(self) -> None:
        launch = _load("ce_w1a_launch_898", HARNESS / "hooks" / "launch.py")
        hosts = _load("ce_w1a_hosts_898", HARNESS / "runtime" / "hosts.py")

        claude_cmd = hosts.chaos_guard_locator_command(windows=False, host="claude", event="SessionStart")
        self.assertNotIn("echo `# <#` >&2", claude_cmd)
        self.assertIn("echo `# <#`>/dev/null", claude_cmd)
        self.assertIn("CLAUDE_PROJECT_DIR", claude_cmd)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            valid_proj = base / "UI Automation" / "valid repo"
            valid_proj.mkdir(parents=True)
            stale_file = base / "UI Automation" / "automation pipeline.rtf"
            stale_file.write_text("rtf", encoding="utf-8")

            with mock.patch.object(Path, "cwd", return_value=stale_file), mock.patch.dict(
                os.environ, {"CLAUDE_PROJECT_DIR": str(valid_proj)}
            ):
                resolved = launch.usable_cwd(json.dumps({"hook_event_name": "SessionStart"}))
                self.assertEqual(valid_proj, resolved)

            # When all CWD candidates fail: SessionStart exits 0 with warning, PreToolUse exits 2 with context.
            env_ss = {**os.environ, "CHAOS_ENGINE_HOST": "claude", "CHAOS_ENGINE_HOOK_EVENT": "SessionStart"}
            env_pre = {**os.environ, "CHAOS_ENGINE_HOST": "claude", "CHAOS_ENGINE_HOOK_EVENT": "PreToolUse"}
            script = (
                f"import importlib.util, os, pathlib\n"
                f"s = importlib.util.spec_from_file_location('l', {str(HARNESS / 'hooks' / 'launch.py')!r})\n"
                f"m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                f"pathlib.Path.cwd = classmethod(lambda cls: pathlib.Path({str(stale_file)!r}))\n"
                f"m.usable_cwd(None)\n"
            )
            env_ss.pop("CLAUDE_PROJECT_DIR", None)
            env_pre.pop("CLAUDE_PROJECT_DIR", None)
            res_ss = subprocess.run([sys.executable, "-c", script], env=env_ss, capture_output=True, text=True, check=False)
            self.assertEqual(0, res_ss.returncode, res_ss.stderr)
            self.assertIn("repository working directory unavailable", res_ss.stderr)
            self.assertIn("ENOTDIR", res_ss.stderr)

            res_pre = subprocess.run([sys.executable, "-c", script], env=env_pre, capture_output=True, text=True, check=False)
            self.assertEqual(2, res_pre.returncode, res_pre.stderr)
            self.assertIn("repository working directory unavailable", res_pre.stderr)
            self.assertIn("ENOTDIR", res_pre.stderr)

    # ------------------------------------------------------------------ #903
    def test_903_plan_pane_first_turn_daemon_env_and_levels(self) -> None:
        opts = _load("ce_w1a_opts_903", HARNESS / "runtime" / "install_options.py")
        self.assertEqual("UPL", opts.BY_KEY["plan.sticky_checklist"].levels)
        self.assertEqual("UPL", opts.BY_KEY["plan.auto_pane"].levels)

        lifecycle = _load("ce_w1a_lifecycle_903", HARNESS / "hooks" / "lifecycle.py")
        guard = _load("ce_w1a_guard_903", HARNESS / "hooks" / "guard.py")
        plan_pane = _load("ce_w1a_pane_903", HARNESS / "runtime" / "plan_pane.py")
        plan_model = _load("ce_w1a_model_903", HARNESS / "runtime" / "plan_model.py")
        daemon_mod = _load("ce_w1a_daemon_903", HARNESS / "hooks" / "hook_daemon.py")

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / ".chaos-engine").mkdir()
            with mock.patch.dict(
                os.environ,
                {
                    "CHAOS_ENGINE_HOST": "antigravity",
                    "CHAOS_ENGINE_HOOK_EVENT": "PreInvocation",
                    "CHAOS_ENGINE_TASKS_DIR": str(proj / ".chaos-engine-state" / "tasks"),
                    "TMUX": "/tmp/tmux-1000/default,123,0",
                    "TMUX_PANE": "%77",
                },
            ), mock.patch.object(guard._lifecycle, "_launch_plan_pane") as mock_launch:
                guard._prompt_entry(
                    {
                        "hook_event_name": "UserPromptSubmit",
                        "native_hook_event_name": "PreInvocation",
                        "cwd": str(proj),
                        "session_id": "agy-first-turn-903",
                        "prompt": "Fix plan pane cold start",
                    },
                    "UserPromptSubmit",
                    "agy-first-turn-903",
                    "antigravity",
                )
                self.assertGreaterEqual(mock_launch.call_count, 1)
                loaded = plan_model.load("session-agy-first-tu")
                self.assertIsNotNone(loaded)

            # plan-pane-last.json diagnostic recorded
            res = plan_pane.maybe_launch_watch_pane(proj, env={"TERM": "xterm-256color", "PATH": ""})
            self.assertEqual("no-multiplexer", res)
            diag = plan_pane.last_launch_diagnostic(proj)
            self.assertIsNotNone(diag)
            self.assertEqual("no-multiplexer", diag["status"])
            self.assertIn("no-multiplexer", plan_pane.doctor_line(proj))

            # hook_daemon forwards caller TMUX/TMUX_PANE and restores daemon env
            dispatcher = daemon_mod._GuardDispatcher(HARNESS / "hooks")
            observed: dict[str, str] = {}

            def fake_main():
                observed["TMUX"] = os.environ.get("TMUX", "")
                observed["TMUX_PANE"] = os.environ.get("TMUX_PANE", "")
                return 0

            dispatcher._mtimes = daemon_mod._tracked_mtimes(HARNESS / "hooks", proj)
            dispatcher._guard_mod = type("_FakeGuard", (), {"main": staticmethod(fake_main)})()
            with mock.patch.dict(os.environ, {"TMUX": "daemon-tmux", "TMUX_PANE": "%0"}):
                code, _, _ = dispatcher.run(
                    json.dumps({"hook_event_name": "SessionStart"}),
                    cwd=str(proj),
                    env_overrides={"TMUX": "caller-tmux", "TMUX_PANE": "%99"},
                )
                self.assertEqual(0, code)
                self.assertEqual({"TMUX": "caller-tmux", "TMUX_PANE": "%99"}, observed)
                self.assertEqual("%0", os.environ.get("TMUX_PANE"))


if __name__ == "__main__":
    unittest.main()
