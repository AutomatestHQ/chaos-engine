"""#1234: fail-closed gh pr merge strategy & auditable --admin receipt checks."""
from __future__ import annotations
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402
def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
RECEIPT = _load("ce_admin_receipt_1234", hooks_root(ROOT) / "guard_policies" / "admin_receipt.py")
GUARD = _load("ce_guard_admin_1234", hooks_root(ROOT) / "guard.py")
REPO = "AutomatestHQ/chaos-engine"
ISSUE_URL = f"https://github.com/{REPO}/issues/1235"
def _valid_doc(**overrides):
    doc = {
        "repo": REPO,
        "pr_number": 1234,
        "review_rounds": 2,
        "ci_rounds": 2,
        "p1_failures": 0,
        "followup_issues": [ISSUE_URL],
    }
    doc.update(overrides)
    return doc
def _ok_verifier(owner: str, name: str, number: int, url: str):
    return True, ""
def _bad_verifier(owner: str, name: str, number: int, url: str):
    return False, f"followup issue unreachable: {url}."
def _write_receipt(root: Path, payload: object, *, rel: str = ".chaos-engine-state/admin-merge-receipt.json") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = payload if isinstance(payload, bytes) else (payload if isinstance(payload, str) else json.dumps(payload)).encode("utf-8")
    path.write_bytes(raw)
    return path
