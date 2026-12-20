"""Bootstrap download, auth, and UX tests split from test_chaos_engine_bootstrap.py."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
import unittest.mock as mock
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # noqa: E402
from tests.scripts.test_chaos_engine_bootstrap import (
    COMMIT_ONE,
    ROOT,
    Response,
    _SH_REPO,
    _SKILL_REL,
    _TD,
    _TDP,
    _rt,
    _run_main_with_opener,
    _tree_blob,
    _tree_dir,
    blob_tree_entry,
    installer_root,
    load,
    load_unregistered,
    runtime_root,
)


class GitHubAuthAndRateLimitTest(unittest.TestCase):
    """#6235: reuse an existing GitHub login and make the rate-limit error actionable."""

    API = "https://api.github.com/repos/ShaftHQ/SHAFT_ENGINE"
    # Synthetic fixture value, built at runtime so it never looks like a real credential.
    FIXTURE_VALUE = "gho_" + "fixture" + "0123456789"

    def setUp(self):
        self.module = load()
        environment = {key: value for key, value in os.environ.items() if key not in {"GITHUB_TOKEN", "GH_TOKEN", "CHAOS_ENGINE_GH_AUTH"}}
        patcher = mock.patch.dict(os.environ, environment, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def gh(self, stdout=None, *, returncode=0, error=None):
        which = mock.patch.object(self.module.shutil, "which", return_value="/usr/bin/gh")
        run = mock.patch.object(self.module.subprocess, "run", side_effect=error, return_value=subprocess.CompletedProcess(["gh"], returncode, stdout or "", ""))
        return which, run

    def authorization(self, url=API):
        return self.module.request(url).get_header("Authorization")

    def test_github_token_wins_over_gh_token_and_gh_cli(self):
        which, run = self.gh(self.FIXTURE_VALUE + "-cli\n")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "actions", "GH_TOKEN": "user"}), which, run as called:  # nosec B105 - synthetic test token
            self.assertEqual("Bearer actions", self.authorization())
        called.assert_not_called()

    def test_gh_token_is_used_when_github_token_is_absent(self):
        which, run = self.gh(self.FIXTURE_VALUE + "\n")
        with mock.patch.dict(os.environ, {"GH_TOKEN": "user"}), which, run as called:  # nosec B105 - synthetic test token
            self.assertEqual("Bearer user", self.authorization())
        called.assert_not_called()

    def test_gh_auth_token_is_used_automatically_with_a_bounded_timeout(self):
        which, run = self.gh(self.FIXTURE_VALUE + "\n")
        with which, run as called:
            self.assertEqual(f"Bearer {self.FIXTURE_VALUE}", self.authorization())
            self.assertEqual(f"Bearer {self.FIXTURE_VALUE}", self.authorization(self.API + "/commits/main"))
        called.assert_called_once()
        argv = called.call_args.args[0]
        self.assertEqual(["auth", "token", "--hostname", "github.com"], argv[1:])
        self.assertLessEqual(called.call_args.kwargs["timeout"], 10)

    def test_missing_failing_or_slow_gh_falls_back_to_anonymous(self):
        with mock.patch.object(self.module.shutil, "which", return_value=None):
            self.assertIsNone(self.authorization())
        self.module._GH_CLI_TOKEN.clear()
        which, run = self.gh("", returncode=1)
        with which, run:
            self.assertIsNone(self.authorization())
        self.module._GH_CLI_TOKEN.clear()
        which, run = self.gh(error=subprocess.TimeoutExpired(["gh"], 5))
        with which, run:
            self.assertIsNone(self.authorization())

    def test_gh_cli_can_be_disabled_and_never_serves_other_hosts(self):
        which, run = self.gh(self.FIXTURE_VALUE)
        with mock.patch.dict(os.environ, {"CHAOS_ENGINE_GH_AUTH": "0"}), which, run as called:
            self.assertIsNone(self.authorization())
        called.assert_not_called()
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": self.FIXTURE_VALUE}):
            self.assertIsNone(self.authorization("https://example.invalid/bootstrap.py"))

    def rate_limited(self, code=403):
        reset = int(time.time()) + 1800
        return urllib.error.HTTPError(self.API, code, "rate limit exceeded", {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(reset)}, None), reset

    def test_anonymous_rate_limit_names_the_exact_fix_and_reset_time(self):
        error, reset = self.rate_limited()
        opener = mock.Mock(side_effect=error)
        with mock.patch.object(self.module.shutil, "which", return_value=None), self.assertRaises(RuntimeError) as raised:
            self.module.read_response(opener, self.API, sleeper=mock.Mock())
        message = str(raised.exception)
        self.assertIn("rate limit", message)
        self.assertIn('GITHUB_TOKEN="$(gh auth token)"', message)
        self.assertIn("gh auth login", message)
        stamp = time.strftime("%H:%M UTC", time.gmtime(reset))
        self.assertIn(stamp, message)
        self.assertEqual("CE-GITHUB-RATE-LIMIT", self.module.classify_install_error(raised.exception))
        opener.assert_called_once()

    def test_authenticated_rate_limit_never_prints_the_token(self):
        error, _ = self.rate_limited(429)
        opener = mock.Mock(side_effect=error)
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, {"GH_TOKEN": self.FIXTURE_VALUE}), self.assertRaises(RuntimeError) as raised:
            self.module.read_response(opener, self.API, sleeper=mock.Mock())
        with mock.patch("sys.stderr", stderr):
            self.module.emit_install_failure(self.module.classify_install_error(raised.exception), raised.exception, "ShaftHQ/SHAFT_ENGINE")
        output = stderr.getvalue()
        self.assertIn("Installation failed", output)
        self.assertIn("Fix locally with your agent", output)
        self.assertIn("issues/new?", output)
        # Token value must never appear; advice may live in the prefilled URL.
        self.assertNotIn(self.FIXTURE_VALUE, output + str(raised.exception) + repr(raised.exception.args))
        self.assertNotIn(self.FIXTURE_VALUE, output.split("issues/new?", 1)[-1])

    def test_forbidden_without_rate_limit_headers_keeps_the_generic_error(self):
        forbidden = urllib.error.HTTPError(self.API, 403, "Forbidden", {}, None)
        with mock.patch.object(self.module.shutil, "which", return_value=None), self.assertRaises(RuntimeError) as raised:
            self.module.read_response(mock.Mock(side_effect=forbidden), self.API, sleeper=mock.Mock())
        self.assertEqual("unable to resolve latest ChaosEngine from the configured upstream", str(raised.exception))

    def test_rate_limit_reason_without_headers_names_status_and_safe_path(self):
        url = self.API + "?access_token=should-not-leak"
        limited = urllib.error.HTTPError(url, 403, "rate limit exceeded", {}, None)
        with mock.patch.object(self.module.shutil, "which", return_value=None), self.assertRaises(RuntimeError) as raised:
            self.module.read_response(mock.Mock(side_effect=limited), url, sleeper=mock.Mock())
        message = str(raised.exception)
        self.assertIn("403", message)
        self.assertIn("/repos/ShaftHQ/SHAFT_ENGINE", message)
        self.assertNotIn("should-not-leak", message)
        self.assertNotIn("access_token", message)
        self.assertNotIn("is spent", message)

    def test_dependency_resolver_shares_the_token_order(self):
        module = load_unregistered("ce_deps_6235", runtime_root(ROOT) / "dependencies.py")
        seen = []

        def opener(request, timeout):
            seen.append(request.get_header("Authorization"))
            return Response(b"{}")

        with mock.patch.dict(os.environ, {"GH_TOKEN": "user", "CHAOS_ENGINE_GH_AUTH": "0"}):  # nosec B105 - synthetic test token
            module._read_json_url("https://api.github.com/repos/a/b/releases/latest", opener=opener)
            module._read_json_url("https://example.invalid/latest.json", opener=opener)
        self.assertEqual(["Bearer user", None], seen)


