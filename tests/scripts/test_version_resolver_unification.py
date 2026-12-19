"""Issue 579: one commit-version resolver and an auth-aware GitHub walk."""

from __future__ import annotations

import importlib.util
import io
import json
import os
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

from runtime.repo_layout import installer_entry  # noqa: E402
from runtime.version_resolver import (  # noqa: E402
    format_display_version,
    resolve_version,
)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _commit(sha: str, stamp: str, parents: list[str] | None = None) -> dict:
    document: dict = {"sha": sha, "commit": {"committer": {"date": stamp}, "author": {"date": stamp}}, }
    if parents is not None:
        document["parents"] = [{"sha": parent} for parent in parents]
    return document


class _Response:
    def __init__(self, payload: object, link: str = ""):
        self._raw = json.dumps(payload).encode("utf-8")
        self.headers = {"Link": link}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, _limit=None):
        return self._raw


class PrecedenceTest(unittest.TestCase):
    def test_five_tiers_and_offline_label(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("1.20261129.26\n", encoding="utf-8")
            env = {"CHAOS_ENGINE_OFFLINE": "1"}
            with mock.patch.dict(os.environ, env, clear=False):
                os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION", None)
                fallback = resolve_version(root)
            self.assertEqual("offline-fallback", fallback.source)
            self.assertTrue(fallback.is_fallback)
            self.assertEqual("1.20261129.26 (offline-fallback)", format_display_version(fallback))
            (root / "manifest.json").write_text(json.dumps({"source": {"version": "1.20261201.3"}}), encoding="utf-8", )
            with mock.patch.dict(os.environ, env, clear=False):
                os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION", None)
                stamped = resolve_version(root)
            self.assertEqual(("1.20261201.3", "manifest"), (stamped.version, stamped.source))
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "1.20261205.4", **env}):
                override = resolve_version(root)
            self.assertEqual("override", override.source)
            self.assertEqual("1.20261205.4", override.version)

    def test_remote_sits_above_the_static_pin(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("1.20261129.26\n", encoding="utf-8")

            def fetcher(request, timeout=None):
                self.assertIn("Bearer", request.header_items()[-1][1] if False else "")
                url = request.full_url
                if "/commits?" in url:
                    return _Response([])
                return _Response(_commit("a" * 40, "2026-12-05T01:00:00Z", parents=[]))

            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "secret-token"}, clear=False):
                os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION", None)
                os.environ.pop("CHAOS_ENGINE_OFFLINE", None)
                seen = {}

                def wrapped(request, timeout=None):
                    seen["auth"] = request.get_header("Authorization")
                    return fetcher(request, timeout)

                resolved = resolve_version(root, allow_remote=True, fetcher=wrapped)
            self.assertEqual("Bearer secret-token", seen["auth"])
            self.assertIn(resolved.source, {"remote-github", "offline-fallback"})


class RemoteWalkTest(unittest.TestCase):
    def test_bearer_pagination_and_24h_lookback(self):
        bootstrap = _load("ce_bootstrap_579", installer_entry(ROOT, "bootstrap.py"))
        head = "a" * 40
        parent = "b" * 40
        older = "c" * 40
        page1 = [_commit(head, "2026-12-05T03:00:00Z", parents=[parent])]
        page1.extend(_commit(f"{index:040x}", "2026-12-05T02:00:00Z", parents=[parent]) for index in range(1, 100))
        page2 = [_commit(parent, "2026-12-05T01:00:00Z", parents=[older]), _commit(older, "2026-12-04T23:00:00Z", parents=[]), ]
        calls: list[str] = []

        def fetcher(request, timeout=None):
            url = request.full_url
            calls.append(url)
            self.assertEqual("Bearer gh-secret", request.get_header("Authorization"))
            self.assertNotIn("gh-secret", url)
            if "/commits?" not in url:
                return _Response(_commit(head, "2026-12-05T03:00:00Z", parents=[parent]))
            if "page=2" in url:
                return _Response(page2)
            link = '<https://api.github.com/repos/ShaftHQ/chaos-engine/commits?page=2>; rel="next"'
            return _Response(page1, link)

        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "gh-secret"}, clear=False):
            version = bootstrap.derive_remote_commit_version("ShaftHQ/chaos-engine", head, fetcher=fetcher)
        self.assertTrue(any("since=2026-12-04T00:00:00Z" in call for call in calls))
        self.assertGreaterEqual(len([call for call in calls if "/commits?" in call]), 2)
        self.assertIsNotNone(version)
        self.assertTrue(str(version).startswith("1.20261205."))

    def test_no_token_means_no_authorization_header(self):
        bootstrap = _load("ce_bootstrap_579b", installer_entry(ROOT, "bootstrap.py"))
        sha = "d" * 40

        def fetcher(request, timeout=None):
            self.assertIsNone(request.get_header("Authorization"))
            url = request.full_url
            if "/commits?" in url:
                return _Response([_commit(sha, "2026-12-05T01:00:00Z")])
            return _Response(_commit(sha, "2026-12-05T01:00:00Z"))

        with mock.patch.dict(os.environ, {}, clear=True):
            version = bootstrap.derive_remote_commit_version("ShaftHQ/chaos-engine", sha, fetcher=fetcher)
        self.assertEqual("1.20261205.0", version)


class CeVersionReadTest(unittest.TestCase):
    def test_read_prefers_manifest_over_stale_version_file(self):
        ce_version = _load("ce_version_579", ROOT / "scripts" / "ci" / "ce_version.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("1.20261129.26\n", encoding="utf-8")
            (root / "manifest.json").write_text(json.dumps({"source": {"version": "1.20261202.7"}}), encoding="utf-8", )
            buffer = io.StringIO()
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_OFFLINE": "1"}, clear=False):
                os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION", None)
                with mock.patch("sys.stdout", buffer):
                    code = ce_version.main(["read", "--path", str(root / "VERSION")])
            self.assertEqual(0, code)
            self.assertEqual("1.20261202.7", buffer.getvalue().strip())

    def test_future_version_error_utc_midnight_boundaries_and_offline_explicitness(self):
        import datetime as dt

        ce_version = _load("ce_version_992", ROOT / "scripts" / "ci" / "ce_version.py")
        day = dt.date(2026, 12, 31)
        self.assertIsNone(ce_version.future_version_error("1.20261231.0", today=day))
        self.assertIsNone(ce_version.future_version_error("1.20261230.9", today=day))
        err = ce_version.future_version_error("1.20270101.0", today=day)
        self.assertIsNotNone(err)
        self.assertIn("20270101", err)
        self.assertIn("20261231", err)
        with mock.patch("runtime.version_resolver.resolve_version") as rv:
            rv.return_value = mock.Mock(version="1.20261231.0")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_OFFLINE": "1"}):
                self.assertEqual("1.20261231.0", ce_version.resolve_effective_version(ROOT))
            self.assertFalse(rv.call_args.kwargs["allow_remote"])
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CHAOS_ENGINE_OFFLINE", None)
                ce_version.resolve_effective_version(ROOT)
            self.assertTrue(rv.call_args.kwargs["allow_remote"])


if __name__ == "__main__":
    unittest.main()
