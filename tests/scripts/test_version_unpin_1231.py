"""Regression tests for #1231: remove 2.0.0 launch-pin short-circuits."""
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
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.repo_layout import (  # noqa: E402
    harness_root,
    hooks_root,
    installer_entry,
    installer_root,
    manifest_path,
    runtime_root,
    skills_root,
)
from runtime.version_resolver import (  # noqa: E402
    derive_commit_version,
    derive_remote_commit_version,
    resolve_version,
)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_bootstrap_from_parts(tmp: Path):
    """Assemble installer/bootstrap_parts/*.py into a temp file without modifying the repo."""
    parts = sorted((installer_root(ROOT) / "bootstrap_parts").glob("*.py"))
    out = tmp / "bootstrap_parts_assembled.py"
    out.write_text("".join(part.read_text(encoding="utf-8") for part in parts), encoding="utf-8")
    return _load(f"ce_bootstrap_parts_1231_{id(tmp)}", out)


def _git(repo: Path, *args: str, when: str | None = None) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    if when is not None:
        env["GIT_AUTHOR_DATE"] = when
        env["GIT_COMMITTER_DATE"] = when
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return completed.stdout.strip()


def _commit(repo: Path, when: str, label: str) -> str:
    (repo / "revision").write_text(label + "\n", encoding="utf-8")
    _git(repo, "add", "revision")
    _git(repo, "commit", "-qm", label, when=when)
    return _git(repo, "rev-parse", "HEAD")


def _init_pinned_repo(repo: Path, version: str = "2.0.0") -> tuple[str, str]:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "VERSION").write_text(f"{version}\n", encoding="utf-8")
    _git(repo, "add", "VERSION")
    first = _commit(repo, "2026-12-23T01:00:00Z", "first")
    second = _commit(repo, "2026-12-23T02:00:00Z", "second")
    return first, second


def _minimal_source(root: Path, version: str = "2.0.0") -> tuple[Path, str]:
    source = root / "chaos-engine"
    source.mkdir(parents=True)
    shutil.copy2(installer_entry(ROOT, "install.py"), source / "install.py")
    (source / "VERSION").write_text(f"{version}\n", encoding="utf-8")
    shutil.copy2(manifest_path(ROOT, "distributions.json"), source / "distributions.json")
    shutil.copy2(manifest_path(ROOT, "dependencies.json"), source / "dependencies.json")
    copies = {
        "profiles/portable": harness_root(ROOT) / "profiles" / "portable",
        "runtime": runtime_root(ROOT),
        "hooks": hooks_root(ROOT),
        "skills/chaos-engine": skills_root(ROOT) / "chaos-engine",
    }
    for name, origin in copies.items():
        shutil.copytree(origin, source / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    _git(source, "init", "-q", "-b", "main")
    _git(source, "add", ".")
    _git(source, "commit", "-qm", "first", when="2026-12-23T01:00:00Z")
    head = _commit(source, "2026-12-23T02:00:00Z", "second")
    return source, head


class _Response:
    def __init__(self, payload: object):
        self._raw = json.dumps(payload).encode("utf-8")
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, _limit=None):
        return self._raw