class InstallSummaryMatchesDoctorTest(unittest.TestCase):
    """#6493: the summary said 15/15 healthy while doctor reported 18/19."""

    DOCTOR = {
        "status": "healthy",
        "commit": COMMIT_ONE,
        "components": {
            "core": {"status": "healthy", "taskImpact": "required"},
            "optional-extra": {"status": "absent", "taskImpact": "optional"},
            "graphify": {"status": "degraded", "taskImpact": "required-when-indexed"},
            "memory": {"status": "compatible-legacy", "taskImpact": "advisory"},
            "mempalace": {"status": "sync-advisory", "taskImpact": "advisory"},
        },
    }

    def test_summary_counts_components_the_way_doctor_does(self):
        module = load()
        installer = load_unregistered("ce_install_6493", installer_root(ROOT) / "install.py")

        healthy, total, attention = module.doctor_component_counts(self.DOCTOR["components"])
        doctor_text = installer.format_health_report(self.DOCTOR)
        report = module.format_install_report(
            project=Path("project"),
            doctor_status="healthy",
            healthy=healthy,
            total=total,
            attention=attention,
            commit=COMMIT_ONE,
            clients={},
            repository="Example/Project",
            source_label=None,
            elapsed="00:01",
        )

        self.assertIn(f"components: {healthy}/{total} healthy", doctor_text)
        self.assertEqual((3, 5), (healthy, total))
        self.assertEqual(("graphify degraded", "mempalace sync-advisory"), attention)
        self.assertIn("Needs attention: graphify degraded, mempalace sync-advisory", report)
        self.assertIn("Installed in 00:01 - Doctor 3/5 (2 needs attention)", report)
        self.assertIn("Doctor: healthy (3/5 components healthy)", report)

    def test_final_summary_runs_doctor_from_the_installed_core(self):
        module = load()
        with _TD() as temporary:
            target = Path(temporary) / ".chaos-engine"
            target.mkdir()
            (target / "install.py").write_text("def doctor_with_dependencies(project, **options):\n" + f"    return {{'status': 'healthy', 'components': {self.DOCTOR['components']!r}, " + "'options': options}\n", encoding="utf-8")
            fallback = {"status": "healthy", "components": {"core": {"status": "healthy"}}}

            document = module.final_install_doctor(target, Path(temporary), fallback)
            missing = module.final_install_doctor(Path(temporary) / "absent", Path(temporary), fallback)

        self.assertEqual({"probe_retrieve": True}, document["options"])
        self.assertEqual(5, len(document["components"]))
        self.assertIs(fallback, missing)


    def test_verify_gate_runs_doctor_from_the_installed_core(self):
        """#6499: the gate checks the same component set as install.py doctor."""
        module = load()
        downloaded = mock.Mock()
        downloaded.doctor_with_dependencies.return_value = {"components": {"core": {}}}
        with _TD() as temporary:
            target = Path(temporary) / ".chaos-engine"
            target.mkdir()
            (target / "install.py").write_text("def doctor_with_dependencies(project, **options):\n" + f"    return {{'components': {self.DOCTOR['components']!r}, 'options': options}}\n", encoding="utf-8")
            gate = module.verify_gate_doctor(downloaded, target, Path(temporary))
            summary = module.final_install_doctor(target, Path(temporary), {})
            fallback = module.verify_gate_doctor(downloaded, Path(temporary) / "absent", Path(temporary))

        self.assertEqual({"verify_clients": False}, gate["options"])
        self.assertEqual(set(summary["components"]), set(gate["components"]))
        downloaded.doctor_with_dependencies.assert_called_once_with(Path(temporary), verify_clients=False)
        self.assertEqual({"components": {"core": {}}}, fallback)


