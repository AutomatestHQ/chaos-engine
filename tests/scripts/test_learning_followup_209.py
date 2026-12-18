"""Issue #209: wrapper fetch fallback, nested-link backup guard, non-UTF-8 pointer report, doc alignment."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
import sys
if str(ROOT / 'harness') not in sys.path:
    sys.path.insert(0, str(ROOT / 'harness'))
from runtime.repo_layout import execution_workflows_corpus, ensure_import_path, packs_root, references_root  # noqa: E402
ensure_import_path(ROOT)


def _load_module(name: str, relative: str):
    candidate = Path(relative)
    path = candidate if candidate.is_absolute() else ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


INSTALL = _load_module("chaos_engine_install_209", "install.py")
JAVA_INSTALLER = _load_module("chaos_engine_java_installer_209", str(packs_root(ROOT) / "java/installer.py"))


def _healthy_overlay(project: Path) -> None:
    target = project / ".chaos-engine"
    target.mkdir()
    manifest = {"schemaVersion": INSTALL.SCHEMA_VERSION, "distribution": {"id": "portable", "policySha256": "0" * 64}, "source": {"commit": "a" * 40, "kind": "local"}, "files": {}, "hostToken": "b" * 64, }
    (target / INSTALL.MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")


class MavenWrapperFetchFallback209Test(unittest.TestCase):
    def _make_jdk(self, root: Path) -> Path:
        java_home = root / "jdk"
        bin_dir = java_home / "bin"
        bin_dir.mkdir(parents=True)
        java_name = "java.exe" if os.name == "nt" else "java"
        javac_name = "javac.exe" if os.name == "nt" else "javac"
        java = bin_dir / java_name
        javac = bin_dir / javac_name
        java.write_text("#!/bin/sh\n", encoding="utf-8")
        javac.write_text("#!/bin/sh\n", encoding="utf-8")
        java.chmod(0o755)
        javac.chmod(0o755)
        return java

    def _make_managed_mvn(self, root: Path) -> Path:
        mvn = root / "managed-maven" / "bin" / ("mvn.cmd" if os.name == "nt" else "mvn")
        mvn.parent.mkdir(parents=True, exist_ok=True)
        mvn.write_text("#!/bin/sh\n", encoding="utf-8")
        mvn.chmod(0o755)
        return mvn

    def _run_build(
        self,
        root: Path,
        *,
        wrapper_error: subprocess.CalledProcessError | None = None,
        managed_error: subprocess.CalledProcessError | None = None,
        include_wrapper: bool = True,
        managed_return: Path | None = None,
        module=INSTALL,
        trace: dict[str, list] | None = None,
    ):
        java = self._make_jdk(root)
        git = root / "git"
        git.write_text("#!/bin/sh\n", encoding="utf-8")
        git.chmod(0o755)
        cache = root / "cache"
        published: list[Path] = []
        build_clis: list[str] = []
        managed_calls: list[dict[str, object]] = []
        if trace is not None:
            trace["build_clis"] = build_clis
            trace["managed_calls"] = managed_calls
            trace["published"] = published
        wrapper_name = "mvnw.cmd" if os.name == "nt" else "mvnw"

        def ensure_managed_maven(spec, *, opener=None, reporter=None, confirmer=None):
            managed_calls.append({"spec": spec, "opener": opener, "reporter": reporter, "confirmer": confirmer})
            return managed_return

        hosts = SimpleNamespace(
            maven_tools_cache_root=lambda: cache,
            MAVEN_TOOLS_MCP_RECEIPT="install-receipt.json",
            publish_maven_tools_cache=lambda staging: published.append(staging),
            java_major=lambda _path: 25,
            java_compiler_present=lambda _path: True,
            ensure_managed_temurin_jdk=lambda *_a, **_k: None,
            ensure_managed_maven=ensure_managed_maven,
        )

        def runner(command, **kwargs):
            if "clone" in command:
                source = Path(command[-1])
                source.mkdir(parents=True, exist_ok=True)
                if include_wrapper:
                    wrapper = source / wrapper_name
                    wrapper.write_text("#!/bin/sh\n", encoding="utf-8")
                    wrapper.chmod(0o755)
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if "rev-parse" in command:
                return SimpleNamespace(returncode=0, stdout=("a" * 40) + "\n", stderr="")
            if "package" in command:
                cli_name = Path(command[0]).name
                build_clis.append(cli_name)
                if cli_name.casefold() in {"mvnw", "mvnw.cmd"} and wrapper_error is not None:
                    raise wrapper_error
                if cli_name.casefold() not in {"mvnw", "mvnw.cmd"} and managed_error is not None:
                    raise managed_error
                built = Path(kwargs["cwd"]) / "target" / "maven-tools-mcp-3.2.0.jar"
                built.parent.mkdir(parents=True, exist_ok=True)
                built.write_bytes(b"jar-bytes")
                return SimpleNamespace(returncode=0, stdout="BUILD SUCCESS\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        spec = {"dependencies": {"java": {"minimumVersion": "25.0.0"}}}
        opener = object()
        reporter = SimpleNamespace(start=lambda *_a, **_k: None, detail=lambda *_a, **_k: None)
        confirmer = lambda *_a, **_k: None

        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(module.shutil, "which", side_effect=lambda name: str(git) if name == "git" else None):
            module._build_and_publish_maven_tools(hosts, runner, java, "3.2.0", "v3.2.0", confirmer=confirmer, reporter=reporter, specification=spec, opener=opener)
        return build_clis, managed_calls, published, spec, opener, reporter, confirmer

    def test_wrapper_fetch_failure_falls_back_to_managed_maven_and_publishes(self):
        unscoped = (("failed_to_fetch", "Failed to fetch https://repo.maven.apache.org/maven2/...\n", ""), ("wget_error", "wget: unable to resolve host address 'repo.maven.apache.org'\n", ""))
        for label, stderr, stdout in unscoped:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                managed_mvn = self._make_managed_mvn(root)
                combined = (stderr + "\n" + stdout).strip()
                self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(combined))
                self.assertFalse(INSTALL._is_maven_wrapper_fetch_failure(combined))
                trace: dict[str, list] = {}
                error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output=stdout, stderr=stderr)
                with self.assertRaises(subprocess.CalledProcessError):
                    self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL, trace=trace)
                self.assertEqual([], trace["managed_calls"])
                self.assertEqual(1, len(trace["build_clis"]))
        cases = (
            ("curl_error", "curl: (22) The requested URL returned error: 503 " "https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.10.0/" "apache-maven-3.10.0-bin.zip\n", ""),
            ("maven_wrapper_fetch", "", "Error: maven-wrapper fetch failed (HTTP 404)\n"),
        )
        for label, stderr, stdout in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                managed_mvn = self._make_managed_mvn(root)
                error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output=stdout, stderr=stderr)
                build_clis, managed_calls, published, spec, opener, reporter, confirmer = self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL)
                expected_wrapper = "mvnw.cmd" if os.name == "nt" else "mvnw"
                expected_mvn = "mvn.cmd" if os.name == "nt" else "mvn"
                self.assertEqual([expected_wrapper, expected_mvn], build_clis)
                self.assertEqual(1, len(managed_calls))
                self.assertIs(spec, managed_calls[0]["spec"])
                self.assertIs(opener, managed_calls[0]["opener"])
                self.assertIs(reporter, managed_calls[0]["reporter"])
                self.assertIs(confirmer, managed_calls[0]["confirmer"])
                self.assertEqual(1, len(published))

    def test_non_fetch_compile_failure_still_raises_without_fallback(self):
        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            trace: dict[str, list] = {}
            error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output="[ERROR] COMPILATION ERROR :\nFoo.java:[10,5] cannot find symbol\n", stderr="")
            with self.assertRaises(subprocess.CalledProcessError):
                self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL, trace=trace)
            self.assertEqual([], trace["managed_calls"])
            self.assertEqual(1, len(trace["build_clis"]))

    def test_java_home_failure_still_raises_value_error_without_fallback(self):
        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            trace: dict[str, list] = {}
            error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output="", stderr="The JAVA_HOME environment variable is not defined correctly\n")
            with self.assertRaisesRegex(ValueError, "JAVA_HOME="):
                self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL, trace=trace)
            self.assertEqual([], trace["managed_calls"])
            self.assertEqual(1, len(trace["build_clis"]))

    def test_fallback_runs_only_once_when_managed_maven_also_fails(self):
        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            trace: dict[str, list] = {}
            wrapper_error = subprocess.CalledProcessError(1, ["mvnw"], output="", stderr="mvnw: Failed to fetch https://example.invalid/maven-wrapper.jar\n")
            managed_error = subprocess.CalledProcessError(1, ["mvn"], output="", stderr="Failed to fetch artifact from mirror\n")
            with self.assertRaises(subprocess.CalledProcessError):
                self._run_build(root, wrapper_error=wrapper_error, managed_error=managed_error, managed_return=managed_mvn, module=INSTALL, trace=trace)
            expected_wrapper = "mvnw.cmd" if os.name == "nt" else "mvnw"
            expected_mvn = "mvn.cmd" if os.name == "nt" else "mvn"
            self.assertEqual([expected_wrapper, expected_mvn], trace["build_clis"])
            self.assertEqual(1, len(trace["managed_calls"]))

    def test_mvnw_cmd_wrapper_is_recognized_for_fetch_fallback(self):
        self.assertTrue(JAVA_INSTALLER._is_maven_wrapper_cli(Path("/src/mvnw")))
        self.assertTrue(JAVA_INSTALLER._is_maven_wrapper_cli(Path("/src/mvnw.cmd")))
        self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_cli(Path("/managed/bin/mvn")))
        self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_cli(Path("/managed/bin/mvn.cmd")))

    def test_wrapper_fetch_failure_with_unavailable_managed_maven_reraises(self):
        with _TD() as temporary:
            root = Path(temporary)
            trace: dict[str, list] = {}
            wrapper_error = subprocess.CalledProcessError(1, ["mvnw"], output="", stderr="mvnw: curl: (6) Could not resolve host while fetching maven-wrapper.jar\n")
            with self.assertRaises(subprocess.CalledProcessError):
                self._run_build(root, wrapper_error=wrapper_error, managed_return=None, module=INSTALL, trace=trace)
            self.assertEqual(1, len(trace["managed_calls"]))
            self.assertEqual(1, len(trace["build_clis"]))

    def test_maven_wrapper_main_class_not_found_falls_back(self):
        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output="", stderr=("Error: Could not find or load main class " "org.apache.maven.wrapper.MavenWrapperMain\n"))
            build_clis, managed_calls, published, *_rest = self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL)
            expected_wrapper = "mvnw.cmd" if os.name == "nt" else "mvnw"
            expected_mvn = "mvn.cmd" if os.name == "nt" else "mvn"
            self.assertEqual([expected_wrapper, expected_mvn], build_clis)
            self.assertEqual(1, len(managed_calls))
            self.assertEqual(1, len(published))

    def test_missing_maven_wrapper_jar_falls_back(self):
        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output="Can't find .mvn/wrapper/maven-wrapper.jar\n", stderr="")
            build_clis, managed_calls, published, *_rest = self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL)
            expected_wrapper = "mvnw.cmd" if os.name == "nt" else "mvnw"
            expected_mvn = "mvn.cmd" if os.name == "nt" else "mvn"
            self.assertEqual([expected_wrapper, expected_mvn], build_clis)
            self.assertEqual(1, len(managed_calls))
            self.assertEqual(1, len(published))

    def test_compile_error_mentioning_maven_wrapper_does_not_fall_back(self):
        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            trace: dict[str, list] = {}
            error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output=("[ERROR] COMPILATION ERROR :\n" "[ERROR] /src/main/java/maven-wrapper/Foo.java:[10,5] cannot find symbol\n"), stderr="")
            with self.assertRaises(subprocess.CalledProcessError):
                self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL, trace=trace)
            self.assertEqual([], trace["managed_calls"])
            self.assertEqual(1, len(trace["build_clis"]))

    def test_review3_cross_line_maven_wrapper_jar_does_not_fall_back(self):
        cases = (
            (
                "download_line",
                "Downloading https://repo.maven.apache.org/maven2/org/apache/maven/wrapper/maven-wrapper/3.2.0/maven-wrapper.jar\n"
                "[ERROR] COMPILATION ERROR :\n"
                "[ERROR] /src/main/java/Foo.java:[10,5] cannot find symbol\n",
            ),
            ("classpath_line", "[DEBUG] classpath: /repo/.mvn/wrapper/maven-wrapper.jar:/opt/java/lib.jar\n" "[ERROR] /src/main/java/Foo.java:[10,5] cannot find symbol\n"),
            ("jar_then_missing", "Using .mvn/wrapper/maven-wrapper.jar\n" "[ERROR] missing symbol Foo\n"),
        )
        for label, output in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                managed_mvn = self._make_managed_mvn(root)
                trace: dict[str, list] = {}
                self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(output))
                error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output=output, stderr="")
                with self.assertRaises(subprocess.CalledProcessError):
                    self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL, trace=trace)
                self.assertEqual([], trace["managed_calls"])
                self.assertEqual(1, len(trace["build_clis"]))

    def test_review3_real_wrapper_fetch_failures_still_fall_back(self):
        cases = (("same_line_missing_jar", "Can't find .mvn/wrapper/maven-wrapper.jar\n", ""), ("maven_wrapper_main", "", "Error: Could not find or load main class org.apache.maven.wrapper.MavenWrapperMain\n"), )
        unscoped = (("failed_to_fetch", "", "Failed to fetch https://repo.maven.apache.org/maven2/...\n"), ("wget", "wget: unable to resolve host address 'repo.maven.apache.org'\n", ""))
        for label, stdout, stderr in unscoped:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                managed_mvn = self._make_managed_mvn(root)
                combined = (stderr + "\n" + stdout).strip()
                self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(combined))
                self.assertFalse(INSTALL._is_maven_wrapper_fetch_failure(combined))
                trace: dict[str, list] = {}
                error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output=stdout, stderr=stderr)
                with self.assertRaises(subprocess.CalledProcessError):
                    self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL, trace=trace)
                self.assertEqual([], trace["managed_calls"])
                self.assertEqual(1, len(trace["build_clis"]))
        for label, stdout, stderr in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                managed_mvn = self._make_managed_mvn(root)
                combined = (stderr + "\n" + stdout).strip()
                self.assertTrue(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(combined))
                error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output=stdout, stderr=stderr)
                build_clis, managed_calls, published, *_rest = self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL)
                expected_wrapper = "mvnw.cmd" if os.name == "nt" else "mvnw"
                expected_mvn = "mvn.cmd" if os.name == "nt" else "mvn"
                self.assertEqual([expected_wrapper, expected_mvn], build_clis)
                self.assertEqual(1, len(managed_calls))
                self.assertEqual(1, len(published))

    def test_issue_213_wrapper_fetch_markers_are_line_scoped(self):
        """#213: bootstrap lines only, and ``error`` does not match ``error-prone``."""
        negatives = (
            (
                "error_prone_download_and_compile",
                "[INFO] Downloading from central: https://repo.maven.apache.org/maven2/"
                "com/google/errorprone/error-prone-annotations/2.28.0/"
                "error-prone-annotations-2.28.0.jar\n"
                "[ERROR] COMPILATION ERROR\n",
            ),
            ("error_prone_on_wrapper_download_line", "[INFO] Downloading from central: https://repo.maven.apache.org/maven2/" "org/apache/maven/wrapper/maven-wrapper/3.2.0/" "error-prone-annotations-2.28.0.jar\n"),
            ("unrelated_curl", "Running an unrelated build plugin test\ncurl: command failed\n"),
            ("ordinary_artifact_download", "Failed to download artifact com.example:foo:1.0\n"),
            ("bare_curl_503", "curl: (22) The requested URL returned error: 503\n"),
            ("cross_line_wrapper_jar", "Downloading https://repo.maven.apache.org/maven2/org/apache/maven/wrapper/" "maven-wrapper/3.2.0/maven-wrapper.jar\n" "[ERROR] cannot find symbol\n"),
        )
        positives = (
            ("wget_apache_maven_zip", "wget: Failed to fetch https://repo.maven.apache.org/maven2/org/apache/maven/" "apache-maven/3.10.0/apache-maven-3.10.0-bin.zip\n"),
            ("curl_503_fetching_apache_maven", "curl: (22) The requested URL returned error: 503 " "https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.10.0/" "apache-maven-3.10.0-bin.zip\n"),
            ("curl_503_fetching_maven_wrapper", "curl: (22) The requested URL returned error: 503 " "https://repo.maven.apache.org/maven2/org/apache/maven/wrapper/maven-wrapper/" "3.2.0/maven-wrapper-3.2.0.jar\n"),
            ("mvnw_failed_to_fetch", "mvnw: Failed to fetch https://repo.maven.apache.org/maven2/org/apache/maven/" "wrapper/maven-wrapper/3.2.0/maven-wrapper.jar\n"),
            ("maven_wrapper_main", "Error: Could not find or load main class " "org.apache.maven.wrapper.MavenWrapperMain\n"),
            ("missing_wrapper_jar", "Can't find .mvn/wrapper/maven-wrapper.jar\n"),
            ("wrapper_download_error", "Error: maven-wrapper download failed (HTTP 503)\n"),
        )
        for label, output in negatives:
            with self.subTest(case=label):
                self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(output))
                self.assertFalse(INSTALL._is_maven_wrapper_fetch_failure(output))
        for label, output in positives:
            with self.subTest(case=label):
                self.assertTrue(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(output))
                self.assertTrue(INSTALL._is_maven_wrapper_fetch_failure(output))

        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            trace: dict[str, list] = {}
            ordinary = subprocess.CalledProcessError(
                1,
                ["mvnw", "-B", "clean", "package"],
                output=(
                    "[INFO] Downloading from central: https://repo.maven.apache.org/maven2/"
                    "com/google/errorprone/error-prone-annotations/2.28.0/"
                    "error-prone-annotations-2.28.0.jar\n"
                    "[ERROR] COMPILATION ERROR\n"
                    "curl: command failed\n"
                    "Failed to download artifact com.example:foo:1.0\n"
                    "Downloading https://repo.maven.apache.org/maven2/org/apache/maven/wrapper/"
                    "maven-wrapper/3.2.0/maven-wrapper.jar\n"
                    "[ERROR] cannot find symbol\n"
                ),
                stderr="",
            )
            with self.assertRaises(subprocess.CalledProcessError):
                self._run_build(root, wrapper_error=ordinary, managed_return=managed_mvn, module=INSTALL, trace=trace)
            self.assertEqual([], trace["managed_calls"])
            self.assertEqual(1, len(trace["build_clis"]))

        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            wget_error = subprocess.CalledProcessError(
                1,
                ["mvnw", "-B", "clean", "package"],
                output="",
                stderr=("wget: Failed to fetch https://repo.maven.apache.org/maven2/org/apache/maven/" "apache-maven/3.10.0/apache-maven-3.10.0-bin.zip\n"),
            )
            build_clis, managed_calls, published, *_rest = self._run_build(root, wrapper_error=wget_error, managed_return=managed_mvn, module=INSTALL)
            expected_wrapper = "mvnw.cmd" if os.name == "nt" else "mvnw"
            expected_mvn = "mvn.cmd" if os.name == "nt" else "mvn"
            self.assertEqual([expected_wrapper, expected_mvn], build_clis)
            self.assertEqual(1, len(managed_calls))
            self.assertEqual(1, len(published))

    def test_review1_could_not_download_is_wrapper_scoped(self):
        """``could not download`` is a bootstrap-line marker, not a global one.

        An ordinary artifact line does not fall back. ``mvnw:`` on the same
        line still does.
        """
        ordinary = "Could not download artifact com.example:foo:1.0\n"
        self.assertNotIn("could not download", JAVA_INSTALLER._MAVEN_WRAPPER_FETCH_MARKERS)
        self.assertIn("could not download", JAVA_INSTALLER._MAVEN_WRAPPER_SCOPED_FETCH_MARKERS)
        self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(ordinary))
        self.assertFalse(INSTALL._is_maven_wrapper_fetch_failure(ordinary))
        scoped_cases = ("mvnw: could not download https://example.invalid/maven-wrapper.jar\n", "Could not download https://repo.maven.apache.org/maven2/org/apache/maven/wrapper/maven-wrapper.jar\n")
        for output in scoped_cases:
            with self.subTest(output=output):
                self.assertTrue(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(output))
                self.assertTrue(INSTALL._is_maven_wrapper_fetch_failure(output))
        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            trace: dict[str, list] = {}
            error = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output=ordinary, stderr="")
            with self.assertRaises(subprocess.CalledProcessError):
                self._run_build(root, wrapper_error=error, managed_return=managed_mvn, module=INSTALL, trace=trace)
            self.assertEqual([], trace["managed_calls"])
            self.assertEqual(1, len(trace["build_clis"]))

    def test_review2_maven_central_hosts_are_not_wrapper_bootstrap(self):
        """Maven Central and archive.apache.org are ordinary dependency hosts.

        A failed Guava or other artifact download must not fall back. Wrapper
        tokens and ``MavenWrapperMain`` still do. Bare ``wget:`` does not.
        ``Failed to fetch`` does only on a wrapper-bootstrap line.
        """
        self.assertNotIn("repo.maven.apache.org", JAVA_INSTALLER._MAVEN_WRAPPER_BOOTSTRAP_CONTEXT)
        self.assertNotIn("archive.apache.org", JAVA_INSTALLER._MAVEN_WRAPPER_BOOTSTRAP_CONTEXT)
        self.assertEqual(("mvnw", "maven-wrapper", "apache-maven", "wrapper.properties"), JAVA_INSTALLER._MAVEN_WRAPPER_BOOTSTRAP_CONTEXT)
        self.assertEqual(JAVA_INSTALLER._MAVEN_WRAPPER_BOOTSTRAP_CONTEXT, INSTALL._MAVEN_WRAPPER_BOOTSTRAP_CONTEXT)
        negatives = (
            "curl: (22) The requested URL returned error: 404 "
            "https://repo.maven.apache.org/maven2/com/google/guava/guava/32.0.0/guava-32.0.0.jar\n",
            "Failed to download artifact com.example:foo:1.0 from "
            "https://repo.maven.apache.org/maven2/com/example/foo/1.0/foo-1.0.jar\n",
            "Could not download https://repo.maven.apache.org/maven2/com/example/foo/1.0/foo-1.0.jar\n",
            "curl: (22) The requested URL returned error: 404 https://archive.apache.org/dist/foo/foo.jar\n",
            "wget: unable to resolve host\n",
        )
        for output in negatives:
            with self.subTest(output=output):
                self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(output))
                self.assertFalse(INSTALL._is_maven_wrapper_fetch_failure(output))
        positives = (
            "mvnw: curl: (22) The requested URL returned error: 503\n",
            "curl: (22) failed while fetching maven-wrapper.jar\n",
            "Failed to download apache-maven distribution for the wrapper\n",
            "could not download wrapper.properties\n",
            "Error: Could not find or load main class org.apache.maven.wrapper.MavenWrapperMain\n",
            "Failed to fetch https://example.invalid/maven-wrapper.jar\n",
        )
        for output in positives:
            with self.subTest(output=output):
                self.assertTrue(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(output))
                self.assertTrue(INSTALL._is_maven_wrapper_fetch_failure(output))
        with _TD() as temporary:
            root = Path(temporary)
            managed_mvn = self._make_managed_mvn(root)
            trace: dict[str, list] = {}
            ordinary = subprocess.CalledProcessError(1, ["mvnw", "-B", "clean", "package"], output=negatives[0], stderr="")
            with self.assertRaises(subprocess.CalledProcessError):
                self._run_build(root, wrapper_error=ordinary, managed_return=managed_mvn, module=INSTALL, trace=trace)
            self.assertEqual([], trace["managed_calls"])
            self.assertEqual(1, len(trace["build_clis"]))

    def test_issue_217_context_fetch_markers_need_wrapper_lookback(self):
        """``wget:``, ``failed to fetch``, and ``cannot download`` are not global.

        They match when the same line, or one of the previous three lines,
        names the wrapper bootstrap. ``unable to download`` stays global.
        The ``error`` comment cites the ``\\berror\\b(?!-)`` lookahead.
        """
        for name in ("cannot download", "failed to fetch", "wget:"):
            self.assertNotIn(name, JAVA_INSTALLER._MAVEN_WRAPPER_FETCH_MARKERS)
            self.assertIn(name, JAVA_INSTALLER._MAVEN_WRAPPER_CONTEXT_FETCH_MARKERS)
            self.assertIn(name, INSTALL._MAVEN_WRAPPER_CONTEXT_FETCH_MARKERS)
        for name in ("unable to download", "invoke-webrequest", 'exception calling "downloadfile"'):
            self.assertIn(name, JAVA_INSTALLER._MAVEN_WRAPPER_FETCH_MARKERS)
            self.assertIn(name, INSTALL._MAVEN_WRAPPER_FETCH_MARKERS)
        doc = JAVA_INSTALLER._is_maven_wrapper_fetch_failure.__doc__ or ""
        install_doc = INSTALL._is_maven_wrapper_fetch_failure.__doc__ or ""
        self.assertIn(r"\berror\b(?!-)", doc)
        self.assertIn(r"\berror\b(?!-)", install_doc)
        self.assertIn("error-prone", doc)
        negatives = (
            "cannot download artifact com.example:foo:1.0\n",
            "wget: unable to resolve host\n",
            "Failed to fetch https://example.invalid/maven.zip\n",
            ("Downloading https://repo.maven.apache.org/maven2/org/apache/maven/wrapper/" "maven-wrapper/3.2.0/maven-wrapper.jar\n" "note\n" "note\n" "note\n" "wget: unable to resolve host\n"),
        )
        positives = (
            ("Downloading https://repo.maven.apache.org/maven2/org/apache/maven/wrapper/" "maven-wrapper/3.2.0/maven-wrapper.jar\n" "wget: unable to resolve host\n"),
            ("mvnw: starting wrapper bootstrap\n" "resolving distribution\n" "trying mirror\n" "cannot download https://example.invalid/dist.zip\n"),
            ("Downloading https://repo.maven.apache.org/maven2/org/apache/maven/wrapper/" "maven-wrapper/3.2.0/maven-wrapper.jar\n" "note\n" "note\n" "Failed to fetch https://example.invalid/dist.zip\n"),
            "Failed to fetch https://example.invalid/maven-wrapper.jar\n",
            "unable to download https://example.invalid/file.jar\n",
            "Invoke-WebRequest failed without a wrapper token\n",
            'Exception calling "DownloadFile" with no wrapper token\n',
        )
        for output in negatives:
            with self.subTest(output=output):
                self.assertFalse(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(output))
                self.assertFalse(INSTALL._is_maven_wrapper_fetch_failure(output))
        for output in positives:
            with self.subTest(output=output):
                self.assertTrue(JAVA_INSTALLER._is_maven_wrapper_fetch_failure(output))
                self.assertTrue(INSTALL._is_maven_wrapper_fetch_failure(output))


