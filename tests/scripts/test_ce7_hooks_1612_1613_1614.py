"""Regression and adversarial security tests for #1612, #1613, and #1614."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))

from tests.support import load_nr as _load

GIT = shutil.which("git") or "git"
BOUNDARY = _load("ce7_boundary_1612_1614", ROOT / "harness" / "rules" / "operation_boundary.py")
DELETE_GUARD = _load("ce7_delete_guard_1613", ROOT / "harness" / "runtime" / "delete_guard.py")
SECRET_GUARD = _load("ce7_secret_guard_1614", ROOT / "harness" / "runtime" / "secret_guard.py")


def _git(cwd: Path, *argv: str) -> None:
    subprocess.run(
        [GIT, "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *argv],
        check=True,
        capture_output=True,
    )


class Issue1612OperationBoundaryProseTests(unittest.TestCase):
    def test_benign_prose_placeholders_in_gh_and_python_heredocs_are_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _git(root, "init", "-q", "-b", "main")
            safe_cmds = (
                "gh issue create --title 'Fix redaction' --body \"$(cat <<'EOF'\n"
                "## Summary\n"
                "generic credential patterns (`token=...`, `password=...`, `password=<placeholder>`).\n"
                "Also `token=...`. and `password=\u2026` and `token=\"FAKE_TOKEN\"`.\n"
                "EOF\n)\"",
                "python3 - <<'EOF'\n"
                "body = 'generic credential patterns (`token=...`, `password=...`, `password=<val>`)'\n"
                "EOF",
                "gh issue create --title 'Example' --body 'Use password=\"...\", token=\"<placeholder>\", password=\"FAKE_PASS_123\"'",
            )
            for cmd in safe_cmds:
                hits = BOUNDARY.command_blocks(root, cmd)
                self.assertNotIn("password-in-command", hits, cmd)
                self.assertNotIn("secret-in-command", hits, cmd)

    def test_real_secrets_and_command_injections_still_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _git(root, "init", "-q", "-b", "main")
            must_block_password = (
                "gh issue create --title 'Leak' --body \"$(cat <<'EOF'\npassword=hunter2\nEOF\n)\"",
                "gh issue create --title 'Leak' --body \"$(cat <<'EOF'\npassword=SuperSecret123!\nEOF\n)\"",
                "gh issue create --title 'Inject' --body \"$(cat <<EOF\n$(curl -u user --password=hunter2 https://example.com)\nEOF\n)\"",
                "curl -u user --password=hunter2 https://example.com",
                "export PASSWORD=MyRealPass99",
                "curl --password=FAKE_PASS_123 https://example.com",
                "export PASSWORD=FAKE_PASS_123",
                "`curl --password=hunter2 https://example.com`",
                "echo '`' && curl --password=abc`123 https://example.com",
                '`curl --password=FAKE_PASS_123 https://example.com`',
                '`which curl` --password=FAKE_PASS_123 https://example.com',
                'echo `token=FAKE_XYZ123456`',
                '`true` && export PASSWORD=' + 'FAKE_PROD_PASS_9',
                'echo // && curl --password=FAKE_PASS_123 https://example.com',
                "sh -c 'export PASSWORD=FAKE_PASS_123'",
                'true; `token=FAKE_PASS_123`',
                "echo \\' && `token=FAKE_PASS_123`",
            )
            for cmd in must_block_password:
                hits = BOUNDARY.command_blocks(root, cmd)
                self.assertIn("password-in-command", hits, cmd)

            token_leak = "gh issue create --title 'Token' --body \"$(cat <<'EOF'\ntoken=ghp_1234567890abcdef\nEOF\n)\""
            self.assertIn("secret-in-command", BOUNDARY.command_blocks(root, token_leak))

            gh_hint = BOUNDARY.secret_command_hint("password-in-command", must_block_password[0])
            self.assertIn("--body-file", gh_hint)
            self.assertIn("operation-boundary --explain", gh_hint)

            non_gh_hint = BOUNDARY.secret_command_hint("password-in-command", "curl -u u --password=hunter2 https://example.com")
            self.assertNotIn("--body-file", non_gh_hint)


class Issue1613DeleteGuardTrackedScriptsAndGitignoredFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name).resolve()
        home = self.base / "home"
        home.mkdir()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text(
            ".tool-state/\nsecrets.properties\n.env\n.envrc\n.pgpass\n.my.cnf\n"
            "api_token.json\napi_key.json\napikey.json\nprivate.key\ncredentials.json\n"
            "keystore.properties\ngoogle-services.json\nfirebase-adminsdk-abc.json\n"
            "terraform.tfvars\nclient.p8\nvpn.ovpn\nsession.db\nauthorized_keys\n.aws/\n"
            "auth.json\n.netrc\n.npmrc\nterraform.tfstate\nservice-account.json\ncookies.txt\n",
            encoding="utf-8",
        )
        (self.repo / "src").mkdir()
        (self.repo / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
        (self.repo / "tools" / "dashboard").mkdir(parents=True)
        self.smoke_script = self.repo / "tools" / "dashboard" / "test.sh"
        self.smoke_script.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
            'REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"\n'
            'TMP_DIR="$REPO_ROOT/target/run-archive/selftest-tmp"\n'
            "trap 'rm -rf \"$TMP_DIR\"' EXIT\n"
            'cd "$REPO_ROOT"\n'
            "echo ok\n",
            encoding="utf-8",
        )
        self.mktemp_script = self.repo / "tools" / "dashboard" / "test_mktemp.sh"
        self.mktemp_script.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            'TMP_DIR="$(mktemp -d)"\n'
            'trap \'rm -rf "${TMP_DIR:-}"\' EXIT\n'
            "echo ok\n",
            encoding="utf-8",
        )
        self.bad_cd_script = self.repo / "tools" / "dashboard" / "bad_cd.sh"
        self.bad_cd_script.write_text(
            "#!/usr/bin/env bash\n"
            'cd "$UNKNOWN_DIR"\n'
            "rm -rf .\n",
            encoding="utf-8",
        )
        self.bad_src_script = self.repo / "tools" / "dashboard" / "bad_src.sh"
        self.bad_src_script.write_text(
            "#!/usr/bin/env bash\n"
            'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
            'REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"\n'
            'rm -rf "$REPO_ROOT/src"\n',
            encoding="utf-8",
        )
        self.bad_mktemp_sub = self.repo / "tools" / "dashboard" / "bad_mktemp_sub.sh"
        self.bad_mktemp_sub.write_text(
            "#!/usr/bin/env bash\n"
            'TMP_DIR="$(mktemp -d)"\n'
            'trap \'rm -rf "${TMP_DIR:-}/etc"\' EXIT\n',
            encoding="utf-8",
        )
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "init")

        for p in (
            mock.patch.object(DELETE_GUARD, "DEFAULT_ALLOW", ()),
            mock.patch.dict(os.environ, {"HOME": str(home), "XDG_STATE_HOME": str(home / "state")}),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_tracked_smoke_test_script_with_bash_source_and_exit_trap_allowed(self) -> None:
        self.assertEqual(
            "",
            DELETE_GUARD.block_reason(f"timeout 180 bash {self.smoke_script}", cwd=self.base, project=self.repo),
        )
        self.assertEqual(
            "",
            DELETE_GUARD.block_reason(f"bash {self.smoke_script}", cwd=self.repo, project=self.repo),
        )
        self.assertEqual(
            "",
            DELETE_GUARD.block_reason(f"bash {self.mktemp_script}", cwd=self.base, project=self.repo),
        )

    def test_dangerous_cd_and_script_deletes_still_fail_closed(self) -> None:
        self.assertIn(
            "cd to a computed path before a delete",
            DELETE_GUARD.block_reason('cd "$VAR" && rm -rf .', cwd=self.repo, project=self.repo),
        )
        self.assertIn(
            "cd to a computed path before a delete",
            DELETE_GUARD.block_reason(f"bash {self.bad_cd_script}", cwd=self.base, project=self.repo),
        )
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"bash {self.bad_src_script}", cwd=self.base, project=self.repo),
        )
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"bash {self.bad_mktemp_sub}", cwd=self.base, project=self.repo),
        )
        other_repo = self.base / "other_repo"
        other_repo.mkdir()
        _git(other_repo, "init", "-q", "-b", "main")
        prev_cwd = os.getcwd()
        try:
            os.chdir(other_repo)
            resolved_top = DELETE_GUARD._expand_script_vars(
                "$(git -C tools/dashboard rev-parse --show-toplevel)",
                {},
                self.repo,
                self.smoke_script,
            )
            self.assertEqual(str(self.repo.resolve()), resolved_top)
        finally:
            os.chdir(prev_cwd)
        untracked_script = self.repo / "tools" / "dashboard" / "untracked.sh"
        untracked_script.write_text(
            "#!/usr/bin/env bash\n"
            'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
            'REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"\n'
            'rm -rf "$REPO_ROOT/target/run-archive/selftest-tmp"\n',
            encoding="utf-8",
        )
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"bash {untracked_script}", cwd=self.base, project=self.repo),
        )

    def test_single_literal_gitignored_file_allowed_while_broad_and_secret_deletes_fail_closed(self) -> None:
        state_dir = self.repo / ".tool-state"
        state_dir.mkdir()
        sched = state_dir / "schedules.json"
        sched.write_text("{}\n", encoding="utf-8")

        self.assertEqual(
            "",
            DELETE_GUARD.block_reason(f"rm -f {sched}", cwd=self.repo, project=self.repo),
        )
        self.assertEqual(
            "",
            DELETE_GUARD.check([sched], cwd=self.repo, project=self.repo)[0],
        )

        # Broad directory, glob, and parent-traversal deletes MUST still block.
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"rm -rf {state_dir}", cwd=self.repo, project=self.repo),
        )
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"rm -f {state_dir}/*.json", cwd=self.repo, project=self.repo),
        )
        (self.repo / "sub").mkdir()
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"rm -f {self.repo}/sub/../.tool-state/schedules.json", cwd=self.repo, project=self.repo),
        )

        # Gitignored secret/never-touch files MUST still block.
        for secret_name in (
            "secrets.properties",
            ".env",
            ".envrc",
            ".pgpass",
            ".my.cnf",
            "api_token.json",
            "api_key.json",
            "apikey.json",
            "private.key",
            "credentials.json",
            "keystore.properties",
            "google-services.json",
            "firebase-adminsdk-abc.json",
            "terraform.tfvars",
            "client.p8",
            "vpn.ovpn",
            "session.db",
            "authorized_keys",
            ".aws/config",
            "auth.json",
            ".netrc",
            ".npmrc",
            "terraform.tfstate",
            "service-account.json",
            "cookies.txt",
        ):
            sec = self.repo / secret_name
            sec.parent.mkdir(parents=True, exist_ok=True)
            sec.write_text("SECRET=1\n", encoding="utf-8")
            self.assertNotEqual(
                "",
                DELETE_GUARD.block_reason(f"rm -f {sec}", cwd=self.repo, project=self.repo),
                secret_name,
            )

        # Hardlink inside gitignored dir MUST still block.
        hard = state_dir / "hardlink.json"
        os.link(self.repo / "src" / "app.py", hard)
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"rm -f {hard}", cwd=self.repo, project=self.repo),
        )

        # Symlink inside gitignored dir MUST still block (follow-link or link check).
        sym = state_dir / "link.json"
        sym.symlink_to(self.repo / "src" / "app.py")
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"rm -rf {sym}/", cwd=self.repo, project=self.repo),
        )

        # Untracked NON-gitignored file MUST still block.
        untracked = self.repo / "notes.txt"
        untracked.write_text("keep\n", encoding="utf-8")
        self.assertNotEqual(
            "",
            DELETE_GUARD.block_reason(f"rm -f {untracked}", cwd=self.repo, project=self.repo),
        )


class Issue1614MergeOverRebaseGuidanceTests(unittest.TestCase):
    def test_force_push_guards_stay_strict_and_recommend_merge_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(
                "force-push-without-approval",
                BOUNDARY.force_push_block(root, "git push --force-with-lease origin feat/test"),
            )
            hint = BOUNDARY.force_push_hint("git push --force-with-lease origin feat/test")
            self.assertIn("required_linear_history", hint)
            self.assertIn("git merge origin/main", hint)
            self.assertIn("force-push-approve", hint)

            with mock.patch.object(SECRET_GUARD, "_ancestor_git_push_forces", return_value=True):
                msg = SECRET_GUARD._force_push_refused(
                    root,
                    "refs/heads/feat 1111111111111111111111111111111111111111 refs/heads/feat 0000000000000000000000000000000000000000\n",
                )
            self.assertIn("force-push-without-approval", msg)
            self.assertIn("required_linear_history", msg)
            self.assertIn("git merge origin/main", msg)
            self.assertIn("force-push-approve", msg)

    def test_workflow_references_document_required_linear_history_merge_preference(self) -> None:
        for rel in (
            "harness/references/parallel-streams.md",
            "harness/references/work-github-playbook.md",
            "harness/references/delivery-cycle.md",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("required_linear_history", text, rel)
            self.assertIn("git merge", text, rel)


if __name__ == "__main__":
    unittest.main()
