"""Session-start update check. The fetcher is injected. No network."""

from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def _module_text(path: Path) -> str:
    parts = path.parent / f"{path.stem}_parts"
    chunks = [path.read_text(encoding="utf-8")]
    if parts.is_dir():
        chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
    return "".join(chunks)


sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, references_root  # noqa: E402

from runtime.update_check import session_start_update_check  # noqa: E402


class UpdateCheckTests(unittest.TestCase):
    def test_same_version_is_up_to_date_and_does_not_change_the_file(self):
        target = self._version_file("0.4.20261115.5")
        before = target.read_bytes()
        applied: list[str] = []
        status = session_start_update_check(fetcher=lambda: "v0.4.20261115.5", version_file=target, confirm=True, apply=applied.append, )
        self.assertEqual("up-to-date", status)
        self.assertEqual(before, target.read_bytes())
        self.assertEqual([], applied)

    def test_older_remote_is_up_to_date(self):
        status = session_start_update_check(fetcher=lambda: "0.4.20261114.1", installed="0.4.20261115.5", )
        self.assertEqual("up-to-date", status)

    def test_newer_release_without_confirmation_does_not_apply(self):
        target = self._version_file("0.4.20261115.5")
        before = target.read_bytes()
        applied: list[str] = []
        status = session_start_update_check(fetcher=lambda: "0.4.20261116.1", version_file=target, confirm=False, apply=applied.append, )
        self.assertEqual("update available: 0.4.20261116.1", status)
        self.assertEqual(before, target.read_bytes())
        self.assertEqual([], applied)

    def test_confirmation_calls_apply_once(self):
        applied: list[str] = []
        status = session_start_update_check(fetcher=lambda: "v0.4.20261116.1", installed="0.4.20261115.5", confirm=True, apply=applied.append, )
        self.assertEqual("update confirmed: v0.4.20261116.1", status)
        self.assertEqual(["v0.4.20261116.1"], applied)

    def test_confirmed_payload_writes_named_files_and_refuses_traversal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = root / "VERSION"
            marker.write_text("1.0.0\n", encoding="utf-8")
            payload = {"version": "1.1.0", "root": str(root), "files": {"VERSION": "1.1.0\n", "../outside": "no\n"}, }
            reported = session_start_update_check(lambda: payload, "1.0.0", False)
            self.assertEqual("update available: 1.1.0", reported)
            self.assertEqual("1.0.0\n", marker.read_text(encoding="utf-8"))
            applied = session_start_update_check(lambda: payload, "1.0.0", True)
            self.assertEqual("update confirmed: 1.1.0", applied)
            self.assertEqual("1.1.0\n", marker.read_text(encoding="utf-8"))
            self.assertFalse((root.parent / "outside").exists())

    def test_failed_fetch_does_not_raise_or_change_files(self):
        target = self._version_file("0.4.20261115.5")
        before = target.read_bytes()

        def broken() -> str:
            raise OSError("network down")

        status = session_start_update_check(fetcher=broken, version_file=target, confirm=True, apply=lambda _version: None, )
        self.assertEqual("update check failed", status)
        self.assertEqual(before, target.read_bytes())

    def test_session_start_names_the_check_in_lifecycle_and_the_guard(self):
        text = (references_root(ROOT) / "lifecycle-hooks.md").read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| `SessionStart` |"))
        self.assertIn("session_start_update_check", row)
        lifecycle = (hooks_root(ROOT) / "lifecycle.py").read_text(encoding="utf-8")
        guard = _module_text(hooks_root(ROOT) / "guard.py")
        self.assertIn("session_start_update_check()", lifecycle)
        self.assertNotIn("session_start_update_check(", guard)

    def test_session_start_reports_a_newer_release_without_changing_files(self):
        version_path = ROOT / "VERSION"
        before = version_path.read_text(encoding="utf-8")
        environment = {**os.environ, "CHAOS_ENGINE_RELEASE_VERSION": "9.9.9", "CHAOS_ENGINE_STORE_REFRESH": "0", "CHAOS_ENGINE_PROTECTED_CHECKOUTS": str(ROOT), }
        environment.pop("CHAOS_ENGINE_APPLY_UPDATE", None)
        result = subprocess.run(  # nosec B603 - fixed interpreter and hook.
            [sys.executable, str(hooks_root(ROOT) / "guard.py")],
            input=json.dumps({"hook_event_name": "SessionStart", "cwd": str(ROOT)}),
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("9.9.9", result.stdout)
        self.assertNotIn("update confirmed", result.stdout)
        self.assertEqual(before, version_path.read_text(encoding="utf-8"))

    def test_daily_update_check_once_per_calendar_day_and_first_prompt(self):
        from runtime.update_check import daily_update_check_once, format_update_offer, update_check_cli

        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            calls = []

            def fake_fetch():
                calls.append(1)
                return "9.9.9"

            import datetime as _dt

            today_utc = _dt.datetime.now(_dt.timezone.utc).date()
            day_one = (today_utc - _dt.timedelta(days=2)).isoformat()
            day_two = (today_utc - _dt.timedelta(days=1)).isoformat()
            offline_date = (today_utc - _dt.timedelta(days=3)).isoformat()
            first = daily_update_check_once(state, fetcher=fake_fetch, installed="1.0.0", today=day_one)
            second = daily_update_check_once(state, fetcher=fake_fetch, installed="1.0.0", today=day_one)
            next_day = daily_update_check_once(state, fetcher=fake_fetch, installed="1.0.0", today=day_two)
            self.assertEqual("update available: 9.9.9", first)
            self.assertEqual("skipped", second)
            self.assertEqual("update available: 9.9.9", next_day)
            self.assertEqual(2, len(calls))

            offer = format_update_offer(first, "1.0.0")
            self.assertIn("chaos-engine upgrade", offer)
            self.assertIn("tool.py upgrade", offer)
            self.assertEqual("", format_update_offer("up-to-date", "1.0.0"))

            def fail_fetch():
                raise RuntimeError("offline")

            offline_day = daily_update_check_once(state, fetcher=fail_fetch, installed="1.0.0", today=offline_date)
            offline_repeat = daily_update_check_once(state, fetcher=fail_fetch, installed="1.0.0", today=offline_date)
            self.assertEqual("update check failed", offline_day)
            self.assertEqual("skipped", offline_repeat)

            cli_out1 = io.StringIO()
            with redirect_stdout(cli_out1):
                rc1 = update_check_cli(ROOT, Path(td), ["--daily", "--json"], state_root=state, fetcher=lambda: "9.9.9")
            self.assertEqual(0, rc1)
            self.assertIn("update available: 9.9.9", cli_out1.getvalue())
            cli_out2 = io.StringIO()
            with redirect_stdout(cli_out2):
                rc2 = update_check_cli(ROOT, Path(td), ["--daily", "--json"], state_root=state, fetcher=lambda: "9.9.9")
            self.assertEqual(0, rc2)
            self.assertIn("skipped", cli_out2.getvalue())

    def test_948_payload_freshness_notice_detects_hook_drift_without_auto_applying(self):
        from runtime.update_check import format_payload_reload_notice, payload_freshness_notice, update_check_cli

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            origin = base / "origin.git"
            repo = base / "repo"
            subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
            subprocess.run(["git", "clone", str(origin), str(repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "checkout", "-B", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            (repo / "harness" / "hooks").mkdir(parents=True)
            (repo / "harness" / "hooks" / "guard.py").write_text("# v1\n", encoding="utf-8")
            (repo / "README.md").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "v1"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "push", "-u", "origin", "main"], check=True, capture_output=True)
            c1 = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
            ).stdout.strip()

            receipt = base / "user-receipt.json"
            receipt.write_text(json.dumps({"commit": c1, "source": str(repo)}), encoding="utf-8")

            # Same commit -> no notice.
            self.assertIsNone(payload_freshness_notice(repo, receipt_path=receipt))

            # Doc-only commit ahead of installed receipt -> no hook/runtime drift notice.
            (repo / "README.md").write_text("v2\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "docs"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "push", "origin", "main"], check=True, capture_output=True)
            self.assertIsNone(payload_freshness_notice(repo, receipt_path=receipt))

            # Hook/runtime commit ahead of installed receipt -> advisory notice (never auto-applies).
            (repo / "harness" / "hooks" / "guard.py").write_text("# v2\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "harness/hooks/guard.py"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "hooks v2"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "push", "origin", "main"], check=True, capture_output=True)
            info = payload_freshness_notice(repo, receipt_path=receipt)
            self.assertIsNotNone(info)
            self.assertEqual("payload-behind", info["status"])
            self.assertEqual(2, info["behind"])
            msg = format_payload_reload_notice(info)
            self.assertIn("tool.py upgrade --scope user", msg)
            self.assertIn("never auto-applies", msg)
            # Receipt file itself remains untouched.
            self.assertEqual(c1, json.loads(receipt.read_text(encoding="utf-8"))["commit"])

            env = {
                **os.environ,
                "CHAOS_ENGINE_USER_RECEIPT": str(receipt),
                "CHAOS_ENGINE_RELEASE_VERSION": "0.0.0",
            }
            with unittest.mock.patch.dict(os.environ, env, clear=False):
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(0, update_check_cli(ROOT, repo, ["--json"], state_root=base / "st", fetcher=lambda: "0.0.0"))
                parsed = json.loads(out.getvalue())
                self.assertIn("tool.py upgrade --scope user", parsed.get("payload_notice", ""))

            # Unknown/shallow commit (git merge-base exit 128) or unsafe ref must return None, not payload-diverged.
            missing_rcpt = base / "missing-receipt.json"
            missing_rcpt.write_text(json.dumps({"commit": "deadbeef" * 5, "source": str(repo)}), encoding="utf-8")
            self.assertIsNone(payload_freshness_notice(repo, receipt_path=missing_rcpt))
            bad_rcpt = base / "bad-receipt.json"
            bad_rcpt.write_text(json.dumps({"commit": "--upload-pack=evil", "source": str(repo)}), encoding="utf-8")
            self.assertIsNone(payload_freshness_notice(repo, receipt_path=bad_rcpt))

            # Direct SessionStart lifecycle integration surfaces payload notice when explicitly enabled.
            from hooks import lifecycle as lc_mod

            ss_env = {
                **os.environ,
                "CHAOS_ENGINE_USER_RECEIPT": str(receipt),
                "CHAOS_ENGINE_CHECK_PAYLOAD_FRESHNESS": "1",
                "CHAOS_ENGINE_SKIP_UPDATE_CHECK": "0",
                "CHAOS_ENGINE_STORE_REFRESH": "0",
            }
            with unittest.mock.patch.dict(os.environ, ss_env, clear=False):
                ctx = lc_mod.session_start_context(None, "active", session_id="s-948-ss", project=repo, hook_event="SessionStart")
                self.assertIn("tool.py upgrade --scope user", ctx)

    def _version_file(self, text: str) -> Path:
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory, True)
        path = directory / "VERSION"
        path.write_text(text + "\n", encoding="utf-8")
        return path


if __name__ == "__main__":
    unittest.main()
