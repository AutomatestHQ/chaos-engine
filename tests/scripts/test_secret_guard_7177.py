"""#7177: secret guard hooks block generated reports and secrets before commit and push."""
from __future__ import annotations

import base64
import importlib.util
import os
import shutil
import sys
import subprocess  # nosec B404 - runs git and the guard under test only
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
GUARD = runtime_root(ROOT) / "secret_guard.py"
HOOKS = runtime_root(ROOT) / "git_hooks.py"
TEMPLATE = ROOT / "shaft-engine/src/main/resources/examples/tools/git-hooks"
LEAK_VALUE = "Sup3rSecretAccessKey99"  # nosec B105 - synthetic test value
GIT = shutil.which("git") or "git"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(cwd: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@e", CHAOS_ENGINE_SECRET_GUARD="1")  # nosec B106 - a switch, not a secret
    return subprocess.run(  # nosec B603 - fixed git argv in a temp repo
        [GIT, *args], cwd=cwd, input=stdin, capture_output=True, text=True, env=env)


def report_with(value: str) -> str:
    blob = base64.b64encode(f'{{"accessKey":"{value}"}}'.encode()).decode()
    return f'<html><script>d("data/attachments/a.txt","{blob}")</script></html>'


class SecretGuardTestCase(unittest.TestCase):
    def setUp(self):
        self.guard = load(GUARD, "secret_guard_7177")
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name) / "project"
        self.repo.mkdir()
        run(self.repo, "init", "-q", "-b", "feature")
        secrets = self.repo / "src/main/resources/properties"
        secrets.mkdir(parents=True)
        (secrets / "secrets.properties").write_text(f"browserStack.accessKey={LEAK_VALUE}\n", encoding="utf-8")
        (self.repo / ".gitignore").write_text("secrets.properties\n", encoding="utf-8")
        run(self.repo, "add", ".gitignore")
        run(self.repo, "commit", "-q", "-m", "init")

    def tearDown(self):
        self.temp.cleanup()

    def guard_cli(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(  # nosec B603 B607 - the interpreter running these tests
            [sys.executable, str(GUARD), *args], cwd=self.repo, input=stdin, capture_output=True, text=True)


class FindingsTest(SecretGuardTestCase):
    def test_known_value_inside_a_renamed_report_blob_is_found_without_echo(self):
        values = self.guard.secret_values(self.repo, [self.guard.DEFAULT_GUARDED_FILES.split(",")[0]])
        found = self.guard.findings("docs/evidence.txt", report_with(LEAK_VALUE).encode(), values, [])
        self.assertEqual(["known secret value"], found)
        self.assertNotIn(LEAK_VALUE, " ".join(found))

    def test_report_paths_tokens_and_assignments_are_named(self):
        (self.repo / ".secret-guard-paths").write_text("# reports\nallure[^/]*\\.html$\n(^|/)allure-(results|report)/\n")
        blocked = self.guard.blocked_paths(self.repo)
        self.assertEqual(["generated report or secret file"], self.guard.findings("docs/x/run-allure.html", b"<html/>", set(), [], blocked))
        self.assertEqual(["generated report or secret file"], self.guard.findings("target/allure-results/a-result.json", b"{}", set(), [], blocked))
        self.assertEqual([], self.guard.findings("docs/x/run-allure.html", b"<html/>", set(), []))
        self.assertEqual(["generated report or secret file"], self.guard.findings("config/browserstack.yml", b"", set(), []))
        token = b"eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkw.sig"
        self.assertEqual(["JWT-like token"], self.guard.findings("a.txt", token, set(), []))
        self.assertEqual(["secret assignment"], self.guard.findings("a.yml", b"clientSecret: abcd1234efgh5678ijkl", set(), []))
        self.assertEqual([], self.guard.findings("target/allure-results/1-result.json", b'{"trace": "WebDriverException: sessionId=8c3f9a1b-4d2e-4f8a-9b1c-0d1e2f3a4b5c"}', set(), []))
        self.assertEqual(["secret assignment"], self.guard.findings("prod.env", b"sessionId=8c3f9a1b-4d2e-4f8a-9b1c-0d1e2f3a4b5c", set(), []))
        self.assertEqual(["secret assignment"], self.guard.findings("allure-auth.yml", b"sessionId: LiveJwtOrHmacTokenValue99xyz", set(), []))
        self.assertEqual(["secret assignment"], self.guard.findings("a.json", b'{"browserstack": true, "sessionId": "LiveSecretToken99xyz"}', set(), []))
        self.assertEqual(["secret assignment"], self.guard.findings("a.yml", b"sessionId: LiveJwtOrHmacTokenValue99xyz", set(), []))
        self.assertEqual([], self.guard.findings("a.java", b'password = readPassword("x")', set(), []))
        self.assertEqual([], self.guard.findings("a.txt", b"plain text", set(), []))

    def test_allow_globs_skip_heuristics_but_never_known_values(self):
        (self.repo / ".secret-guard-allow").write_text("# fixtures\nsrc/test/*\n", encoding="utf-8")
        allow = self.guard.allowed_globs(self.repo)
        token = b"eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkw.sig"
        self.assertEqual([], self.guard.findings("src/test/T.java", token, set(), allow))
        self.assertEqual(["known secret value"], self.guard.findings("src/test/T.java", LEAK_VALUE.encode(), {LEAK_VALUE.encode()}, allow))

    def test_secret_values_read_properties_yaml_and_json(self):
        (self.repo / "browserstack.yml").write_text("userName: someone\naccessKey: yamlValue12345\n", encoding="utf-8")
        (self.repo / "keys.json").write_text('{"a": {"b": ["jsonValue12345", "short"]}}', encoding="utf-8")
        values = self.guard.secret_values(self.repo, ["browserstack.yml", "keys.json", "missing.properties", ""])
        self.assertEqual({b"yamlValue12345", b"jsonValue12345"}, values)

    def test_a_broken_report_blob_is_skipped(self):
        self.assertEqual([], self.guard.findings("a.txt", b'd("x","' + b"A" * 17 + b'")', set(), []))


class PushRulesTest(SecretGuardTestCase):
    def test_direct_push_to_main_is_refused_and_deletes_are_skipped(self):
        zero = "0" * 40
        with self.assertRaises(PermissionError):
            self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/main {zero}\n")
        self.assertEqual([], self.guard.pushed_revisions(f"(delete) {zero} refs/heads/x {'b' * 40}\n\n"))
        self.assertEqual(["a" * 40, "--not", "--remotes"], self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/x {zero}\n"))
        self.assertEqual(["a" * 40, "^" + "b" * 40, "--not", "--remotes"], self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/x {'b' * 40}\n"))

    def test_direct_push_to_main_is_allowed_with_env_opt_in(self):
        zero = "0" * 40
        for val in ("1", "true", "yes", "on"):
            os.environ["CHAOS_ALLOW_MAIN_PUSH"] = val
            result = self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/main {zero}\n")
            self.assertEqual(["a" * 40, "--not", "--remotes"], result)
        del os.environ["CHAOS_ALLOW_MAIN_PUSH"]

    def test_direct_push_to_main_still_blocked_with_zero_or_empty_env(self):
        zero = "0" * 40
        for val in ("0", "", "false", "no"):
            os.environ["CHAOS_ALLOW_MAIN_PUSH"] = val
            with self.assertRaises(PermissionError):
                self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/main {zero}\n")
        if "CHAOS_ALLOW_MAIN_PUSH" in os.environ:
            del os.environ["CHAOS_ALLOW_MAIN_PUSH"]

    def test_direct_push_to_master_is_refused_without_opt_in(self):
        zero = "0" * 40
        with self.assertRaises(PermissionError):
            self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/master {zero}\n")

    def test_direct_push_to_main_is_allowed_with_marker_file(self):
        zero = "0" * 40
        marker = self.repo / ".secret-guard-allow-main"
        marker.write_text("", encoding="utf-8")
        orig_cwd = os.getcwd()
        try:
            os.chdir(self.repo)
            result = self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/main {zero}\n")
            self.assertEqual(["a" * 40, "--not", "--remotes"], result)
        finally:
            os.chdir(orig_cwd)
        marker.unlink()
        orig_cwd = os.getcwd()
        try:
            os.chdir(self.repo)
            with self.assertRaises(PermissionError):
                self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/main {zero}\n")
        finally:
            os.chdir(orig_cwd)

    def test_direct_push_message_contains_help_text(self):
        zero = "0" * 40
        try:
            self.guard.pushed_revisions(f"refs/heads/x {'a' * 40} refs/heads/main {zero}\n")
        except PermissionError as exc:
            msg = str(exc)
            self.assertIn("no direct push to refs/heads/main", msg)
            self.assertIn("CHAOS_ALLOW_MAIN_PUSH=1", msg)
            self.assertIn(".secret-guard-allow-main", msg)


class CommandLineTest(SecretGuardTestCase):
    def test_staged_clean_file_passes_and_staged_report_is_blocked(self):
        (self.repo / "Readme.md").write_text("hello\n", encoding="utf-8")
        run(self.repo, "add", "Readme.md")
        self.assertEqual(0, self.guard_cli("--staged").returncode)
        (self.repo / "evidence.txt").write_text(report_with(LEAK_VALUE), encoding="utf-8")
        run(self.repo, "add", "evidence.txt")
        blocked = self.guard_cli("--staged")
        self.assertEqual(1, blocked.returncode)
        self.assertIn("evidence.txt: known secret value", blocked.stderr)
        self.assertNotIn(LEAK_VALUE, blocked.stderr + blocked.stdout)

    def test_rev_audit_and_push_mode_scan_new_blobs_only(self):
        base = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        (self.repo / "evidence.txt").write_text(report_with(LEAK_VALUE), encoding="utf-8")
        run(self.repo, "add", "evidence.txt")
        run(self.repo, "commit", "-q", "-m", "leak")
        head = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        audit = self.guard_cli("--rev", f"{base}..{head}")
        self.assertEqual(1, audit.returncode)
        self.assertIn("evidence.txt", audit.stderr)
        self.assertEqual(0, self.guard_cli("--rev", f"{head}..{head}").returncode)
        pushed = self.guard_cli("--push", stdin=f"refs/heads/feature {head} refs/heads/feature {base}\n")
        self.assertEqual(1, pushed.returncode)
        refused = self.guard_cli("--push", stdin=f"refs/heads/feature {head} refs/heads/main {base}\n")
        self.assertIn("no direct push to refs/heads/main", refused.stderr)
        self.assertNotIn("Traceback", refused.stderr)
        self.assertNotIn("PermissionError", refused.stderr)

    def test_push_to_main_with_opt_in_exits_0_when_clean(self):
        base = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        (self.repo / "Readme.md").write_text("clean\n", encoding="utf-8")
        run(self.repo, "add", "Readme.md")
        run(self.repo, "commit", "-q", "-m", "clean")
        head = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        env = dict(os.environ, CHAOS_ALLOW_MAIN_PUSH="1")
        pushed = subprocess.run([sys.executable, str(GUARD), "--push"], cwd=self.repo, input=f"refs/heads/main {head} refs/heads/main {base}\n", capture_output=True, text=True, env=env)
        self.assertEqual(0, pushed.returncode)

    def test_push_to_main_with_opt_in_still_scans_for_secrets(self):
        base = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        (self.repo / "evidence.txt").write_text(report_with(LEAK_VALUE), encoding="utf-8")
        run(self.repo, "add", "evidence.txt")
        run(self.repo, "commit", "-q", "-m", "leak on main")
        head = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        env = dict(os.environ, CHAOS_ALLOW_MAIN_PUSH="1")
        pushed = subprocess.run([sys.executable, str(GUARD), "--push"], cwd=self.repo, input=f"refs/heads/main {head} refs/heads/main {base}\n", capture_output=True, text=True, env=env)
        self.assertEqual(1, pushed.returncode)
        self.assertIn("BLOCKED", pushed.stderr)

    def test_push_to_main_with_marker_file_exits_0_when_clean(self):
        base = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        (self.repo / "Readme.md").write_text("clean\n", encoding="utf-8")
        run(self.repo, "add", "Readme.md")
        run(self.repo, "commit", "-q", "-m", "clean")
        head = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        marker = self.repo / ".secret-guard-allow-main"
        marker.write_text("", encoding="utf-8")
        pushed = self.guard_cli("--push", stdin=f"refs/heads/main {head} refs/heads/main {base}\n")
        self.assertEqual(0, pushed.returncode)
        marker.unlink()

    def test_push_skips_blobs_already_on_a_remote_but_scans_new_ones(self):
        base = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        (self.repo / "fixture.txt").write_text(report_with(LEAK_VALUE), encoding="utf-8")
        run(self.repo, "add", "fixture.txt")
        run(self.repo, "commit", "-q", "-m", "fixture already on main")
        on_main = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        run(self.repo, "update-ref", "refs/remotes/origin/main", on_main)
        run(self.repo, "checkout", "-q", "-b", "feature", base)
        (self.repo / "Readme.md").write_text("clean\n", encoding="utf-8")
        run(self.repo, "add", "Readme.md")
        run(self.repo, "commit", "-q", "-m", "clean work")
        run(self.repo, "update-ref", "refs/remotes/origin/feature", "HEAD")
        run(self.repo, "merge", "-q", "--no-edit", "origin/main")
        merged = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        remote = run(self.repo, "rev-parse", "origin/feature").stdout.strip()
        stdin = f"refs/heads/feature {merged} refs/heads/feature {remote}\n"
        self.assertEqual(0, self.guard_cli("--push", stdin=stdin).returncode)
        (self.repo / "evidence.txt").write_text(report_with(LEAK_VALUE) + "new run\n", encoding="utf-8")
        run(self.repo, "add", "evidence.txt")
        run(self.repo, "commit", "-q", "-m", "new leak")
        head = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        blocked = self.guard_cli("--push", stdin=f"refs/heads/feature {head} refs/heads/feature {remote}\n")
        self.assertEqual(1, blocked.returncode)
        self.assertIn("evidence.txt", blocked.stderr)


    def test_push_blocks_an_unpublished_secret_the_tip_removed(self):
        base = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        (self.repo / "notes.txt").write_text(f"accessKey = {LEAK_VALUE}\n", encoding="utf-8")
        run(self.repo, "add", "notes.txt")
        run(self.repo, "commit", "-q", "-m", "name a secret")
        (self.repo / "notes.txt").write_text("clean notes\n", encoding="utf-8")
        run(self.repo, "add", "notes.txt")
        run(self.repo, "commit", "-q", "-m", "remove the name")
        head = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        pushed = self.guard_cli("--push", stdin=f"refs/heads/feature {head} refs/heads/feature {base}\n")
        self.assertEqual(1, pushed.returncode, pushed.stderr)
        self.assertIn("notes.txt", pushed.stderr)
        self.assertNotIn(LEAK_VALUE, pushed.stderr)

    def test_push_allows_a_secret_already_on_a_remote_when_the_tip_removes_it(self):
        (self.repo / "notes.txt").write_text(f"accessKey = {LEAK_VALUE}\n", encoding="utf-8")
        run(self.repo, "add", "notes.txt")
        run(self.repo, "commit", "-q", "-m", "name a secret")
        run(self.repo, "update-ref", "refs/remotes/origin/feature", "HEAD")
        remote = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        (self.repo / "notes.txt").write_text("clean notes\n", encoding="utf-8")
        run(self.repo, "add", "notes.txt")
        run(self.repo, "commit", "-q", "-m", "remove the name")
        head = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        pushed = self.guard_cli("--push", stdin=f"refs/heads/feature {head} refs/heads/feature {remote}\n")
        self.assertEqual(0, pushed.returncode, pushed.stderr)
        self.assertNotIn("notes.txt", pushed.stderr)

    def test_force_push_over_an_unfetched_remote_tip_scans_instead_of_crashing_7298(self):
        (self.repo / "evidence.txt").write_text(report_with(LEAK_VALUE), encoding="utf-8")
        run(self.repo, "add", "evidence.txt")
        run(self.repo, "commit", "-q", "-m", "leak")
        head = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        unfetched = "9b61a0e77bb666f52c486dfb6b0f9c89254167d2"
        blocked = self.guard_cli("--push", stdin=f"refs/heads/dep {head} refs/heads/dep {unfetched}\n")
        self.assertEqual(1, blocked.returncode)
        self.assertIn("evidence.txt", blocked.stderr)
        self.assertNotIn("Traceback", blocked.stderr)

    def test_staged_merge_skips_blobs_already_on_remote_and_catches_new_502(self):
        remote = self.repo.parent / "remote.git"
        self.assertEqual(0, run(self.repo.parent, "init", "-q", "--bare", str(remote)).returncode)
        run(self.repo, "remote", "add", "origin", str(remote))
        run(self.repo, "push", "-u", "origin", "feature")
        run(self.repo, "checkout", "-q", "-b", "topic")
        (self.repo / "feat.txt").write_text("feat\n", encoding="utf-8")
        run(self.repo, "add", "feat.txt")
        run(self.repo, "commit", "-q", "-m", "topic commit")
        run(self.repo, "checkout", "-q", "feature")
        (self.repo / "src").mkdir(parents=True, exist_ok=True)
        (self.repo / "src" / "test.txt").write_text("token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkw.sig\n", encoding="utf-8")
        run(self.repo, "add", "src/test.txt")
        run(self.repo, "commit", "-q", "-m", "add token file")
        run(self.repo, "push", "-u", "origin", "feature")
        run(self.repo, "checkout", "-q", "topic")
        self.assertEqual(0, run(self.repo, "merge", "--no-commit", "--no-ff", "origin/feature").returncode)
        self.assertEqual(0, self.guard_cli("--staged").returncode)
        (self.repo / "src" / "new_secret.txt").write_text("token=eyJhbGciOiJSUzI1NiJ9.eyJpc3MiOiJ0ZXN0In0.sig\n", encoding="utf-8")
        run(self.repo, "add", "src/new_secret.txt")
        self.assertEqual(1, self.guard_cli("--staged").returncode)

    def test_bare_and_nonbare_repo_scans_never_crash_or_leak_558(self):
        zero = "0" * 40
        for kind, letter in (("bare_push", "a"), ("bare_rev_staged", "b"), ("nonbare_push", "c")):
            marker = "eyJ" + (letter * 12) + ".eyJ" + (letter * 12)
            with self.subTest(kind=kind):
                if kind.startswith("bare"):
                    target = self.repo.parent / f"{kind}.git"
                    self.assertEqual(0, run(self.repo.parent, "init", "--bare", "-q", str(target)).returncode)
                    blob = run(target, "hash-object", "-w", "--stdin", stdin=marker + "\n")
                    tree = run(target, "mktree", stdin=f"100644 blob {blob.stdout.strip()}\tnote.txt\n")
                    commit = run(target, "commit-tree", tree.stdout.strip(), "-m", "seed")
                    sha = commit.stdout.strip()
                    run(target, "update-ref", "refs/heads/topic", sha)
                else:
                    target = self.repo.parent / kind
                    target.mkdir()
                    run(target, "init", "-q", "-b", "main")
                    (target / "note.txt").write_text(marker + "\n", encoding="utf-8")
                    run(target, "add", "note.txt")
                    run(target, "commit", "-q", "-m", "seed")
                    sha = run(target, "rev-parse", "HEAD").stdout.strip()
                if kind == "bare_rev_staged":
                    res = subprocess.run([sys.executable, str(GUARD), "--rev", sha], cwd=target, capture_output=True, text=True)
                    staged = subprocess.run([sys.executable, str(GUARD), "--staged"], cwd=target, capture_output=True, text=True)
                    for r in (res, staged):
                        text = r.stdout + r.stderr
                        self.assertNotIn("Traceback", text)
                        self.assertNotIn(marker, text)
                        self.assertNotIn(str(target), text)
                    self.assertEqual(1, res.returncode)
                    self.assertIn("secret_guard BLOCKED", res.stderr)
                    self.assertEqual(0, staged.returncode)
                else:
                    res = subprocess.run([sys.executable, str(GUARD), "--push"], cwd=target, input=f"refs/heads/topic {sha} refs/heads/topic {zero}\n", capture_output=True, text=True, )
                    text = res.stdout + res.stderr
                    self.assertNotIn("Traceback", text)
                    self.assertNotIn(marker, text)
                    self.assertNotIn(str(target), text)
                    self.assertEqual(1, res.returncode)
                    self.assertIn("secret_guard BLOCKED", res.stderr)
                    self.assertIn("values not shown", res.stderr)


class HookInstallTest(SecretGuardTestCase):
    def setUp(self):
        super().setUp()
        self.hooks = load(HOOKS, "git_hooks_7177")
        self._guard_env = os.environ.get("CHAOS_ENGINE_SECRET_GUARD")

    def tearDown(self):
        if self._guard_env is None:
            os.environ.pop("CHAOS_ENGINE_SECRET_GUARD", None)
        else:
            os.environ["CHAOS_ENGINE_SECRET_GUARD"] = self._guard_env
        super().tearDown()

    def commit_leak(self) -> subprocess.CompletedProcess:
        (self.repo / "evidence.txt").write_text(report_with(LEAK_VALUE), encoding="utf-8")
        run(self.repo, "add", "evidence.txt")
        return run(self.repo, "commit", "-q", "-m", "leak")

    def test_install_sets_hooks_path_and_blocks_a_leaking_commit(self):
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "1"  # nosec B105 - a switch, not a secret
        result = self.hooks.install_secret_guard(self.repo, GUARD)
        target = (self.repo / ".git" / "chaos-engine-hooks").resolve()
        self.assertEqual("installed", result["status"])
        self.assertEqual(str(target), run(self.repo, "config", "core.hooksPath").stdout.strip())
        self.assertIsNone(result["chained"])
        for name in ("pre-commit", "pre-push"):
            self.assertTrue(os.access(target / name, os.X_OK))
        leak = self.commit_leak()
        self.assertNotEqual(0, leak.returncode)
        self.assertIn("secret_guard BLOCKED", leak.stderr)
        self.assertNotIn(LEAK_VALUE, leak.stderr)
        (self.repo / "evidence.txt").write_text("clean\n", encoding="utf-8")
        run(self.repo, "add", "evidence.txt")
        self.assertEqual(0, run(self.repo, "commit", "-q", "-m", "clean").returncode)

    def test_existing_hooks_path_is_chained_with_shims_and_push_stdin_is_replayed(self):
        own = self.repo / "own-hooks"
        own.mkdir()
        marker = self.repo.parent / "marker.txt"
        for name, body in (("pre-commit", "echo commit >> {m}"), ("pre-push", "cat >> {m}"), ("commit-msg", "echo msg >> {m}")):
            path = own / name
            path.write_text("#!/bin/sh\n" + body.format(m=marker) + "\n", encoding="utf-8")
            path.chmod(0o755)
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "1"  # nosec B105 - a switch, not a secret
        run(self.repo, "config", "core.hooksPath", "own-hooks")
        result = self.hooks.install_secret_guard(self.repo, GUARD)
        self.assertEqual("own-hooks", result["chained"])
        self.assertEqual(["commit-msg"], result["shims"])
        again = self.hooks.install_secret_guard(self.repo, GUARD)
        self.assertEqual("own-hooks", again["chained"])
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        run(self.repo, "add", "a.txt")
        self.assertEqual(0, run(self.repo, "commit", "-q", "-m", "a").returncode)
        remote = self.repo.parent / "remote.git"
        run(self.repo.parent, "init", "-q", "--bare", str(remote))
        run(self.repo, "remote", "add", "origin", str(remote))
        self.assertEqual(0, run(self.repo, "push", "-q", "origin", "feature").returncode)
        log = marker.read_text(encoding="utf-8")
        self.assertIn("commit", log)
        self.assertIn("msg", log)
        self.assertIn("refs/heads/feature", log)
        refused = run(self.repo, "push", "-q", "origin", "feature:main")
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("no direct push to refs/heads/main", refused.stderr)

    def test_real_default_hooks_are_chained_and_opt_out_or_no_repo_skips(self):
        default = self.repo / ".git" / "hooks" / "pre-commit"
        default.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        default.chmod(0o755)
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "1"  # nosec B105 - a switch, not a secret
        result = self.hooks.install_secret_guard(self.repo, GUARD)
        self.assertEqual(str(default.parent.resolve()), result["chained"])
        default.unlink()
        run(self.repo, "config", "--unset", "core.hooksPath")
        self.assertIsNone(self.hooks.install_secret_guard(self.repo, GUARD)["chained"])
        self.assertEqual("", run(self.repo, "config", "--get", self.hooks.CHAIN_KEY).stdout)
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "0"  # nosec B105 - a switch, not a secret
        try:
            skipped = self.hooks.install_secret_guard(self.repo, GUARD)
            self.assertEqual("skipped", skipped["status"])
            self.assertNotIn("hooksPath", skipped)
            self.assertEqual("CHAOS_ENGINE_SECRET_GUARD=0", skipped["reason"])
        finally:
            del os.environ["CHAOS_ENGINE_SECRET_GUARD"]
        plain = Path(self.temp.name) / "plain"
        plain.mkdir()
        self.assertEqual("skipped", self.hooks.install_secret_guard(plain, GUARD)["status"])
        nested = self.repo / "nested"
        nested.mkdir()
        self.assertEqual("not the root of its git repository", self.hooks.install_secret_guard(nested, GUARD)["reason"])

    def test_app_key_values_stay_secrets_and_installed_guard_must_match_canonical(self):
        app_value = "appvalue123456"  # nosec B105 - synthetic, not a credential
        properties = self.repo / "src/main/resources/properties/secrets.properties"
        properties.write_text(properties.read_text(encoding="utf-8") + f"browserstack.app={app_value}\n", encoding="utf-8", )
        names = [self.guard.DEFAULT_GUARDED_FILES.split(",")[0]]
        values = self.guard.secret_values(self.repo, names)
        self.assertIn(app_value.encode(), values)

        def skip_keys_ending_with_app(text: str) -> set[bytes]:
            found: set[bytes] = set()
            for line in text.splitlines():
                match = self.guard.SECRET_LINE.match(line)
                if not match or "=" not in line:
                    continue
                key = line.split("=", 1)[0].strip()
                if key.casefold().endswith("app"):
                    continue
                found.add(match.group(1).strip("\"'").encode())
            return found

        skipped = skip_keys_ending_with_app(properties.read_text(encoding="utf-8"))
        self.assertNotIn(app_value.encode(), skipped)
        self.assertIn(LEAK_VALUE.encode(), skipped)
        self.assertNotEqual(values, skipped)
        found = self.guard.findings("notes.txt", app_value.encode(), values, [])
        self.assertEqual(["known secret value"], found)
        self.assertNotIn(app_value, " ".join(found))

        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "0"  # nosec B105 - a switch, not a secret
        skipped = self.hooks.install_secret_guard(self.repo, GUARD)
        self.assertEqual("skipped", skipped["status"])
        self.assertNotIn("hooksPath", skipped)
        self.assertEqual("CHAOS_ENGINE_SECRET_GUARD=0", skipped["reason"])
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "1"  # nosec B105 - a switch, not a secret
        result = self.hooks.install_secret_guard(self.repo, GUARD)
        self.assertIn("hooksPath", result)
        installed = Path(result["hooksPath"]) / "secret_guard.py"
        self.assertEqual(GUARD.read_bytes(), installed.read_bytes())
        self.assertEqual(("pass", ""), self.hooks.guard_health(self.repo))
        installed.write_text("value = 1\n", encoding="utf-8")
        status, reason = self.hooks.guard_health(self.repo)
        self.assertEqual("fail", status)
        self.assertEqual("secret_guard.py differs from the canonical guard", reason)
        self.assertNotIn(app_value, reason)

    def test_owner_approved_force_with_lease_on_main_is_allowed_once_502(self):
        remote = self.repo.parent / "force_remote.git"
        self.assertEqual(0, run(self.repo.parent, "init", "-q", "--bare", str(remote)).returncode)
        run(self.repo, "checkout", "-q", "-b", "main")
        run(self.repo, "remote", "add", "origin", str(remote))
        run(self.repo, "push", "-u", "origin", "main")
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "1"  # nosec B105
        self.hooks.install_secret_guard(self.repo, GUARD)
        (self.repo / "a.txt").write_text("amended 1\n", encoding="utf-8")
        run(self.repo, "add", "a.txt")
        run(self.repo, "commit", "-q", "--amend", "-m", "amended init")
        res1 = run(self.repo, "push", "--force-with-lease", "origin", "main")
        self.assertNotEqual(0, res1.returncode)
        self.assertIn("no direct push to refs/heads/main", res1.stderr)
        state = self.repo / ".chaos-engine-state"
        state.mkdir(exist_ok=True)
        (state / "force-push-approval.txt").write_text("git push --force-with-lease origin main\n", encoding="utf-8")
        res2 = run(self.repo, "push", "--force-with-lease", "origin", "main")
        self.assertEqual(0, res2.returncode, res2.stderr)
        (self.repo / "a.txt").write_text("amended 2\n", encoding="utf-8")
        run(self.repo, "add", "a.txt")
        run(self.repo, "commit", "-q", "--amend", "-m", "amended again")
        res3 = run(self.repo, "push", "--force-with-lease", "origin", "main")
        self.assertNotEqual(0, res3.returncode)
        self.assertIn("no direct push to refs/heads/main", res3.stderr)

    def test_chained_secret_guard_py_is_not_shimmed_and_health_checks_compile_7323(self):
        os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "1"  # nosec B105
        chained = self.repo / "tools/git-hooks"
        chained.mkdir(parents=True)
        for name, text in {"secret_guard.py": "import sys\n", "commit-msg": "#!/bin/sh\nexit 0\n", "__init__.py": "", "README": "docs\n"}.items():
            (chained / name).write_text(text, encoding="utf-8")
            (chained / name).chmod(0o755)
        run(self.repo, "config", "core.hooksPath", "tools/git-hooks")
        result = self.hooks.install_secret_guard(self.repo, GUARD)
        self.assertEqual(result["shims"], ["commit-msg"])
        target = Path(result["hooksPath"])
        self.assertEqual((target / "secret_guard.py").read_bytes(), GUARD.read_bytes())
        self.assertFalse((target / "__init__.py").exists())
        self.assertEqual(self.hooks.guard_health(self.repo)[0], "pass")
        (self.repo / "a.txt").write_text("hello\n", encoding="utf-8")
        run(self.repo, "add", "a.txt")
        self.assertEqual(0, run(self.repo, "commit", "-q", "-m", "c").returncode)
        (target / "secret_guard.py").write_text('case "$x" in\n  ""|/*) ;;\n', encoding="utf-8")
        status, reason = self.hooks.guard_health(self.repo)
        self.assertEqual(status, "fail")
        self.assertIn("secret_guard.py", reason)

    def test_generic_api_key_entropy_and_gitleaks_allowlist(self):
        high = b'auth_token = "x9KmP2qR7vL4nW8zB3cF6yT1"\n'
        low = b'auth_token = "aaaaabbbbbcccccddddd12"\n'
        self.assertEqual(["high-entropy generic API key"], self.guard.findings("src/cfg.py", high, set(), []))
        self.assertEqual([], self.guard.findings("src/cfg.py", low, set(), []))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".gitleaks.toml").write_text(
                '[allowlist]\npaths = ["tests/fixtures/.*"]\nregexes = ["^x9KmP2qR7vL4nW8zB3cF6yT1$"]\n',
                encoding="utf-8",
            )
            gl = self.guard._load_gitleaks_allowlist(root)
            self.assertEqual([], self.guard.findings("tests/fixtures/sample.py", high, set(), [], gitleaks_allowlist=gl))
            self.assertEqual([], self.guard.findings("src/cfg.py", high, set(), [], gitleaks_allowlist=gl))
            (root / ".gitleaks.toml").write_text("not = [valid toml\n", encoding="utf-8")
            self.assertEqual({"paths": [], "regexes": []}, self.guard._load_gitleaks_allowlist(root))


# assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_shaft_template_ships_the_same_guard_and_hooks.


if __name__ == "__main__":
    unittest.main()