def _remote_fetcher(sha: str, stamp: str):
    commit = {
        "sha": sha,
        "commit": {"committer": {"date": stamp}, "author": {"date": stamp}},
        "parents": [],
    }

    def fetch(request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        return _Response([commit] if "/commits?" in url else commit)

    return fetch


@unittest.skipIf(shutil.which("git") is None, "git is required")
class VersionUnpin1231Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.install = _load("ce_install_1231", installer_entry(ROOT, "install.py"))

    def test_version_resolver_ignores_launch_pin_and_defaults_to_major_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            _init_pinned_repo(repo, "2.0.0")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "", "CHAOS_ENGINE_OFFLINE": "1"}):
                local = resolve_version(repo)
            self.assertEqual(("2.20261223.1", "local-git", False), tuple(local))

            plain = root / "plain"
            plain.mkdir()
            (plain / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "2.20261223.9", "CHAOS_ENGINE_OFFLINE": "1"}):
                self.assertEqual(("2.20261223.9", "override", False), tuple(resolve_version(plain)))

            (plain / "manifest.json").write_text(
                json.dumps({"source": {"version": "2.20261223.5"}}), encoding="utf-8"
            )
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "", "CHAOS_ENGINE_OFFLINE": "1"}):
                self.assertEqual(("2.20261223.5", "manifest", False), tuple(resolve_version(plain)))

            remote_only = root / "remote-only"
            remote_only.mkdir()
            (remote_only / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            fetcher = _remote_fetcher("a" * 40, "2026-12-23T01:00:00Z")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "", "CHAOS_ENGINE_OFFLINE": ""}):
                resolved = resolve_version(remote_only, allow_remote=True, fetcher=fetcher)
                self.assertEqual(("2.20261223.0", "remote-github", False), tuple(resolved))
                self.assertEqual(
                    "2.20261223.0",
                    derive_remote_commit_version("AutomatestHQ/chaos-engine", "a" * 40, fetcher=fetcher),
                )

            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "", "CHAOS_ENGINE_OFFLINE": "1"}):
                self.assertEqual(("2.0.0", "offline-fallback", True), tuple(resolve_version(remote_only)))

            legacy = root / "legacy"
            legacy.mkdir()
            (legacy / "VERSION").write_text("0.4.20261115.5\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "", "CHAOS_ENGINE_OFFLINE": "1"}):
                self.assertEqual(("0.4.20261115.5", "legacy-pin", False), tuple(resolve_version(legacy)))

            no_ver = root / "no-ver"
            no_ver.mkdir()
            _git(no_ver, "init", "-q", "-b", "main")
            _commit(no_ver, "2026-12-23T01:00:00Z", "only")
            self.assertEqual("2.20261223.0", derive_commit_version(no_ver))

    def test_bootstrap_parts_product_version_info_ignores_launch_pin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bootstrap = _load_bootstrap_from_parts(root)
            self.assertEqual(2, bootstrap._MAJOR_VERSION)

            repo = root / "repo"
            _init_pinned_repo(repo, "2.0.0")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}):
                self.assertEqual(("2.20261223.1", False), bootstrap.product_version_info(repo))

            overlay = root / "overlay"
            overlay.mkdir()
            (overlay / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "2.20261223.9"}):
                self.assertEqual(("2.20261223.9", False), bootstrap.product_version_info(overlay))

            (overlay / "manifest.json").write_text(
                json.dumps({"source": {"version": "2.20261223.5"}}), encoding="utf-8"
            )
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}):
                self.assertEqual(("2.20261223.5", False), bootstrap.product_version_info(overlay))

            bare = root / "bare"
            bare.mkdir()
            (bare / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}):
                self.assertEqual(("2.0.0", True), bootstrap.product_version_info(bare))

            legacy = root / "legacy"
            legacy.mkdir()
            (legacy / "VERSION").write_text("0.4.20261115.5\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": "2.20261223.9"}):
                self.assertEqual(("0.4.20261115.5", False), bootstrap.product_version_info(legacy))

            self.assertEqual(
                "2.20261223.0",
                bootstrap.derive_remote_commit_version(
                    "AutomatestHQ/chaos-engine", "a" * 40, fetcher=_remote_fetcher("a" * 40, "2026-12-23T01:00:00Z")
                ),
            )

    def test_install_stamps_derived_v2_and_doctor_prints_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, head = _minimal_source(root / "source", "2.0.0")
            project = root / "consumer"
            project.mkdir()
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}):
                self.assertEqual("2.20261223.1", self.install.source_version(source))
                self.assertEqual("2.20261223.1", self.install.resolved_source_version(source))
                overlay = self.install.install(project, source, head)
                manifest = json.loads((overlay / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual("2.20261223.1", manifest["source"]["version"])
                self.assertEqual("2.0.0", (overlay / "VERSION").read_text(encoding="utf-8").strip())
                self.assertEqual("2.20261223.1", self.install.overlay_release_version(overlay))
                self.assertEqual("2.20261223.1", self.install.overlay_release_display(overlay))
                report = self.install.format_health_report(
                    {"kind": "doctor", "status": "healthy", "commit": head},
                    release_root=overlay,
                )
            self.assertIn("release: 2.20261223.1", report)
            self.assertNotIn("release: 2.0.0", report)

            bare = root / "bare-overlay"
            bare.mkdir()
            (bare / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_DERIVED_VERSION": ""}):
                self.assertEqual("2.0.0 (offline-fallback)", self.install.overlay_release_display(bare))


if __name__ == "__main__":
    unittest.main()
