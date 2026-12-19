"""ChaosEngine one-liner wrappers derive source from the invocation URL (#5224)."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess  # nosec B404 - tests invoke local pwsh/bash on repo wrappers only.
import tempfile
import tokenize
import unittest
import unittest.mock as mock
from pathlib import Path
from urllib.parse import unquote, urlparse


import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from runtime.repo_layout import install_doc, installer_entry  # noqa: E402
POWERSHELL = ROOT / "install.ps1"
SHELL = ROOT / "install.sh"
RAW_URL = re.compile(r"https://raw\.githubusercontent\.com/" r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/" r"(.+?)/install\.(ps1|sh)\b", re.IGNORECASE, )
PLACEHOLDER = "owner/repository"
WINDOWS_ONE_LINER = ('irm "https://raw.githubusercontent.com/ShaftHQ/SHAFT_ENGINE/main/chaos-engine/install.ps1" | iex')
POSIX_ONE_LINER = ('curl -fsSL "https://raw.githubusercontent.com/ShaftHQ/SHAFT_ENGINE/main/chaos-engine/install.sh"' + ' | bash -s -- "https://raw.githubusercontent.com/ShaftHQ/SHAFT_ENGINE/main/chaos-engine/install.sh"')
USER_WINDOWS_COMMAND = ('irm "https://raw.githubusercontent.com/ShaftHQ/SHAFT_ENGINE/main/chaos-engine/install.ps1" | iex')
FORK_WINDOWS_COMMAND = ('irm "https://raw.githubusercontent.com/Other/SHAFT_ENGINE/main/chaos-engine/install.ps1" | iex')
ROOT_WINDOWS_COMMAND = ('irm "https://raw.githubusercontent.com/Example/chaos-engine/main/install.ps1" | iex')


def parse_raw_url(text: str) -> dict[str, str] | None:
    match = RAW_URL.search(text)
    if match is None:
        return None
    owner, repo, rest, script = match.groups()
    repository = f"{owner}/{repo}"
    if repository.casefold() == PLACEHOLDER:
        return None
    # Refs may contain '/'; the installer folder is chaos-engine/ or the root (#6495).
    if rest.endswith("/chaos-engine"):
        ref, prefix = rest.removesuffix("/chaos-engine"), "chaos-engine"
    else:
        ref, prefix = rest, ""
    bootstrap_path = ("bootstrap.py" if not prefix else f"{prefix}/bootstrap.py")
    folded = repository.casefold().encode()
    # Same digest install.sh / install.ps1 use for the nested forwarder.
    if (hashlib.sha256(folded).hexdigest() == "784908b613872582bc8185e13b6132a40ace924b406c1b60fa86c1d45eebd135" and prefix == "chaos-engine"):
        repository = "AutomatestHQ/chaos-engine"
        ref = "main"
        prefix = ""
        bootstrap_path = "bootstrap.py"
    return {"repository": repository, "ref": ref, "prefix": prefix, "script": f"install.{script}", "bootstrap_url": (f"https://raw.githubusercontent.com/{repository}/{ref}/{bootstrap_path}"), }


SLASH_REF_CASES = (
    ("https://raw.githubusercontent.com/Example/project/refs/heads/feature/x/chaos-engine/install.ps1", "refs/heads/feature/x", "chaos-engine", ),
    ("https://raw.githubusercontent.com/Example/project/feature/x/chaos-engine/install.sh", "feature/x", "chaos-engine", ),
    ("https://raw.githubusercontent.com/Example/project/main/chaos-engine/install.sh", "main", "chaos-engine", ),
    ("https://raw.githubusercontent.com/Example/chaos-engine/refs/heads/team/a/b/install.sh", "refs/heads/team/a/b", "", ),
    ("https://raw.githubusercontent.com/Example/chaos-engine/refs/tags/v1.2/install.ps1", "refs/tags/v1.2", "", ),
)


def _expected_resolution(url: str, ref: str, prefix: str) -> str:
    repository = "/".join(url.split("/")[3:5])
    bootstrap = f"{prefix}/bootstrap.py" if prefix else "bootstrap.py"
    return (f"{repository}|{ref}|{prefix}|" f"https://raw.githubusercontent.com/{repository}/{ref}/{bootstrap}")


class ChaosEngineInstallWrapperTest(unittest.TestCase):
    def test_python_grammar_extracts_nested_fork_and_root_urls(self):
        nested = parse_raw_url(USER_WINDOWS_COMMAND)
        self.assertEqual(
            {"repository": "AutomatestHQ/chaos-engine", "ref": "main", "prefix": "", "script": "install.ps1", "bootstrap_url": ("https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/" "main/bootstrap.py"), },
            nested,
        )
        self.assertEqual("Other/SHAFT_ENGINE", parse_raw_url(FORK_WINDOWS_COMMAND)["repository"], )
        root = parse_raw_url(ROOT_WINDOWS_COMMAND)
        self.assertEqual("Example/chaos-engine", root["repository"])
        self.assertEqual("", root["prefix"])
        self.assertEqual("https://raw.githubusercontent.com/Example/chaos-engine/main/bootstrap.py", root["bootstrap_url"], )
        self.assertIsNone(parse_raw_url('irm "https://raw.githubusercontent.com/owner/repository/main/' 'chaos-engine/install.ps1" | iex'))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_wrappers_contain_the_raw_url_grammar_and_reject_the_placeholder.

    def test_wrappers_prefer_invocation_url_over_placeholder_env(self):
        powershell = POWERSHELL.read_text(encoding="utf-8")
        shell = SHELL.read_text(encoding="utf-8")
        self.assertIn("CHAOS_ENGINE_REPOSITORY", powershell)
        self.assertIn("CHAOS_ENGINE_REPOSITORY", shell)
        self.assertRegex(powershell, r"ConvertFrom-ChaosEngineRawUrl")
        self.assertNotRegex(powershell, r"if \(\[string\]::IsNullOrWhiteSpace\(\$repository\)\) \{\s*" r'throw "Set CHAOS_ENGINE_REPOSITORY', )
        self.assertNotIn('fail "Set CHAOS_ENGINE_REPOSITORY to the upstream owner/repository', shell, )

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_documented_one_liners_put_owner_repository_in_the_url.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_wrapper_errors_name_exact_next_fix_without_embedding_source_identity.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_shaft_profile_keeps_the_real_url_without_an_env_preamble.

    def test_powershell_parser_matches_the_python_grammar_when_pwsh_exists(self):
        powershell = POWERSHELL.read_text(encoding="utf-8")
        self.assertIn("ConvertFrom-ChaosEngineRawUrl", powershell)
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is None:
            self.skipTest("pwsh is not on PATH")
        script = r"""
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. $args[0] -ParseOnly
$samples = @(
    'irm "https://raw.githubusercontent.com/ShaftHQ/SHAFT_ENGINE/main/chaos-engine/install.ps1" | iex',
    'irm "https://raw.githubusercontent.com/Other/SHAFT_ENGINE/main/chaos-engine/install.ps1" | iex',
    'irm "https://raw.githubusercontent.com/Example/chaos-engine/main/install.ps1" | iex',
    'irm "https://raw.githubusercontent.com/owner/repository/main/chaos-engine/install.ps1" | iex'
)
foreach ($sample in $samples) {
    $parsed = ConvertFrom-ChaosEngineRawUrl $sample
    if ($null -eq $parsed) {
        Write-Output 'NONE'
        continue
    }
    Write-Output ($parsed.Repository + '|' + $parsed.Ref + '|' + $parsed.Prefix + '|' + $parsed.BootstrapUrl)
}
"""
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as handle:
            handle.write(script)
            driver = handle.name
        try:
            completed = subprocess.run(  # nosec B603 - local pwsh plus the repo wrapper
                [pwsh, "-NoProfile", "-File", driver, str(POWERSHELL)],
                check=False,
                capture_output=True,
                text=True,
            )
        finally:
            Path(driver).unlink(missing_ok=True)
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
        self.assertEqual(
            [
                "AutomatestHQ/chaos-engine|main||"
                + "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/bootstrap.py",
                "Other/SHAFT_ENGINE|main|chaos-engine|"
                + "https://raw.githubusercontent.com/Other/SHAFT_ENGINE/main/chaos-engine/bootstrap.py",
                "Example/chaos-engine|main||"
                + "https://raw.githubusercontent.com/Example/chaos-engine/main/bootstrap.py",
                "NONE",
            ],
            lines,
        )

    def test_powershell_resolver_prefers_invocation_url_over_placeholder_env(self):
        powershell = POWERSHELL.read_text(encoding="utf-8")
        self.assertIn("Resolve-ChaosEngineSource", powershell)
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is None:
            self.skipTest("pwsh is not on PATH")
        script = r"""
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. $args[0] -ParseOnly
$env:CHAOS_ENGINE_REPOSITORY = 'owner/repository'
$parsed = Resolve-ChaosEngineSource -Texts @(
    'irm "https://raw.githubusercontent.com/ShaftHQ/SHAFT_ENGINE/main/chaos-engine/install.ps1" | iex'
)
Write-Output ($parsed.Repository + '|' + $parsed.Ref + '|' + $parsed.Prefix)
"""
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as handle:
            handle.write(script)
            driver = handle.name
        try:
            completed = subprocess.run([pwsh, "-NoProfile", "-File", driver, str(POWERSHELL)], check=False, capture_output=True, text=True, )
        finally:
            Path(driver).unlink(missing_ok=True)
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        self.assertEqual(["AutomatestHQ/chaos-engine|main|"], [line.strip() for line in completed.stdout.splitlines() if line.strip()], )

    def test_powershell_irm_pipeline_uses_url_not_leftover_env(self):
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is None:
            self.skipTest("pwsh is not on PATH")
        script_path = str(POWERSHELL).replace("'", "''")
        command = (
            "$env:CHAOS_ENGINE_RESOLVE_ONLY='1'; "
            "$env:CHAOS_ENGINE_REPOSITORY='Evil/Repo'; "
            "$url = 'https://raw.githubusercontent.com/ShaftHQ/SHAFT_ENGINE/main/chaos-engine/install.ps1'; "
            f"Get-Content -Raw -LiteralPath '{script_path}' | iex"
        )
        completed = subprocess.run([pwsh, "-NoProfile", "-Command", command], check=False, capture_output=True, text=True, )
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        self.assertIn("AutomatestHQ/chaos-engine|main|remote|" "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/bootstrap.py", completed.stdout, )
        self.assertNotIn("Evil/Repo", completed.stdout)

    def test_legacy_shaft_chaosengine_harness_repo_env_maps_to_root_bootstrap(self):
        sh = shutil.which("bash")
        if sh is not None:
            res_sh = subprocess.run(  # nosec B603 - repo wrapper
                [sh, "-c", f'CHAOS_ENGINE_RESOLVE_ONLY=1 CHAOS_ENGINE_REPOSITORY=ShaftHQ/chaosengine-harness bash "{SHELL}"'],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, res_sh.returncode, res_sh.stderr + res_sh.stdout)
            self.assertIn("ShaftHQ/chaosengine-harness|main||https://raw.githubusercontent.com/ShaftHQ/chaosengine-harness/main/bootstrap.py", res_sh.stdout)
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is not None:
            script_path = str(POWERSHELL).replace("'", "''")
            res_ps = subprocess.run(  # nosec B603 - repo wrapper
                [pwsh, "-NoProfile", "-Command", f"$env:CHAOS_ENGINE_RESOLVE_ONLY='1'; $env:CHAOS_ENGINE_REPOSITORY='ShaftHQ/chaosengine-harness'; Get-Content -Raw -LiteralPath '{script_path}' | iex"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, res_ps.returncode, res_ps.stderr + res_ps.stdout)
            self.assertIn("ShaftHQ/chaosengine-harness|main|remote|https://raw.githubusercontent.com/ShaftHQ/chaosengine-harness/main/bootstrap.py", res_ps.stdout)

    def test_powershell_iex_python_probe_past_psscriptroot(self):
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is None:
            self.skipTest("pwsh is not on PATH")
        with tempfile.TemporaryDirectory() as td:
            script_path = str(POWERSHELL).replace("'", "''")
            completed = subprocess.run([pwsh, "-NoProfile", "-Command", f"$env:CHAOS_ENGINE_PYTHON_PROBE_ONLY='1'; Get-Content -Raw -LiteralPath '{script_path}' | iex"], check=False, capture_output=True, text=True, cwd=td, )
            self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
            self.assertNotIn("Join-Path", completed.stdout + completed.stderr)
            self.assertTrue("python" in completed.stdout or "py.exe" in completed.stdout, completed.stdout, )

    def test_powershell_header_helper_reads_http_response_headers(self):
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is None:
            self.skipTest("pwsh is not on PATH")
        script = r"""
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. $args[0] -ParseOnly
$message = [System.Net.Http.HttpResponseMessage]::new([System.Net.HttpStatusCode]::TooManyRequests)
[void]$message.Headers.TryAddWithoutValidation('Retry-After', '5')
Write-Output (Get-ChaosEngineHeader $message.Headers 'Retry-After')
Write-Output (Get-ChaosEngineHeader $message.Headers 'X-Missing')
"""
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as handle:
            handle.write(script)
            driver = handle.name
        try:
            completed = subprocess.run([pwsh, "-NoProfile", "-File", driver, str(POWERSHELL)], check=False, capture_output=True, text=True, )
        finally:
            Path(driver).unlink(missing_ok=True)
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        self.assertEqual(["5"], [line.strip() for line in completed.stdout.splitlines() if line.strip()])

    def test_powershell_resolve_only_uses_sibling_bootstrap(self):
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is None:
            self.skipTest("pwsh is not on PATH")
        with tempfile.TemporaryDirectory() as temporary:
            wrapper = Path(temporary) / "install.ps1"
            wrapper.write_text(POWERSHELL.read_text(encoding="utf-8"), encoding="utf-8")
            (Path(temporary) / "bootstrap.py").write_text("marker = 1\n", encoding="utf-8")
            skill = Path(temporary) / "skills" / "chaos-engine" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("# ChaosEngine\n", encoding="utf-8")
            completed = subprocess.run([pwsh, "-NoProfile", "-File", str(wrapper), ], check=False, capture_output=True, text=True, env={**os.environ, "CHAOS_ENGINE_RESOLVE_ONLY": "1", "CHAOS_ENGINE_REPOSITORY": "Example/Project", }, )
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        self.assertIn("Example/Project|main|local|", completed.stdout)


    def test_powershell_scratch_directory_with_stale_sibling_bootstrap_is_rejected(self):
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is None:
            self.skipTest("pwsh is not on PATH")
        with tempfile.TemporaryDirectory() as temporary:
            wrapper = Path(temporary) / "install.ps1"
            wrapper.write_text(POWERSHELL.read_text(encoding="utf-8"), encoding="utf-8")
            (Path(temporary) / "bootstrap.py").write_text("marker = 1\n", encoding="utf-8")
            completed = subprocess.run([pwsh, "-NoProfile", "-File", str(wrapper), ], check=False, capture_output=True, text=True, env={**os.environ, "CHAOS_ENGINE_RESOLVE_ONLY": "1", "CHAOS_ENGINE_REPOSITORY": "Example/Project", }, )
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        self.assertIn("Example/Project|main|remote|", completed.stdout)
        self.assertNotIn("|local|", completed.stdout)

    def test_shell_wrapper_uses_positional_url_over_env(self):
        shell = shutil.which("bash") or shutil.which("sh")
        if shell is None:
            self.skipTest("sh is not on PATH")
        script = SHELL.as_posix()
        if os.name == "nt" and script[1:3] == ":/":
            wsl = "/mnt/" + script[0].lower() + script[2:]
            probe = subprocess.run(  # nosec B603 - local bash path probe, no user input
                [shell, "-c", f"test -f '{wsl}' && echo wsl || test -f '{script}' && echo win || echo missing"],
                check=False,
                capture_output=True,
                text=True,
            )
            if "wsl" in probe.stdout:
                script = wsl
            elif "win" not in probe.stdout:
                self.skipTest(f"{shell} cannot read {SHELL}")
        url = "https://raw.githubusercontent.com/ShaftHQ/SHAFT_ENGINE/main/chaos-engine/install.sh"
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            completed = subprocess.run([shell, "-c", "CHAOS_ENGINE_RESOLVE_ONLY=1 CHAOS_ENGINE_REPOSITORY=Evil/Repo " + f"'{script}' '{url}'", ], check=False, capture_output=True, text=True, cwd=temporary, )
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        self.assertEqual("AutomatestHQ/chaos-engine|main||" + "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/bootstrap.py", completed.stdout.strip().splitlines()[-1], )

    def test_python_grammar_keeps_refs_that_contain_slashes(self):
        """#6495: refs/heads/feature/x must not truncate to refs/heads/feature."""
        for url, ref, prefix in SLASH_REF_CASES:
            parsed = parse_raw_url(f'irm "{url}" | iex')
            self.assertEqual((ref, prefix), (parsed["ref"], parsed["prefix"]), url)

    def test_shell_wrapper_resolves_refs_that_contain_slashes(self):
        """#6495: a slash in the branch name failed later with CE-INSTALL-FAILED 422."""
        shell = shutil.which("sh") or shutil.which("bash")
        if shell is None or os.name == "nt":
            self.skipTest("POSIX sh is not available")
        environment = {key: value for key, value in os.environ.items() if key not in {"CHAOS_ENGINE_BRANCH", "CHAOS_ENGINE_INSTALL_URL"}}
        environment["CHAOS_ENGINE_RESOLVE_ONLY"] = "1"
        for url, ref, prefix in SLASH_REF_CASES:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
                completed = subprocess.run(  # nosec B603 - local sh plus the repo wrapper
                    [shell, SHELL.as_posix(), url],
                    check=False,
                    capture_output=True,
                    text=True,
                    cwd=temporary,
                    env=environment,
                )
            self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
            self.assertEqual(_expected_resolution(url, ref, prefix), completed.stdout.strip().splitlines()[-1], url, )

    def test_powershell_parser_resolves_refs_that_contain_slashes(self):
        """#6495: the ps1 wrapper keeps the whole ref, like the sh wrapper."""
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh is None:
            self.skipTest("pwsh is not on PATH")
        samples = ",\n".join(f"    '{url}'" for url, _ref, _prefix in SLASH_REF_CASES)
        script = (
            "Set-StrictMode -Version Latest\n"
            + "$ErrorActionPreference = 'Stop'\n"
            + ". $args[0] -ParseOnly\n"
            + "$samples = @(\n" + samples + "\n)\n"
            + "foreach ($sample in $samples) {\n"
            + "    $parsed = ConvertFrom-ChaosEngineRawUrl $sample\n"
            + "    Write-Output ($parsed.Repository + '|' + $parsed.Ref + '|' + "
            + "$parsed.Prefix + '|' + $parsed.BootstrapUrl)\n"
            + "}\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as handle:
            handle.write(script)
            driver = handle.name
        try:
            completed = subprocess.run(  # nosec B603 - local pwsh plus the repo wrapper
                [pwsh, "-NoProfile", "-File", driver, str(POWERSHELL)],
                check=False,
                capture_output=True,
                text=True,
            )
        finally:
            Path(driver).unlink(missing_ok=True)
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        self.assertEqual([_expected_resolution(url, ref, prefix) for url, ref, prefix in SLASH_REF_CASES], [line.strip() for line in completed.stdout.splitlines() if line.strip()], )

    def test_remaining_wrapper_strings_use_explicit_concatenation(self):
        """#5233: adjacent literals in POSIX_ONE_LINER or the positional-url test go red."""
        source = Path(__file__).read_text(encoding="utf-8")
        self.assertTrue(has_implicit_string_concat("X = (\n    'a'\n    'b'\n)\n"), "detector must catch adjacent literals", )
        self.assertFalse(has_implicit_string_concat("X = (\n    'a'\n    + 'b'\n)\n"))
        self.assertFalse(has_implicit_string_concat("X = 'ab'\n"))
        posix = source_segment_for_assignment(source, "POSIX_ONE_LINER")
        positional = source_segment_for_function(source, "test_shell_wrapper_uses_positional_url_over_env")
        self.assertFalse(has_implicit_string_concat(posix), "POSIX_ONE_LINER must use explicit + or one line", )
        self.assertFalse(has_implicit_string_concat(positional), "test_shell_wrapper_uses_positional_url_over_env must use explicit + or one line", )

    def test_install_md_joins_the_installer_lf_attributes_sentence(self):
        """#5234: do not leave a one-word `The` paragraph."""
        document = install_doc(ROOT).read_text(encoding="utf-8")
        self.assertIn("into the adopter payload. The installer also merges receipt-bound LF attributes", document, )
        self.assertNotRegex(document, r"The\s*\n\s*\n\s*installer also merges")

    def test_posix_leftover_bootstrap_is_not_copied_without_source_tree_skill(self):
        """#5232: leftover bootstrap.py without SKILL.md must take the fetch path."""
        self._run_posix_bootstrap_copy_gate(source_tree=False)

    def test_posix_source_tree_bootstrap_is_copied_when_skill_exists(self):
        """#5232: a source-tree fixture with SKILL.md does copy sibling bootstrap.py."""
        self._run_posix_bootstrap_copy_gate(source_tree=True)

    def _run_posix_bootstrap_copy_gate(self, *, source_tree: bool) -> None:
        shell = shutil.which("bash") or shutil.which("sh")
        if shell is None:
            self.skipTest("sh is not on PATH")
        if shutil.which("python3") is None and shutil.which("python") is None:
            self.skipTest("python3 is required")
        url = ("https://raw.githubusercontent.com/Example/Project/main/" "chaos-engine/install.sh")
        leftover = 'raise SystemExit("LEFTOVER_BOOTSTRAP")\n'
        fetched = 'raise SystemExit("FETCHED_BOOTSTRAP")\n'
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            wrapper = root / "install.sh"
            wrapper.write_bytes(SHELL.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n"))
            (root / "bootstrap.py").write_bytes(leftover.encode("utf-8"))
            if source_tree:
                skill = root / "skills" / "chaos-engine" / "SKILL.md"
                skill.parent.mkdir(parents=True)
                skill.write_text("# ChaosEngine\n", encoding="utf-8", newline="\n")
            bindir = root / "bin"
            bindir.mkdir()
            write_posix_stub(
                bindir / "curl",
                "\n".join(
                    (
                        "#!/bin/sh",
                        'out=""',
                        'while [ "$#" -gt 0 ]; do',
                        '  case "$1" in',
                        '    -o) out="$2"; shift 2 ;;',
                        "    --retry|--retry-delay) shift 2 ;;",
                        '    -*) shift ;;',
                        '    *) shift ;;',
                        "  esac",
                        "done",
                        '[ -n "$out" ] || exit 1',
                        f"printf '%s\\n' '{fetched.strip()}' > \"$out\"",
                    )
                ),
            )
            write_posix_stub(bindir / "wget", "\n".join(("#!/bin/sh", 'echo "wget must not run in leftover-bootstrap tests" >&2', "exit 1", )), )
            project = root / "project"
            project.mkdir()
            script = shell_visible_path(shell, wrapper)
            unix_bin = shell_visible_path(shell, bindir)
            unix_project = shell_visible_path(shell, project)
            completed = subprocess.run(  # nosec B603 - local bash plus repo wrapper
                [shell, "-c", f"PATH='{unix_bin}':\"$PATH\" && cd '{unix_project}' && " f"sh '{script}' '{url}'", ],
                check=False,
                capture_output=True,
                text=True,
            )
        output = completed.stdout + completed.stderr
        if source_tree:
            self.assertIn("LEFTOVER_BOOTSTRAP", output)
            self.assertNotIn("FETCHED_BOOTSTRAP", output)
        else:
            self.assertIn("FETCHED_BOOTSTRAP", output)
            self.assertNotIn("LEFTOVER_BOOTSTRAP", output)

    def test_remote_shim_materializes_installer_bootstrap(self):
        """A downloaded root shim also fetches installer/bootstrap.py beside it."""
        shell = shutil.which("bash") or shutil.which("sh")
        if shell is None:
            self.skipTest("sh is not on PATH")
        if shutil.which("python3") is None and shutil.which("python") is None:
            self.skipTest("python3 is required")
        url = "https://raw.githubusercontent.com/Example/Project/main/install.sh"
        shim = "\n".join(("import runpy", "from pathlib import Path", 'target = Path(__file__).resolve().parent / "installer/bootstrap.py"', 'runpy.run_path(str(target), run_name="__main__")', "", ))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            wrapper = root / "install.sh"
            wrapper.write_bytes(SHELL.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n"))
            bindir = root / "bin"
            bindir.mkdir()
            log = root / "urls.txt"
            write_posix_stub(
                bindir / "curl",
                "\n".join(
                    (
                        "#!/bin/sh",
                        'out=""',
                        'url=""',
                        'while [ "$#" -gt 0 ]; do',
                        '  case "$1" in',
                        '    -o) out="$2"; shift 2 ;;',
                        "    --retry|--retry-delay|--proto|--proxy|--cacert) shift 2 ;;",
                        "    -*) shift ;;",
                        '    *) url="$1"; shift ;;',
                        "  esac",
                        "done",
                        '[ -n "$out" ] || exit 1',
                        f"printf '%s\\n' \"$url\" >> '{log.as_posix()}'",
                        'case "$url" in',
                        "  */installer/bootstrap.py)",
                        "    printf '%s\\n' 'raise SystemExit(\"SIBLING_BOOTSTRAP\")' > \"$out\" ;;",
                        "  *)",
                        f"    printf '%s\\n' '{shim}' > \"$out\" ;;",
                        "esac",
                    )
                ),
            )
            write_posix_stub(bindir / "wget", "\n".join(("#!/bin/sh", 'echo "wget must not run" >&2', "exit 1", )), )
            project = root / "project"
            project.mkdir()
            script = shell_visible_path(shell, wrapper)
            unix_bin = shell_visible_path(shell, bindir)
            unix_project = shell_visible_path(shell, project)
            completed = subprocess.run([shell, "-c", f"PATH='{unix_bin}':\"$PATH\" && cd '{unix_project}' && sh '{script}' '{url}'", ], check=False, capture_output=True, text=True, )
            output = completed.stdout + completed.stderr
            self.assertIn("SIBLING_BOOTSTRAP", output)
            requested = log.read_text(encoding="utf-8").splitlines()
        self.assertTrue(requested, output)
        self.assertTrue(requested[0].endswith("/bootstrap.py"), requested)
        self.assertFalse(requested[0].endswith("/installer/bootstrap.py"), requested)
        self.assertTrue(any(item.endswith("/installer/bootstrap.py") for item in requested), requested)


_STRINGY = {tokenize.STRING}
if hasattr(tokenize, "FSTRING_START"):
    _STRINGY.add(tokenize.FSTRING_START)


def has_implicit_string_concat(source: str) -> bool:
    pending = False
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type in _STRINGY:
            if pending:
                return True
            pending = True
        elif tok.type == tokenize.OP and tok.string == "+":
            pending = False
        elif tok.type in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT, tokenize.ENCODING, ):
            continue
        else:
            pending = False
    return False


def source_segment_for_assignment(source: str, name: str) -> str:
    tree = ast.parse(source)
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == name:
                segment = ast.get_source_segment(source, node)
                if segment is None:
                    raise AssertionError(f"could not read assignment {name}")
                return segment
    raise AssertionError(f"assignment {name} is missing")


def source_segment_for_function(source: str, name: str) -> str:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            segment = ast.get_source_segment(source, node)
            if segment is None:
                raise AssertionError(f"could not read function {name}")
            return segment
    raise AssertionError(f"function {name} is missing")


def write_posix_stub(path: Path, body: str) -> None:
    text = body.replace("\r\n", "\n").replace("\r", "\n").rstrip() + "\n"
    path.write_bytes(text.encode("utf-8"))
    path.chmod(0o755)


def shell_visible_path(shell: str, path: Path) -> str:
    script = path.resolve().as_posix()
    if os.name != "nt" or script[1:3] != ":/":
        return script
    wsl = "/mnt/" + script[0].lower() + script[2:]
    git_bash = "/" + script[0].lower() + script[2:]
    probe = subprocess.run(  # nosec B603 - local bash path probe, no user input
        [shell, "-c", f"test -e '{wsl}' && echo wsl || test -e '{git_bash}' && echo git " f"|| test -e '{script}' && echo win || echo missing", ],
        check=False,
        capture_output=True,
        text=True,
    )
    if "wsl" in probe.stdout:
        return wsl
    if "git" in probe.stdout:
        return git_bash
    if "win" in probe.stdout:
        return script
    raise unittest.SkipTest(f"{shell} cannot see {path}")


COMMIT_ONE = "1" * 40
OPENER_COMMITS = [(COMMIT_ONE, "one")]


def _load_bootstrap():
    specification = importlib.util.spec_from_file_location("issue_527_bootstrap", installer_entry(ROOT, "bootstrap.py"))
    if specification is None or specification.loader is None:
        raise RuntimeError("bootstrap test module could not be loaded")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def _make_opener(commits):
    from tests.scripts.test_chaos_engine_bootstrap import (Response, blob_tree_entry, pack_payload, source_payload, )

    calls = []
    commit, marker = commits[0]
    payload = source_payload(marker)
    packs = pack_payload()
    tree_body = json.dumps({"tree": [blob_tree_entry(f"chaos-engine/{relative}", content) for relative, content in payload.items()] + [blob_tree_entry(path, content) for path, content in packs.items()], "truncated": False, }).encode()
    commit_body = json.dumps({"sha": commit}).encode()

    def open_url(request, timeout=0):
        del timeout
        url = request.full_url if hasattr(request, "full_url") else str(request)
        calls.append(url)
        if "/commits/" in url:
            return Response(commit_body)
        if "/git/trees/" in url:
            return Response(tree_body)
        assert "raw.githubusercontent.com" == urlparse(url).netloc
        encoded_path = unquote(urlparse(url).path.split(f"/{commit}/", 1)[1])
        if not encoded_path.startswith("chaos-engine/"):
            return Response(packs[encoded_path])
        return Response(payload[encoded_path.removeprefix("chaos-engine/")])

    return open_url, calls


class BOMStripTest(unittest.TestCase):
    """Verify install.ps1 no longer starts with UTF-8 BOM."""

    def test_no_bom_prefix(self):
        ps1 = ROOT / "install.ps1"
        raw = ps1.read_bytes()
        self.assertNotEqual(raw[:3], bytes((239, 187, 191)), "install.ps1 must not start with EF BB BF")

    def test_first_line_starts_with_hash(self):
        ps1 = ROOT / "install.ps1"
        first_bytes = ps1.read_bytes()[:4]
        self.assertEqual(first_bytes, b"# In")


class EmptyDirectoryResolveTest(unittest.TestCase):
    """Empty .chaos-engine directory + OSError opener must raise, not defer."""

    def setUp(self):
        from tests.scripts.test_chaos_engine_bootstrap import clear_fixture_caches

        clear_fixture_caches()

    def test_empty_chaos_engine_dir_raises_on_resolve_failure(self):
        module = _load_bootstrap()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            ce_dir = project / ".chaos-engine"
            ce_dir.mkdir()
            open_offline = mock.Mock(side_effect=OSError("offline"))
            with self.assertRaises(RuntimeError):
                module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=open_offline, )

    def test_existing_install_py_defers_on_resolve_failure(self):
        module = _load_bootstrap()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            ce_dir = project / ".chaos-engine"
            ce_dir.mkdir()
            open_one, _ = _make_opener(OPENER_COMMITS)
            result = module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=open_one, )
            self.assertEqual(COMMIT_ONE, result["commit"])
            self.assertTrue((ce_dir / "install.py").is_file())
            open_offline = mock.Mock(side_effect=OSError("offline"))
            deferred = module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=open_offline, )
            self.assertEqual("upgrade-skipped", deferred["status"])

    def test_backup_dir_defers_on_resolve_failure(self):
        module = _load_bootstrap()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            backup_dir = project / ".chaos-engine.backup"
            backup_dir.mkdir()
            open_offline = mock.Mock(side_effect=OSError("offline"))
            deferred = module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=open_offline, )
            self.assertEqual("upgrade-skipped", deferred["status"])