def _http_504(url: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, 504, "Gateway Timeout", {}, None)


def _request_url(request) -> str:
    return str(request.full_url if hasattr(request, "full_url") else request)


def _gzip_tarball(members: dict[str, bytes]) -> bytes:
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, payload in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


class InstallerPhase0DownloadTest(unittest.TestCase):
    """#7771: accurate download failures, and no hard fail when a core is already installed."""

    def _core(self, project: Path, commit: str = COMMIT_ONE) -> dict[str, bytes]:
        core = project / ".chaos-engine"
        core.mkdir()
        (core / "manifest.json").write_text(json.dumps({"source": {"commit": commit}}) + "\n", encoding="utf-8")
        (core / "install.py").write_text(
            "def doctor_with_dependencies(project, verify_clients=True, probe_retrieve=False):\n"
            f"    return {{'status': 'healthy', 'commit': {commit!r}, "
            "'components': {'kernel': {'status': 'healthy'}}}\n",
            encoding="utf-8",
        )
        (core / "marker.txt").write_text("keep\n", encoding="utf-8")
        return {path.relative_to(core).as_posix(): path.read_bytes() for path in core.rglob("*") if path.is_file()}

    def _snapshot(self, project: Path) -> dict[str, bytes]:
        core = project / ".chaos-engine"
        return {path.relative_to(core).as_posix(): path.read_bytes() for path in core.rglob("*") if path.is_file()}

    def _opener_504_after_resolve(self, commit: str = COMMIT_ONE):
        def open_url(request, timeout=0):
            del timeout
            url = _request_url(request)
            if "/commits/" in url:
                return Response(json.dumps({"sha": commit}).encode())
            raise _http_504(url)

        return open_url

    def test_download_504_with_existing_core_is_soft_and_leaves_core(self):
        module = load()
        with _TDP() as project:
            before = self._core(project, COMMIT_ONE)
            stream = io.StringIO()
            reporter = module.InstallReporter(stream=stream)
            with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None):
                result = module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=self._opener_504_after_resolve(), reporter=reporter)
            self.assertEqual(before, self._snapshot(project))
            self.assertFalse((project / ".chaos-engine.backup").exists())
            self.assertEqual("upgrade-skipped", result["status"])
            self.assertEqual("CE-UPGRADE-DEFERRED", result["error"])
            self.assertEqual(COMMIT_ONE, result["commit"])
            self.assertEqual("healthy", result["doctor"]["status"])
            self.assertEqual("healthy", result["components"]["kernel"]["status"])
            self.assertNotIn("unable to resolve latest", result["cause"])
            self.assertIn("HTTP 504", result["cause"])
            self.assertIn("4 attempts", result["cause"])
            deferred = stream.getvalue().split("CE-UPGRADE-DEFERRED", 1)[1]
            self.assertIn("unchanged and working", deferred)
            self.assertIn("HTTP 504", deferred)
            self.assertIn("Rerun the installer later", deferred)
            self.assertNotIn(str(project), deferred)
            self.assertNotIn("CE-INSTALL-FAILED", stream.getvalue())
            trace = "\n".join(message for _offset, message in reporter.traces)
            self.assertIn("upstream failed path=/", trace)
            self.assertNotIn(str(project), trace)
            self.assertNotRegex(trace, r"(?i)(token|secret|password)=")

    def test_download_504_with_existing_core_exits_zero(self):
        module = load()
        with _TDP() as project:
            before = self._core(project, COMMIT_ONE)
            stderr, stdout = io.StringIO(), io.StringIO()
            argv = ["bootstrap.py", "--project", str(project), "--repository", _SH_REPO, "--branch", "main", "--skip-tools"]
            with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None):
                self.assertEqual(0, _run_main_with_opener(module, argv, self._opener_504_after_resolve(), stdout=stdout, stderr=stderr))
            self.assertEqual(before, self._snapshot(project))
            payload = json.loads(stdout.getvalue())
            self.assertEqual("upgrade-skipped", payload["status"])
            self.assertEqual("CE-UPGRADE-DEFERRED", payload["error"])
            self.assertIn("unchanged and working", stderr.getvalue())
            self.assertNotIn("Installation failed", stderr.getvalue())
            self.assertNotIn("CE-INSTALL-FAILED", stderr.getvalue())

    def test_download_504_on_fresh_install_is_a_hard_download_failure(self):
        module = load()
        with _TDP() as project:
            stderr, stdout = io.StringIO(), io.StringIO()
            argv = ["bootstrap.py", "--project", str(project), "--repository", _SH_REPO, "--branch", "main", "--skip-tools"]
            with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None):
                self.assertEqual(1, _run_main_with_opener(module, argv, self._opener_504_after_resolve(), stdout=stdout, stderr=stderr))
            self.assertFalse((project / ".chaos-engine").exists())
            self.assertIn("Installation failed", stderr.getvalue())
            self.assertNotIn("CE-UPGRADE-DEFERRED", stderr.getvalue())
            document = json.loads(_rt(project / ".chaos-engine-state" / "install-trace.json"))
            cause = document["result"]["cause"]
            self.assertEqual("failed", document["result"]["status"])
            self.assertEqual("CE-INSTALL-FAILED", document["result"]["error"])
            self.assertIn("unable to download", cause)
            self.assertIn("HTTP 504", cause)
            self.assertIn("4 attempts", cause)
            self.assertNotIn("unable to resolve latest", cause)
            trace = "\n".join(item[1] for item in document["trace"])
            self.assertIn("upstream failed path=/", trace)
            self.assertNotIn(str(project), trace)
            self.assertNotIn(str(project), cause)
            self.assertNotRegex(trace + cause, r"(?i)(token|secret|password)=")

    def test_source_directory_tree_sha_matches_git(self):
        module = load()
        sha = module.source_directory_tree_sha({"VERSION": (b"1\n", False), "sub/a.txt": (b"hello", False), "install.sh": (b"#!/bin/sh\n", True)})
        self.assertEqual("54ecb56f2a2fb2a1d28f3df421a695781f788330", sha)

    @staticmethod
    def _tar_parts():
        return b"skill-from-tar", b"print('ok')\n", b'{"name":"shaft-skills"}\n', b'{"name":"shaft-engine-users"}\n', f"SHAFT_ENGINE-{COMMIT_ONE}"

    def test_download_requests_chaos_engine_subtree_not_whole_repo(self):
        module = load()
        skill, profile, addon = b"skill", b'{"name":"shaft-skills"}\n', b'{"name":"shaft-engine-users"}\n'
        core, skills, engine, pack, addons = "a" * 40, "c" * 40, "b" * 40, "d" * 40, "e" * 40
        root = {"truncated": False, "tree": [_tree_dir("chaos-engine", core), _tree_dir("shaft-skills", skills), _tree_dir("shaft-engine", engine)]}
        listings = {
            core: [blob_tree_entry(_SKILL_REL, skill)],
            skills: [_tree_dir("ce-pack", pack), _tree_dir("ce-addons", addons), _tree_blob("README.md", "f" * 40, 1)],
            pack: [blob_tree_entry("profile.json", profile)],
            addons: [blob_tree_entry("shaft-engine-users/addon.json", addon)],
            engine: [_tree_blob("pom.xml", "9" * 40, 3)],
        }
        urls: list[str] = []

        def opener(request, timeout=0):
            del timeout
            url = _request_url(request)
            urls.append(url)
            if url.endswith(f"/git/trees/{COMMIT_ONE}"):
                return Response(json.dumps(root).encode())
            for sha, entries in listings.items():
                recursive = sha in {core, pack, addons}
                needle = f"/git/trees/{sha}?recursive=1" if recursive else f"/git/trees/{sha}"
                if (needle in url) if recursive else url.endswith(needle):
                    return Response(json.dumps({"truncated": False, "tree": entries}).encode())
            for suffix, body in ((_SKILL_REL, skill), ("shaft-skills/ce-pack/profile.json", profile), ("shaft-skills/ce-addons/shaft-engine-users/addon.json", addon)):
                if url.endswith(suffix):
                    return Response(body)
            raise AssertionError(url)

        with _TD() as temporary:
            destination = Path(temporary)
            source = module.download_source(_SH_REPO, COMMIT_ONE, destination, opener=opener)
            self.assertEqual(skill, (source / _SKILL_REL).read_bytes())
            self.assertEqual(profile, (destination / "shaft-skills/ce-pack/profile.json").read_bytes())
            self.assertEqual(addon, (destination / "shaft-skills/ce-addons/shaft-engine-users/addon.json").read_bytes())
            self.assertFalse((destination / "shaft-engine").exists())
            self.assertFalse((destination / "shaft-skills/README.md").exists())
        self.assertTrue(any(url.endswith(f"/git/trees/{COMMIT_ONE}") for url in urls))
        self.assertFalse(any(f"/git/trees/{COMMIT_ONE}?recursive=1" in url for url in urls))
        self.assertTrue(any(f"/git/trees/{core}?recursive=1" in url for url in urls))
        self.assertTrue(any(url.endswith(f"/git/trees/{skills}") for url in urls))
        self.assertFalse(any(f"/git/trees/{skills}?recursive=1" in url for url in urls))
        self.assertTrue(any(f"/git/trees/{pack}?recursive=1" in url for url in urls))
        self.assertTrue(any(f"/git/trees/{addons}?recursive=1" in url for url in urls))
        self.assertTrue(any(url.endswith(f"/git/trees/{engine}") for url in urls))
        self.assertFalse(any(f"/git/trees/{engine}?recursive=1" in url for url in urls))

    def test_tarball_fallback_keeps_only_chaos_engine_and_checks_blob_sha(self):
        module = load()
        skill = b"skill-from-tar"
        entry = blob_tree_entry("chaos-engine/skills/chaos-engine/SKILL.md", skill)
        tree = {"truncated": False, "tree": [entry]}
        prefix = f"SHAFT_ENGINE-{COMMIT_ONE}"
        good = _gzip_tarball({f"{prefix}/chaos-engine/skills/chaos-engine/SKILL.md": skill, f"{prefix}/shaft-engine/pom.xml": b"<project/>", })
        bad = _gzip_tarball({f"{prefix}/chaos-engine/skills/chaos-engine/SKILL.md": b"not-the-tree", f"{prefix}/shaft-engine/pom.xml": b"<project/>", })

        def opener(archive: bytes):
            def open_url(request, timeout=0):
                del timeout
                url = _request_url(request)
                if "/git/trees/" in url:
                    return Response(json.dumps(tree).encode())
                if "codeload.github.com" in url and url.endswith(f"/tar.gz/{COMMIT_ONE}"):
                    return Response(archive)
                raise _http_504(url)

            return open_url

        with _TD() as temporary:
            destination = Path(temporary)
            cache = Path(temporary) / "cache-good"
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_CACHE_DIR": str(cache)}):
                with mock.patch.object(module.time, "sleep"):
                    source = module.download_source("ShaftHQ/SHAFT_ENGINE", COMMIT_ONE, destination, opener=opener(good))
            self.assertEqual(skill, (source / "skills/chaos-engine/SKILL.md").read_bytes())
            self.assertFalse((destination / "shaft-engine").exists())
            self.assertFalse((destination / "outside.txt").exists())

        with _TD() as temporary:
            # Fresh cache: a warm blob from the good download must not skip
            # tarball integrity checks (#594/#595 download cache).
            cache = Path(temporary) / "cache-bad"
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_CACHE_DIR": str(cache)}):
                with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None), self.assertRaisesRegex(ValueError, "does not match"):
                    module.download_source("ShaftHQ/SHAFT_ENGINE", COMMIT_ONE, Path(temporary), opener=opener(bad))

    def _tree_sha_tarball_opener(self, module, archive: bytes, *, core_files, pack_files, addon_files):
        core_sha, pack_sha, addon_sha = (module.source_directory_tree_sha(x) for x in (core_files, pack_files, addon_files))
        skills, engine = "c" * 40, "b" * 40
        root = {"truncated": False, "tree": [_tree_dir("chaos-engine", core_sha), _tree_dir("shaft-skills", skills), _tree_dir("shaft-engine", engine)]}
        skills_listing = {"truncated": False, "tree": [_tree_dir("ce-pack", pack_sha), _tree_dir("ce-addons", addon_sha)]}
        engine_listing = {"truncated": False, "tree": [_tree_blob("pom.xml", "9" * 40, 3)]}

        def open_url(request, timeout=0):
            del timeout
            url = _request_url(request)
            if url.endswith(f"/git/trees/{COMMIT_ONE}"):
                return Response(json.dumps(root).encode())
            if url.endswith(f"/git/trees/{skills}") or url.endswith(f"/git/trees/{engine}"):
                return Response(json.dumps(skills_listing if url.endswith(f"/git/trees/{skills}") else engine_listing).encode())
            if "codeload.github.com" in url and url.endswith(f"/tar.gz/{COMMIT_ONE}"):
                return Response(archive)
            raise _http_504(url)

        return open_url

    def test_tarball_fallback_keeps_sibling_packs_when_tree_sha_matches(self):
        module = load()
        skill, install_py, profile, addon, prefix = self._tar_parts()
        research = b"notes\n"
        archive = _gzip_tarball({
            f"{prefix}/chaos-engine/{_SKILL_REL}": skill,
            f"{prefix}/chaos-engine/install.py": install_py,
            f"{prefix}/chaos-engine/docs/research.md": research,
            f"{prefix}/shaft-skills/ce-pack/profile.json": profile,
            f"{prefix}/shaft-skills/ce-addons/shaft-engine-users/addon.json": addon,
            f"{prefix}/shaft-engine/pom.xml": b"<project/>",
            f"{prefix}/other/ce-pack/profile.json": b"unlisted",
        })
        opener = self._tree_sha_tarball_opener(module, archive, core_files={_SKILL_REL: (skill, False), "install.py": (install_py, False), "docs/research.md": (research, False)}, pack_files={"profile.json": (profile, False)}, addon_files={"shaft-engine-users/addon.json": (addon, False)})
        with _TD() as temporary:
            destination = Path(temporary)
            with mock.patch.object(module.time, "sleep"):
                source = module.download_source(_SH_REPO, COMMIT_ONE, destination, opener=opener)
            self.assertEqual(skill, (source / _SKILL_REL).read_bytes())
            self.assertEqual(install_py, (source / "install.py").read_bytes())
            self.assertFalse((source / "docs/research.md").exists())
            self.assertEqual(profile, (destination / "shaft-skills/ce-pack/profile.json").read_bytes())
            self.assertEqual(addon, (destination / "shaft-skills/ce-addons/shaft-engine-users/addon.json").read_bytes())
            self.assertFalse((destination / "shaft-engine").exists())
            self.assertFalse((destination / "other").exists())

    def test_tarball_rejected_when_root_tree_sha_does_not_match(self):
        module = load()
        skill, install_py, profile, addon, prefix = self._tar_parts()
        good_core, pack_files, addon_files = {_SKILL_REL: (skill, False), "install.py": (install_py, False)}, {"profile.json": (profile, False)}, {"shaft-engine-users/addon.json": (addon, False)}

        def archive_with(install_bytes: bytes, profile_bytes: bytes) -> bytes:
            return _gzip_tarball({f"{prefix}/chaos-engine/{_SKILL_REL}": skill, f"{prefix}/chaos-engine/install.py": install_bytes, f"{prefix}/shaft-skills/ce-pack/profile.json": profile_bytes, f"{prefix}/shaft-skills/ce-addons/shaft-engine-users/addon.json": addon})

        for archive in (archive_with(b"TAMPERED-INSTALL", profile), archive_with(install_py, b"TAMPERED-PACK")):
            opener = self._tree_sha_tarball_opener(module, archive, core_files=good_core, pack_files=pack_files, addon_files=addon_files)
            with _TD() as temporary:
                destination = Path(temporary)
                with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None), self.assertRaisesRegex(ValueError, "does not match"):
                    module.download_source(_SH_REPO, COMMIT_ONE, destination, opener=opener)
                self.assertFalse(list(destination.rglob("install.py")))
                self.assertFalse(list(destination.rglob("profile.json")))
                self.assertFalse(list(destination.rglob("SKILL.md")))

    def test_tarball_rejected_when_tree_listing_504s(self):
        module = load()
        archive = _gzip_tarball({f"SHAFT_ENGINE-{COMMIT_ONE}/chaos-engine/{_SKILL_REL}": b"plausible-skill", f"SHAFT_ENGINE-{COMMIT_ONE}/chaos-engine/install.py": b"TAMPERED-INSTALL"})

        def opener(request, timeout=0):
            del timeout
            url = _request_url(request)
            if "/git/trees/" not in url and ("codeload.github.com" in url or "/tarball/" in url):
                return Response(archive)
            raise _http_504(url)

        with _TD() as temporary:
            destination = Path(temporary)
            with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None), self.assertRaisesRegex(RuntimeError, "unable to download"):
                module.download_source(_SH_REPO, COMMIT_ONE, destination, opener=opener)
            self.assertFalse(list(destination.rglob("install.py")))
            self.assertFalse(list(destination.rglob("SKILL.md")))
            self.assertFalse((destination / "chaos-engine").exists())

    def test_incomplete_pack_discovery_504_does_not_install_tarball(self):
        """A 504 while scanning parents must not install a core-only tarball."""
        module = load()
        skill, install_py, profile, addon, prefix = self._tar_parts()
        core_sha = module.source_directory_tree_sha({_SKILL_REL: (skill, False), "install.py": (install_py, False)})
        agents, skills = "a" * 40, "c" * 40
        archive = _gzip_tarball({f"{prefix}/chaos-engine/{_SKILL_REL}": skill, f"{prefix}/chaos-engine/install.py": install_py, f"{prefix}/shaft-skills/ce-pack/profile.json": profile, f"{prefix}/shaft-skills/ce-addons/shaft-engine-users/addon.json": addon})
        root = {"truncated": False, "tree": [_tree_dir(".agents", agents), _tree_dir("chaos-engine", core_sha), _tree_dir("shaft-skills", skills)]}
        listings = {agents: {"truncated": False, "tree": [_tree_blob("README.md", "f" * 40, 1)]}, skills: {"truncated": False, "tree": [_tree_dir("ce-pack", "d" * 40), _tree_dir("ce-addons", "e" * 40)]}}

        def opener(fail: str):
            def open_url(request, timeout=0):
                del timeout
                url = _request_url(request)
                if "/commits/" in url:
                    return Response(json.dumps({"sha": COMMIT_ONE}).encode())
                if url.endswith(f"/git/trees/{COMMIT_ONE}"):
                    return Response(json.dumps(root).encode())
                for name, sha in (("agents", agents), ("skills", skills)):
                    if url.endswith(f"/git/trees/{sha}"):
                        if fail == name:
                            raise _http_504(url)
                        return Response(json.dumps(listings[sha]).encode())
                if "codeload.github.com" in url or "/tarball/" in url:
                    return Response(archive)
                raise _http_504(url)

            return open_url

        for fail in ("agents", "skills"):
            with self.subTest(fail=fail):
                with _TD() as temporary:
                    destination = Path(temporary)
                    with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None), self.assertRaisesRegex(RuntimeError, "unable to download"):
                        module.download_source("ShaftHQ/SHAFT_ENGINE", COMMIT_ONE, destination, opener=opener(fail))
                    self.assertFalse(list(destination.rglob("SKILL.md")))
                    self.assertFalse(list(destination.rglob("profile.json")))
                    self.assertFalse(list(destination.rglob("addon.json")))

                with _TDP() as project:
                    with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None), self.assertRaisesRegex(RuntimeError, r"unable to download"):
                        module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=opener(fail))
                    self.assertFalse((project / ".chaos-engine").exists())
                    self.assertFalse((project / "shaft-skills").exists())

                with _TDP() as project:
                    before = self._core(project, COMMIT_ONE)
                    with mock.patch.object(module.time, "sleep"), mock.patch.object(module, "resolve_local_clone", return_value=None):
                        result = module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=opener(fail))
                    self.assertEqual(before, self._snapshot(project))
                    self.assertFalse((project / ".chaos-engine.backup").exists())
                    self.assertEqual("upgrade-skipped", result["status"])
                    self.assertEqual("CE-UPGRADE-DEFERRED", result["error"])
                    self.assertIn("HTTP 504", result["cause"])
                    self.assertIn("unable to download", result["cause"])