class AdminReceiptPolicy1234Test(unittest.TestCase):
    def _check(self, cmd: str, cwd: Path, **kw) -> str:
        kw.setdefault("issue_verifier", _ok_verifier)
        kw.setdefault("repo_resolver", lambda _p: REPO)
        return RECEIPT.admin_merge_block((cmd,), cwd, **kw)
    def test_allowed_merge_and_non_merge_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for cmd in (
                "gh pr merge 1234 --merge",
                "gh pr merge 1234",
                "gh pr merge 1234 --squash=false --rebase=0 --admin=false",
                "gh pr merge 1234 --body '--squash --rebase --admin'",
                "gh pr merge -- -s --admin",
                "gh pr view 1234 --json body",
                'git commit -m "document gh pr merge --admin"',
                'echo "gh pr merge 1234 --squash"',
            ):
                with self.subTest(cmd=cmd):
                    self.assertEqual("", self._check(cmd, root))
    def test_valid_receipt_allows_admin_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_receipt(root, _valid_doc(repo=REPO.lower(), review_rounds=1, ci_rounds=3))
            cases = (
                "gh pr merge 1234 --merge --admin",
                "gh pr merge 1234 --admin",
                "gh pr merge 1234 --admin=true --merge",
                f"gh pr merge 1234 -R {REPO} --merge --admin",
                f"gh -R {REPO} pr merge 1234 --merge --admin",
                f"gh pr merge https://github.com/{REPO}/pull/1234 --merge --admin",
                f'cd "{root}" && gh pr merge 1234 --merge --admin',
                "gh pr merge 1234 --merge --admin >/dev/null",
                "gh pr merge 1234 --merge --admin --body 'a > b'",
                "gh.exe pr merge 1234 --merge --admin",
                "env gh pr merge 1234 --merge --admin",
            )
            for cmd in cases:
                with self.subTest(cmd=cmd):
                    self.assertEqual("", self._check(cmd, root))
            custom = _write_receipt(root, _valid_doc(), rel="custom.json")
            self.assertEqual("", self._check(f'CHAOS_ENGINE_ADMIN_RECEIPT="{custom}" gh pr merge 1234 --merge --admin', root))
    def test_squash_and_rebase_always_denied_even_with_valid_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_receipt(root, _valid_doc())
            for cmd in (
                "gh pr merge 1234 --squash",
                "gh pr merge 1234 --squash=true",
                "gh pr merge 1234 -s",
                "gh pr merge 1234 -ds",
                "gh pr merge 1234 --squash --admin",
                "gh pr merge 1234 --rebase",
                "gh pr merge 1234 --rebase=1",
                "gh pr merge 1234 -r",
                "gh pr merge 1234 -dr",
                "gh pr merge 1234 --rebase --admin",
                "gh.exe pr merge 1234 --squash",
                'bash -c "gh pr merge 1234 --rebase"',
            ):
                with self.subTest(cmd=cmd):
                    self.assertIn("forbidden", self._check(cmd, root))
    def test_unreceipted_admin_and_wrappers_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for cmd in (
                "gh pr merge 1234 --admin",
                "gh pr merge 1234 --merge --admin",
                "gh pr merge 1234 --admin=1",
                "gh.exe pr merge 1234 --admin",
                "env gh pr merge 1234 --admin",
                'env -S "gh pr merge 1234 --admin"',
                'bash -c "gh pr merge 1234 --admin"',
                'eval "gh pr merge 1234 --admin"',
            ):
                with self.subTest(cmd=cmd):
                    self.assertIn("receipt", self._check(cmd, root))
    def test_malformed_and_invalid_receipt_payloads_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_files = (
                b"{not json",
                b"[]",
                b"",
                b'{"repo":"a/b","p1_failures":1,"p1_failures":0}',
                b'{"repo":"a/b","review_rounds":NaN}',
                b"\xff\xfe",
                b" " * (RECEIPT.MAX_RECEIPT_BYTES + 1),
            )
            for idx, raw in enumerate(bad_files):
                with self.subTest(idx=idx):
                    _write_receipt(root, raw)
                    self.assertNotEqual("", self._check("gh pr merge 1234 --merge --admin", root))
            bad_docs = (
                {k: v for k, v in _valid_doc().items() if k != "repo"},
                {k: v for k, v in _valid_doc().items() if k != "review_rounds"},
                {k: v for k, v in _valid_doc().items() if k != "ci_rounds"},
                {k: v for k, v in _valid_doc().items() if k != "p1_failures"},
                {k: v for k, v in _valid_doc().items() if k != "followup_issues"},
                _valid_doc(review_rounds=0),
                _valid_doc(review_rounds=3),
                _valid_doc(review_rounds=True),
                _valid_doc(ci_rounds=1),
                _valid_doc(ci_rounds=2.0),
                _valid_doc(p1_failures=1),
                _valid_doc(p1_failures=False),
                _valid_doc(pr_number=999),
                _valid_doc(pr_number=True),
                _valid_doc(repo="other/repo"),
                _valid_doc(followup_issues=[]),
                _valid_doc(followup_issues=ISSUE_URL),
                _valid_doc(followup_issues=[f"http://github.com/{REPO}/issues/1235"]),
                _valid_doc(followup_issues=[f"file://github.com/{REPO}/issues/1235"]),
                _valid_doc(followup_issues=[f"https://github.com.evil.test/{REPO}/issues/1235"]),
                _valid_doc(followup_issues=[f"https://user@github.com/{REPO}/issues/1235"]),
                _valid_doc(followup_issues=[f"https://github.com:8443/{REPO}/issues/1235"]),
                _valid_doc(followup_issues=[f"https://github.com/{REPO}/issues/1235?x=1"]),
                _valid_doc(followup_issues=[f"https://github.com/{REPO}/pull/1235"]),
                _valid_doc(followup_issues=["https://github.com/other/repo/issues/1235"]),
                _valid_doc(followup_issues=[f"https://github.com/{REPO}/issues/01"]),
            )
            for doc in bad_docs:
                with self.subTest(doc=doc):
                    _write_receipt(root, doc)
                    self.assertNotEqual("", self._check("gh pr merge 1234 --merge --admin", root))
    def test_unreachable_and_gh_issue_verification_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_receipt(root, _valid_doc())
            self.assertIn("unreachable", self._check("gh pr merge 1234 --merge --admin", root, issue_verifier=_bad_verifier))
            def _boom(*_a):
                raise RuntimeError("boom")
            self.assertIn("failed", self._check("gh pr merge 1234 --merge --admin", root, issue_verifier=_boom))
            responses = [
                (1, "", "404"),
                (0, "{bad", ""),
                (0, json.dumps({"state": "open", "pull_request": {}, "labels": [{"name": "ci-followup"}]}), ""),
                (0, json.dumps({"state": "closed", "labels": [{"name": "ci-followup"}]}), ""),
                (0, json.dumps({"state": "open", "labels": [{"name": "bug"}]}), ""),
            ]
            for rc, out, err in responses:
                with self.subTest(rc=rc, out=out):
                    done = subprocess.CompletedProcess(["gh"], rc, out, err)
                    with mock.patch("shutil.which", return_value="/usr/bin/gh"), mock.patch.object(RECEIPT.subprocess, "run", return_value=done):
                        ok, _detail = RECEIPT._verify_issue_gh("AutomatestHQ", "chaos-engine", 1235, ISSUE_URL)
                        self.assertFalse(ok)
            ok_done = subprocess.CompletedProcess(["gh"], 0, json.dumps({"state": "open", "labels": [{"name": "ci-followup"}]}), "")
            with mock.patch("shutil.which", return_value="/usr/bin/gh"), mock.patch.object(RECEIPT.subprocess, "run", return_value=ok_done):
                ok, detail = RECEIPT._verify_issue_gh("AutomatestHQ", "chaos-engine", 1235, ISSUE_URL)
                self.assertTrue(ok)
                self.assertEqual("", detail)
            with mock.patch("shutil.which", return_value=None):
                ok, _detail = RECEIPT._verify_issue_gh("AutomatestHQ", "chaos-engine", 1235, ISSUE_URL)
                self.assertFalse(ok)
    def test_symlink_receipt_and_symlink_dir_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = _write_receipt(root, _valid_doc(), rel="real.json")
            sdir = root / ".chaos-engine-state"
            sdir.mkdir()
            link = sdir / RECEIPT.ADMIN_RECEIPT_FILENAME
            try:
                link.symlink_to(real)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable on this platform")
            self.assertIn("symlink", self._check("gh pr merge 1234 --merge --admin", root))
            link.unlink()
            sdir.rmdir()
            alt = root / "alt_state"
            _write_receipt(alt, _valid_doc(), rel=RECEIPT.ADMIN_RECEIPT_FILENAME)
            sdir.symlink_to(alt)
            self.assertIn("symlink", self._check("gh pr merge 1234 --merge --admin", root))
    def test_shell_injection_and_repo_mismatch_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_receipt(root, _valid_doc())
            for cmd in (
                "gh pr merge 1234 --merge --admin $(echo hi)",
                "gh pr merge 1234 --merge --admin `id`",
                "gh pr merge 1234 --merge --admin <(cat x)",
                "gh pr merge 1234 --merge --admin; echo done",
                "gh pr merge 1234 --merge --admin && echo done",
                "gh pr merge 1234 --merge --admin | cat",
                'env -S "gh pr merge 1234 --admin; id"',
                "gh pr merge 1234 --merge --admin > out.txt",
                'gh pr merge 1234 --merge --admin "unclosed',
                "gh pr merge 1234 --merge --admin\x00",
                "gh pr merge 1234 --merge --admin --repo other/repo",
                f"gh pr merge https://github.com/other/repo/pull/1234 --repo {REPO} --merge --admin",
                f"gh pr merge http://github.com/{REPO}/pull/1234 --merge --admin",
                f'CHAOS_ENGINE_ADMIN_RECEIPT="/tmp/a;id" gh pr merge 1234 --merge --admin',
            ):
                with self.subTest(cmd=cmd):
                    self.assertNotEqual("", self._check(cmd, root))
            self.assertNotEqual("", self._check("gh pr merge 1234 --merge --admin", root, repo_resolver=lambda _p: ""))
    def test_explicit_env_receipt_does_not_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_receipt(root, _valid_doc())
            missing = root / "missing.json"
            with mock.patch.dict(os.environ, {RECEIPT.RECEIPT_ENV_VAR: str(missing)}, clear=False):
                self.assertIn("missing.json", self._check("gh pr merge 1234 --merge --admin", root))
    def test_guard_wiring_and_missing_policy_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIn("forbidden", GUARD._operation_boundary_block(("gh pr merge 1234 --squash",), root))
            self.assertIn("forbidden", GUARD._operation_boundary_block(("gh pr merge 1234 --rebase",), root))
            self.assertNotEqual("", GUARD._operation_boundary_block(("gh pr merge 1234 --merge --admin",), root))
            copy_dir = root / "hooks_copy"
            shutil.copytree(hooks_root(ROOT), copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
            (copy_dir / "guard_policies" / "admin_receipt.py").unlink()
            copied_guard = _load("ce_guard_missing_policy_1234", copy_dir / "guard.py")
            self.assertIn("missing", copied_guard._operation_boundary_block(("gh pr merge 1234 --admin",), root))
            self.assertEqual("", copied_guard._operation_boundary_block(("git status",), root))
    def test_verified_admin_receipt_allows_blocked_and_non_p1_ci_but_keeps_threads_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_receipt(root, _valid_doc())
            failing_blocked = {
                "mergeStateStatus": "BLOCKED",
                "unresolved": 0,
                "checks": [{"name": "lint", "conclusion": "FAILURE", "isRequired": True}],
            }
            ok_done = subprocess.CompletedProcess(["gh"], 0, json.dumps({"state": "open", "labels": [{"name": "ci-followup"}]}), "")
            with mock.patch("shutil.which", return_value="/usr/bin/gh"), mock.patch("subprocess.run", return_value=ok_done):
                self.assertEqual("", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --merge --admin", probe=lambda *_a, **_k: failing_blocked, cwd=root))
                self.assertIn("open", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --merge --admin", probe=lambda *_a, **_k: {**failing_blocked, "unresolved": 1}, cwd=root))
                self.assertIn("DRAFT", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --merge --admin", probe=lambda *_a, **_k: {**failing_blocked, "mergeStateStatus": "DRAFT"}, cwd=root))
                self.assertIn("DIRTY", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --merge --admin", probe=lambda *_a, **_k: {**failing_blocked, "mergeStateStatus": "DIRTY"}, cwd=root))
                self.assertIn("bot", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --merge --admin", probe=lambda *_a, **_k: {**failing_blocked, "actionableBotComments": [{"author": "coderabbit", "body": "fix"}]}, cwd=root))
                self.assertIn("delete-branch", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --merge --admin -d", probe=lambda *_a, **_k: {**failing_blocked, "baseHasMergeQueue": True}, cwd=root))
                self.assertNotEqual("", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --squash --admin", probe=lambda *_a, **_k: failing_blocked, cwd=root))
                self.assertNotEqual("", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --rebase --admin", probe=lambda *_a, **_k: failing_blocked, cwd=root))
            self.assertEqual("", GUARD.merge_readiness_reason({"mergeStateStatus": "BLOCKED", "unresolved": 0, "checks": []}, admin_receipt_verified=True))
            self.assertIn("boom", GUARD.merge_readiness_reason({"error": "boom"}, admin_receipt_verified=True))
            self.assertIn("open", GUARD.merge_readiness_reason({"mergeStateStatus": "BLOCKED", "unresolved": 1, "checks": []}, admin_receipt_verified=True))
            (root / ".chaos-engine-state" / RECEIPT.ADMIN_RECEIPT_FILENAME).unlink()
            self.assertIn("BLOCKED", GUARD.merge_before_ready_reason(f"gh pr merge 1234 -R {REPO} --merge --admin", probe=lambda *_a, **_k: failing_blocked, cwd=root))
if __name__ == "__main__":
    unittest.main()