class IexBomTest(unittest.TestCase):
    """If pwsh is available, verify BOM causes iex to fail."""

    def test_byte_assertions(self):
        ps1 = ROOT / "install.ps1"
        raw = ps1.read_bytes()
        self.assertNotEqual(raw[:3], bytes((239, 187, 191)))

    def test_iex_bom_prefix_fails(self):
        pwsh = None
        for candidate in ("pwsh", "powershell"):
            found = subprocess.run([candidate, "--version"], capture_output=True, )
            if found.returncode == 0:
                pwsh = candidate
                break
        if pwsh is None:
            self.skipTest("pwsh not available on PATH")
        ps1 = ROOT / "install.ps1"
        clean_content = ps1.read_text(encoding="utf-8")
        lines = clean_content.splitlines()
        # Include the full param() block (Lifecycle/Component grew past the
        # old lines[:51] cut and left a trailing comma → false ParserError).
        close = next((i for i, line in enumerate(lines) if line.strip() == ")" and i > 0), 51, )
        snippet = "\n".join(lines[: close + 1]) + "\nreturn\n"
        bom_snippet = "\ufeff" + snippet
        result_clean = subprocess.run([pwsh, "-NoProfile", "-Command", snippet], capture_output=True, timeout=30, )
        self.assertEqual(result_clean.returncode, 0, f"Clean version failed: {result_clean.stderr.decode()}")
        result_bom = subprocess.run([pwsh, "-NoProfile", "-Command", bom_snippet], capture_output=True, timeout=30, )
        self.assertNotEqual(result_bom.returncode, 0)
        stderr = result_bom.stderr.decode(errors="replace")
        self.assertIn("Unexpected attribute", stderr)