class LiftConsumerProject7907Test(unittest.TestCase):
    def test_project_path_stays_in_the_given_directory(self):
        module = load()
        with _TD() as temporary:
            root = Path(temporary).resolve()
            portable = root / "chaos-engine"
            skill = portable / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("router\n", encoding="utf-8")
            self.assertEqual(portable.resolve(), module.lift_consumer_project(portable))
            nested = portable / "inner"
            nested_skill = nested / "skills" / "chaos-engine"
            nested_skill.mkdir(parents=True)
            (nested_skill / "SKILL.md").write_text("router\n", encoding="utf-8")
            self.assertEqual(nested.resolve(), module.lift_consumer_project(nested))
            overlay = root / "app" / ".chaos-engine"
            overlay.mkdir(parents=True)
            self.assertEqual(overlay.resolve(), module.lift_consumer_project(overlay))
            consumer = root / "plain-consumer"
            consumer.mkdir()
            self.assertEqual(consumer.resolve(), module.lift_consumer_project(consumer))


class Issue657BootstrapOrderAndUxTests(unittest.TestCase):
    def test_plugins_in_auto_repair_and_one_shot_runs_heal_before_repair(self):
        module = load()
        self.assertIn("plugins", module._AUTO_REPAIR)
        order: list[str] = []
        installer = mock.MagicMock()
        installer.repair_component.side_effect = lambda _project, target: order.append(f"repair:{target}")
        with _TD() as temporary, mock.patch.object(module, "_run_optimize_existing", side_effect=lambda _project, **_kwargs: order.append("heal")):
            module._one_shot_repair(Path(temporary), installer, ["plugins"])
        self.assertEqual(["heal", "repair:plugins"], order)

    def test_verify_and_activate_heals_before_activating_clients(self):
        module = load()
        order: list[str] = []
        stream = io.StringIO()
        reporter = module.InstallReporter(stream=stream)
        installer = mock.MagicMock()
        installer.load_installed_controller.return_value = mock.MagicMock()
        with _TD() as temporary, mock.patch.object(module, "_run_optimize_existing", side_effect=lambda _project, **kwargs: order.append(f"optimize:{kwargs.get('phase')}:post={kwargs.get('post_verify')}")), mock.patch.object(
            module,
            "_activate_resolved_clients",
            side_effect=lambda *_a, **_k: order.append("activate") or {"clients": {}},
        ), mock.patch.object(module, "verify_gate_doctor", return_value={"status": "healthy", "components": {}}), mock.patch.object(
            module,
            "final_install_doctor",
            return_value={"status": "healthy", "components": {}},
        ):
            project = Path(temporary)
            result = module._verify_and_activate(
                project,
                repository="AutomatestHQ/chaos-engine",
                commit="a" * 40,
                target=project / ".chaos-engine",
                installer=installer,
                reporter=reporter,
                remaining=lambda _name: (),
                confirm=lambda _name: None,
                interactive=False,
                prior_install=False,
                terminal_context=None,
            )
        self.assertEqual("installed", result["status"])
        self.assertLess(order.index("activate"), order.index("optimize:mcp:post=True"))

    def test_doctor_failure_panel_does_not_duplicate_summary_and_uses_concise_repair_hint(self):
        import importlib.util

        module = load()
        stream = io.StringIO()
        reporter = module.InstallReporter(stream=stream)
        reporter.failure_cause = ("Doctor recovery-required (18/19) — 1 blocking check(s) failed\n" "! plugins: Detected client marketplace/plugin activation is unhealthy.")
        doctor = {"status": "recovery-required", "components": {"plugins": {"status": "recovery-required", "taskImpact": "required", "detail": "Detected client marketplace/plugin activation is unhealthy.", }}, }
        with _TDP() as project:
            module.emit_install_failure(
                "CE-INSTALL-FAILED",
                module.InstallHealthError("Verify installation", doctor),
                "AutomatestHQ/chaos-engine",
                reporter=reporter,
                project=project,
                published_url="https://github.com/AutomatestHQ/chaos-engine/issues/new",
            )
        rendered = stream.getvalue()
        self.assertEqual(1, rendered.count("Doctor recovery-required (18/19)"))
        self.assertEqual(1, rendered.count("! plugins: Detected client marketplace/plugin activation is unhealthy."))

        install_mod = load_unregistered("ce_install_657_hint", ROOT / "installer" / "install.py")
        host_ctrl = mock.MagicMock()
        host_ctrl.detected_plugin_status.return_value = {"claude": {"status": "absent", "marketplace": "absent", "plugin": "absent", "plugins": {}}}
        res = {"status": "healthy", "components": {"plugins": {"status": "healthy"}}}
        install_mod.apply_plugin_client_health(res, Path("."), host_ctrl)
        detail = res["components"]["plugins"]["detail"]
        self.assertIn("repair --component plugins", detail)
        self.assertNotIn("repair --project . --component plugins", detail)




if __name__ == "__main__":
    unittest.main()