class LegacyMigrationSafety209Test(unittest.TestCase):
    def test_nested_symlink_blocks_backup_rmtree_and_records_summary(self):
        with _TD() as temporary:
            project = Path(temporary)
            _healthy_overlay(project)
            outside = project / "outside-keep"
            outside.mkdir()
            (outside / "important.txt").write_text("do-not-delete\n", encoding="utf-8")

            backup = project / ".chaos-engine.backup.old"
            nested = backup / "sub"
            nested.mkdir(parents=True)
            (backup / "keep-in-backup.txt").write_text("untouched\n", encoding="utf-8")
            (nested / "escape").symlink_to(outside, target_is_directory=True)

            summary = INSTALL.migrate_legacy_paths(project)

            self.assertTrue(backup.is_dir())
            self.assertEqual("untouched\n", (backup / "keep-in-backup.txt").read_text(encoding="utf-8"))
            self.assertEqual("do-not-delete\n", (outside / "important.txt").read_text(encoding="utf-8"))
            self.assertNotIn(".chaos-engine.backup.old", summary["backupsRemoved"])
            self.assertIn(".chaos-engine.backup.old", summary["backupsSkippedNestedLink"])

    def test_nested_reparse_junction_blocks_uninstall_backup_rmtree(self):
        with _TD() as temporary:
            project = Path(temporary)
            _healthy_overlay(project)
            backup = project / ".chaos-engine-uninstall-old-backup"
            junction = backup / "nested-junction"
            junction.mkdir(parents=True)
            (junction / "inside.txt").write_text("keep\n", encoding="utf-8")

            real_check = INSTALL.is_link_or_reparse

            def fake_reparse(path: Path) -> bool:
                if Path(path) == junction:
                    return True
                return real_check(path)

            with mock.patch.object(INSTALL, "is_link_or_reparse", side_effect=fake_reparse), \
                    mock.patch.object(INSTALL.shutil, "rmtree") as rmtree:
                summary = INSTALL.migrate_legacy_paths(project)

            rmtree.assert_not_called()
            self.assertTrue(backup.is_dir())
            self.assertEqual("keep\n", (junction / "inside.txt").read_text(encoding="utf-8"))
            self.assertEqual([], summary["backupsRemoved"])
            self.assertEqual([".chaos-engine-uninstall-old-backup"], summary["backupsSkippedNestedLink"])

    def test_utf16_pointer_file_is_recorded_in_summary_and_left_untouched(self):
        with _TD() as temporary:
            project = Path(temporary)
            _healthy_overlay(project)
            utf16_bytes = ("<!-- CHAOSENGINE:START -->\n" "Load chaos-engine/tool.py\n" "<!-- CHAOSENGINE:END -->\n").encode("utf-16")
            agents = project / "AGENTS.md"
            agents.write_bytes(utf16_bytes)

            utf16le_no_bom = ("<!-- CHAOSENGINE:START -->\n" "Load chaos-engine/tool.py\n" "<!-- CHAOSENGINE:END -->\n").encode("utf-16-le")
            claude = project / "CLAUDE.md"
            claude.write_bytes(utf16le_no_bom)

            gemini = project / "GEMINI.md"
            gemini.write_text("<!-- CHAOSENGINE:START -->\n" "Load chaos-engine/tool.py\n" "<!-- CHAOSENGINE:END -->\n", encoding="utf-8")

            summary = INSTALL.migrate_legacy_paths(project)

            self.assertEqual(utf16_bytes, agents.read_bytes())
            self.assertEqual(utf16le_no_bom, claude.read_bytes())
            self.assertIn(".chaos-engine/tool.py", gemini.read_text(encoding="utf-8"))
            self.assertEqual(["GEMINI.md"], summary["pointersRewritten"])
            self.assertEqual(["AGENTS.md", "CLAUDE.md"], summary["pointersSkippedNonUtf8"])
            for key in ("orphans", "palaceSidecars", "pointersRewritten", "backupsRemoved"):
                self.assertIn(key, summary)


class Followup209DocAlignmentTest(unittest.TestCase):
    def test_static_analysis_gate_never_arms_auto_merge(self):
        full = execution_workflows_corpus(ROOT)
        text = full.split("\n## Static-analysis ACTION_REQUIRED gate\n", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("--disable-auto", text)
        self.assertNotIn("already armed", text)
        self.assertIn("Never arm auto-merge", text)
        self.assertIn("gh pr merge --auto", text)

    def test_delivery_cycle_notes_truncated_pr_file_list_fails_closed(self):
        text = (references_root(ROOT) / "delivery-cycle.md").read_text(encoding="utf-8")
        sentence = next(line for line in text.splitlines() if "installer-contract" in line and "truncated" in line.casefold() and "fails closed" in line.casefold())
        self.assertIn("installer-contract", sentence)


if __name__ == "__main__":
    unittest.main()