class CliAndNodeParity1012Tests(unittest.TestCase):
    """#1012 partial: Python CLI and Node shim parity, JSON receipt parsing, and traversal guards."""

    def _load_cli(self):
        spec = importlib.util.spec_from_file_location("ce_cli_1012", ROOT / "installer" / "cli.py")
        if spec is None or spec.loader is None:
            raise RuntimeError("installer/cli.py could not be loaded")
        mod = importlib.util.module_from_spec(spec)
        _prev = sys.modules.get(spec.name)
        sys.modules[spec.name] = mod
        try:
            spec.loader.exec_module(mod)
        except BaseException:
            if _prev is None:
                sys.modules.pop(spec.name, None)
            else:
                sys.modules[spec.name] = _prev
            raise
        return mod

    def test_install_commands_match_js_and_include_heal(self):
        cli = self._load_cli()
        js_text = (ROOT / "installer" / "bin" / "chaosengine-harness.js").read_text(encoding="utf-8")
        match = re.search(r"const\s+commands\s*=\s*new\s+Set\(\[(.*?)\]\);", js_text, re.S)
        self.assertIsNotNone(match)
        js_cmds = frozenset(re.findall(r'"([^"]+)"', match.group(1)))
        self.assertIn("heal", cli.INSTALL_COMMANDS)
        self.assertEqual(cli.INSTALL_COMMANDS, js_cmds)

    def test_cli_json_receipt_traversal_guard_and_user_home_isolation(self):
        cli = self._load_cli()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            udata = base / "udata"
            proj = base / "proj"
            proj.mkdir()
            (udata / "payload" / "abc123").mkdir(parents=True)
            older = udata / "payload" / "older"
            older.mkdir(parents=True)
            newer = udata / "payload" / "newer"
            newer.mkdir(parents=True)
            for d in (udata / "payload" / "abc123", older, newer):
                (d / "tool.py").write_text("# tool\n", encoding="utf-8")
            (base / "evil").mkdir()
            (base / "evil" / "tool.py").write_text("# evil\n", encoding="utf-8")
            os.utime(older, (1000, 1000))
            os.utime(udata / "payload" / "abc123", (1500, 1500))
            os.utime(newer, (2000, 2000))

            env = {
                "CHAOS_ENGINE_USER_DIR": str(udata),
                "CHAOS_ENGINE_TOOL_PY": "",
                "CHAOS_ENGINE_USER_PAYLOAD": "",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                # Nested / escaped valid JSON receipt selects abc123
                (udata / "user-receipt.json").write_text(
                    json.dumps({"nested": {"commit": "wrong"}, "commit": "abc123", "note": "a\"b"}),
                    encoding="utf-8",
                )
                self.assertEqual(udata / "payload" / "abc123" / "tool.py", cli.resolve_tool_py(proj))

                # Malformed JSON, non-dict, non-string/empty/invalid commit, and path traversal fall back to newest payload dir
                bad_receipts = [
                    "{bad json",
                    "[]",
                    '{"commit": 123}',
                    '{"commit": ""}',
                    '{"commit": "."}',
                    '{"commit": ".."}',
                    '{"commit": "bad."}',
                    '{"commit": "D:evil"}',
                    json.dumps({"commit": "bad\x00id"}),
                    '{"commit": "../../evil"}',
                    '{"commit": "a/b"}',
                    '{"commit": "a\\\\b"}',
                ]
                for bad in bad_receipts:
                    (udata / "user-receipt.json").write_text(bad, encoding="utf-8")
                    self.assertEqual(newer / "tool.py", cli.resolve_tool_py(proj), bad)
                sym_commit = udata / "payload" / "symcommit"
                try:
                    sym_commit.symlink_to(base / "evil", target_is_directory=True)
                except OSError:
                    sym_commit = None
                if sym_commit is not None:
                    (udata / "user-receipt.json").write_text('{"commit": "symcommit"}', encoding="utf-8")
                    self.assertEqual(newer / "tool.py", cli.resolve_tool_py(proj))

            # CHAOS_ENGINE_USER_HOME isolates _managed_python_candidates()
            fake_home = base / "fake_home"
            fake_bin = fake_home / ".local" / "share" / "chaos-engine" / "bin"
            fake_bin.mkdir(parents=True)
            fake_py = fake_bin / "python3"
            fake_py.write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_HOME": str(fake_home), "XDG_DATA_HOME": "", "XDG_STATE_HOME": "", "LOCALAPPDATA": "", "UV_PYTHON_INSTALL_DIR": "", "CHAOS_ENGINE_STATE_DIR": ""}, clear=False):
                cands = cli._managed_python_candidates()
                self.assertIn([str(fake_py)], cands)

    def test_node_shim_uv_ce_bin_traversal_and_payload_mtime_fallback(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        js_path = ROOT / "installer" / "bin" / "chaosengine-harness.js"
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            uv_dir = base / "uv" / "py314" / "bin"
            uv_dir.mkdir(parents=True)
            uv_py_real = uv_dir / "python3.14"
            uv_py_real.write_text("", encoding="utf-8")
            uv_py = uv_dir / "python3"
            try:
                uv_py.symlink_to(uv_py_real)
            except OSError:
                uv_py = uv_py_real
                uv_py.rename(uv_dir / "python3")
                uv_py = uv_dir / "python3"
            try:
                (base / "uv" / "loop").symlink_to(base / "uv", target_is_directory=True)
            except OSError:
                pass
            local_dir = base / "local"
            ce_bin = local_dir / "ce" / "bin"
            ce_bin.mkdir(parents=True)
            ce_bin_py = ce_bin / "python.exe"
            ce_bin_py.write_text("", encoding="utf-8")
            ce_py = local_dir / "ce" / "py" / "sub"
            ce_py.mkdir(parents=True)
            ce_py_exe = ce_py / "python.exe"
            ce_py_exe.write_text("", encoding="utf-8")
            udata = base / "udata"
            older = udata / "payload" / "older"
            newer = udata / "payload" / "newer"
            older.mkdir(parents=True)
            newer.mkdir(parents=True)
            (older / "tool.py").write_text("# old\n", encoding="utf-8")
            (newer / "tool.py").write_text("# new\n", encoding="utf-8")
            os.utime(older, (1000, 1000))
            os.utime(newer, (2000, 2000))
            (base / "evil").mkdir()
            (base / "evil" / "tool.py").write_text("# evil\n", encoding="utf-8")
            sym_commit = udata / "payload" / "symcommit"
            has_sym_commit = False
            try:
                sym_commit.symlink_to(base / "evil", target_is_directory=True)
                has_sym_commit = True
            except OSError:
                pass
            proj = base / "proj"
            proj.mkdir()

            bad_receipts = [
                "[]",
                '{"commit": ""}',
                '{"commit": "."}',
                '{"commit": ".."}',
                '{"commit": "bad."}',
                '{"commit": "D:evil"}',
                json.dumps({"commit": "bad\x00id"}),
                '{"commit": "../../evil"}',
            ]
            if has_sym_commit:
                bad_receipts.append('{"commit": "symcommit"}')

            probe_js = (
                'const fs=require("fs"),vm=require("vm"),path=require("path"),os=require("os");'
                'const src=fs.readFileSync(process.argv[1],"utf8").replace(/^#!.*\\r?\\n/,"").split("\\nconst argv = ")[0];'
                'const ctx={require,console,process:{...process,cwd:()=>process.argv[2]},__dirname:path.dirname(process.argv[1]),module:{exports:{}}};'
                'vm.runInNewContext(src+"\\nmodule.exports={managedPythons,resolveToolPy,commands};",ctx);'
                'const receiptPath=path.join(process.argv[3],"user-receipt.json");'
                'const bads=JSON.parse(process.argv[4]);'
                'const tools=bads.map(b=>{fs.writeFileSync(receiptPath,b,"utf8");return ctx.module.exports.resolveToolPy(process.argv[2]);});'
                'const out={cmds:[...ctx.module.exports.commands],pys:ctx.module.exports.managedPythons().map(x=>x[0]),tools};'
                'console.log(JSON.stringify(out));'
            )
            env = {
                **os.environ,
                "UV_PYTHON_INSTALL_DIR": str(base / "uv"),
                "LOCALAPPDATA": str(local_dir),
                "CHAOS_ENGINE_USER_DIR": str(udata),
                "CHAOS_ENGINE_USER_HOME": str(base),
                "HOME": str(base),
                "USERPROFILE": str(base),
                "CHAOS_ENGINE_TOOL_PY": "",
                "CHAOS_ENGINE_USER_PAYLOAD": "",
                "CHAOS_ENGINE_STATE_DIR": "",
                "XDG_DATA_HOME": str(base / "xdg"),
                "XDG_STATE_HOME": str(base / "xstate"),
            }
            res = subprocess.run([node, "-e", probe_js, str(js_path), str(proj), str(udata), json.dumps(bad_receipts)], env=env, capture_output=True, text=True, check=False, timeout=30)
            self.assertEqual(0, res.returncode, res.stderr + res.stdout)
            data = json.loads(res.stdout)
            self.assertIn("heal", data["cmds"])
            self.assertIn(str(uv_py), data["pys"])
            self.assertIn(str(ce_bin_py), data["pys"])
            self.assertIn(str(ce_py_exe), data["pys"])
            for raw, got in zip(bad_receipts, data["tools"]):
                self.assertEqual(str(newer / "tool.py"), got, raw)

    def test_cli_symlinked_tool_py_rejected_in_receipt_and_mtime_fallback(self):
        cli = self._load_cli()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            udata = base / "udata"
            older = udata / "payload" / "older"
            symtool_dir = udata / "payload" / "symtool"
            evil = base / "evil"
            proj = base / "proj"
            for d in (older, symtool_dir, evil, proj):
                d.mkdir(parents=True)
            (older / "tool.py").write_text("# older\n", encoding="utf-8")
            evil_tool = evil / "tool.py"
            evil_tool.write_text("# evil\n", encoding="utf-8")
            try:
                (symtool_dir / "tool.py").symlink_to(evil_tool)
            except OSError:
                self.skipTest("symlinks unavailable")
            os.utime(older, (1000, 1000))
            os.utime(symtool_dir, (3000, 3000))
            env = {
                "CHAOS_ENGINE_USER_DIR": str(udata),
                "CHAOS_ENGINE_TOOL_PY": "",
                "CHAOS_ENGINE_USER_PAYLOAD": "",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                # Receipt branch rejects real dir containing symlinked tool.py
                receipt = udata / "user-receipt.json"
                receipt.write_text('{"commit": "symtool"}', encoding="utf-8")
                self.assertEqual(older / "tool.py", cli.resolve_tool_py(proj))
                # Mtime fallback rejects newer real dir containing symlinked tool.py
                receipt.unlink()
                self.assertEqual(older / "tool.py", cli.resolve_tool_py(proj))

    def test_node_symlinked_tool_py_rejected_in_receipt_and_mtime_fallback(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        js_path = ROOT / "installer" / "bin" / "chaosengine-harness.js"
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            udata = base / "udata"
            older = udata / "payload" / "older"
            symtool_dir = udata / "payload" / "symtool"
            evil = base / "evil"
            proj = base / "proj"
            for d in (older, symtool_dir, evil, proj):
                d.mkdir(parents=True)
            (older / "tool.py").write_text("# older\n", encoding="utf-8")
            evil_tool = evil / "tool.py"
            evil_tool.write_text("# evil\n", encoding="utf-8")
            try:
                (symtool_dir / "tool.py").symlink_to(evil_tool)
            except OSError:
                self.skipTest("symlinks unavailable")
            os.utime(older, (1000, 1000))
            os.utime(symtool_dir, (3000, 3000))
            probe_js = (
                'const fs=require("fs"),vm=require("vm"),path=require("path"),os=require("os");'
                'const src=fs.readFileSync(process.argv[1],"utf8").replace(/^#!.*\\r?\\n/,"").split("\\nconst argv = ")[0];'
                'const ctx={require,console,process:{...process,cwd:()=>process.argv[2]},__dirname:path.dirname(process.argv[1]),module:{exports:{}}};'
                'vm.runInNewContext(src+"\\nmodule.exports={resolveToolPy};",ctx);'
                'const rp=path.join(process.argv[3],"user-receipt.json");'
                'fs.writeFileSync(rp,JSON.stringify({commit:"symtool"}),"utf8");'
                'const viaReceipt=ctx.module.exports.resolveToolPy(process.argv[2]);'
                'fs.unlinkSync(rp);'
                'const viaMtime=ctx.module.exports.resolveToolPy(process.argv[2]);'
                'console.log(JSON.stringify({viaReceipt,viaMtime}));'
            )
            env = {
                **os.environ,
                "CHAOS_ENGINE_USER_DIR": str(udata),
                "CHAOS_ENGINE_USER_HOME": str(base),
                "HOME": str(base),
                "USERPROFILE": str(base),
                "CHAOS_ENGINE_TOOL_PY": "",
                "CHAOS_ENGINE_USER_PAYLOAD": "",
                "XDG_DATA_HOME": str(base / "xdg"),
                "XDG_STATE_HOME": str(base / "xstate"),
            }
            res = subprocess.run([node, "-e", probe_js, str(js_path), str(proj), str(udata)], env=env, capture_output=True, text=True, check=False, timeout=30)
            self.assertEqual(0, res.returncode, res.stderr + res.stdout)
            data = json.loads(res.stdout)
            self.assertEqual(str(older / "tool.py"), data["viaReceipt"])
            self.assertEqual(str(older / "tool.py"), data["viaMtime"])

    def test_cli_resolve_tool_py_permission_error_fallback(self):
        cli = self._load_cli()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "proj"
            blocked = proj / ".chaos-engine" / "tool.py"
            blocked.parent.mkdir(parents=True)
            blocked.write_text("# blocked\n", encoding="utf-8")
            udata = base / "udata"
            current = udata / "current" / "tool.py"
            current.parent.mkdir(parents=True)
            current.write_text("# current\n", encoding="utf-8")
            orig_is_file = Path.is_file
            orig_resolve = Path.resolve
            orig_is_dir = Path.is_dir

            def denied_is_file(self_path: Path):
                if self_path == blocked:
                    raise PermissionError("denied")
                return orig_is_file(self_path)

            def denied_resolve(self_path: Path, *args, **kwargs):
                if self_path == proj:
                    raise PermissionError("denied")
                return orig_resolve(self_path, *args, **kwargs)

            def denied_is_dir(self_path: Path):
                if self_path == proj:
                    raise PermissionError("denied")
                return orig_is_dir(self_path)

            env = {
                "CHAOS_ENGINE_USER_DIR": str(udata),
                "CHAOS_ENGINE_TOOL_PY": "",
                "CHAOS_ENGINE_USER_PAYLOAD": "",
                "CHAOS_ENGINE_PROJECT_DIR": str(proj),
            }
            with mock.patch.dict(os.environ, env, clear=False):
                with mock.patch.object(Path, "is_file", denied_is_file):
                    self.assertEqual(current, cli.resolve_tool_py(proj))
                with mock.patch.object(Path, "resolve", denied_resolve), mock.patch.object(Path, "is_file", denied_is_file):
                    self.assertEqual(current, cli.resolve_tool_py(proj))
                    self.assertEqual(proj, cli._project_from_tool_args(["--project", str(proj)]))
                with mock.patch.object(Path, "is_dir", denied_is_dir):
                    self.assertIsNone(cli._project_from_tool_args([]))
                with mock.patch.object(cli.subprocess, "run", side_effect=PermissionError("denied")):
                    self.assertIsNone(cli._git_main_root(proj))


if __name__ == "__main__":
    unittest.main()
