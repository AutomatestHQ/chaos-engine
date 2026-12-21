"""Issue #627 shell half: scoped CE surface snapshot + platform hardening.

Offline checks for install.ps1 / install.sh. No network. Verifies:

install.ps1
- curl.exe Application (Get-Command curl.exe -CommandType Application)
- UTF-8 no BOM (UTF8Encoding($false), no BOM in file, Write-ChaosEngineUtf8)
- AppControl test (Test-ChaosEngineAppControlBlocked; WinError 4551/1260 markers)
- Smart App Control detection (VerifiedAndReputablePolicyState)
- SAC skips uv python install
- winget signed python.org CPython or CE-OS-APP-CONTROL-BLOCKED
- scoped CE surface snapshot (Save/Restore-ChaosEngineProjectBytes)
- never delete .chaos-engine-state diagnostics on restore

install.sh
- Homebrew PATH prepend
- Command Line Tools stub guard
- xattr quarantine clear (com.apple.quarantine)
- WSL /mnt match without trailing slash
- tar fallbacks; openssl SHA-256 fallback
- scoped CE surface snapshot
- never delete .chaos-engine-state diagnostics on restore
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALL_PS1 = ROOT / "install.ps1"
INSTALL_SH = ROOT / "install.sh"

CE_SURFACE_MARK = ".chaos-engine"
CE_STATE_DIR = ".chaos-engine-state"

PWSH = shutil.which("pwsh") or shutil.which("powershell")

def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def _extract_sh_python(script: str, func_name: str) -> str:
    """Pull the embedded `python -c '...'` body out of a shell function."""
    match = re.search(func_name + r"\(\) \{.*?-c '\n(.*?)\n' ", script, re.S)
    if match is None:
        raise AssertionError(f"could not extract embedded python from {func_name}")
    return match.group(1)

def _extract_ps1_block(script: str, start_marker: str, end_marker: str) -> str:
    start = script.index(start_marker)
    end = script.index(end_marker, start)
    return script[start:end]

class PowerShellStage0Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ps1 = _read(INSTALL_PS1)

    def test_curl_exe_application(self):
        # Real curl.exe application, not the Windows PowerShell `curl` alias.
        self.assertIn("Get-Command curl.exe -CommandType Application", self.ps1)
        self.assertNotRegex(self.ps1, r"Get-Command curl -ErrorAction")
        self.assertNotRegex(self.ps1, r"Get-Command curl\b(?!\.exe)")

    def test_utf8_no_bom(self):
        # UTF-8 without BOM for everything written; script itself has no BOM.
        self.assertIn("System.Text.UTF8Encoding]::new($false)", self.ps1)
        self.assertNotIn("UTF8Encoding]::new($true)", self.ps1)
        self.assertNotIn("UTF8BOM", self.ps1)
        self.assertNotIn("unicodeFFFE", self.ps1.lower())
        self.assertIn("function Write-ChaosEngineUtf8", self.ps1)
        self.assertIn("Write-ChaosEngineUtf8 $bootstrap", self.ps1)
        self.assertIn("Write-ChaosEngineUtf8 $siblingPath", self.ps1)
        self.assertNotIn("[System.IO.File]::WriteAllText($bootstrap", self.ps1)
        self.assertNotIn("[System.IO.File]::WriteAllText($siblingPath", self.ps1)
        raw = INSTALL_PS1.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), "install.ps1 must be UTF-8 no BOM")
        # No stray BOM anywhere in the file.
        self.assertNotIn(b"\xef\xbb\xbf", raw)

    def test_app_control_test(self):
        # AppControl classification helper + OS code-integrity markers.
        self.assertIn("function Test-ChaosEngineAppControlBlocked", self.ps1)
        for marker in ("4551", "1260", "0x800711C7", "Application Control", "ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION", "ERROR_ACCESS_DISABLED_BY_POLICY", "os error 4551", "os error 1260", ):
            self.assertIn(marker, self.ps1, marker)

    def test_smart_app_control_detection(self):
        self.assertIn("function Test-ChaosEngineSmartAppControl", self.ps1)
        self.assertIn("VerifiedAndReputablePolicyState", self.ps1)
        self.assertIn("CurrentControlSet\\Control\\CI\\Policy", self.ps1)

    def test_sac_skips_uv_python_install(self):
        # Smart App Control: never run `uv python install`; unsigned uv-managed
        # interpreters are blocked. Guard inside Install-ChaosEngineManagedPython.
        self.assertIn("& $Uv python install", self.ps1)  # non-SAC path still exists
        managed = re.search(r"function Install-ChaosEngineManagedPython.*?(?=\nfunction )", self.ps1, re.S)
        self.assertIsNotNone(managed)
        body = managed.group(0)
        self.assertIn("Test-ChaosEngineSmartAppControl", body)
        self.assertRegex(body, r"if \(Test-ChaosEngineSmartAppControl\) \{ return \}")
        # Guard precedes any uv python install invocation in that function.
        self.assertLess(body.index("Test-ChaosEngineSmartAppControl"), body.index("& $Uv python install"))
        # Stage-0 under SAC does not provision uv-managed Python.
        self.assertIn("Install-ChaosEngineSignedPython", self.ps1)

    def test_winget_signed_python_or_app_control_blocked(self):
        self.assertIn("function Install-ChaosEngineSignedPython", self.ps1)
        self.assertIn("function Test-ChaosEngineSignedPython", self.ps1)
        self.assertIn("Get-AuthenticodeSignature", self.ps1)
        self.assertIn("SignatureStatus]::Valid", self.ps1)
        self.assertIn("winget", self.ps1)
        self.assertIn("--accept-source-agreements", self.ps1)
        self.assertIn("--accept-package-agreements", self.ps1)
        self.assertIn("Python.Python.3.14", self.ps1)
        self.assertIn("CE-OS-APP-CONTROL-BLOCKED", self.ps1)
        self.assertIn("UV_PYTHON_PREFERENCE=only-system", self.ps1)
        # CE-OS-APP-CONTROL-BLOCKED is the fail-closed terminal.
        self.assertRegex(self.ps1, r'throw "CE-OS-APP-CONTROL-BLOCKED')

    def test_scoped_ce_surface_snapshot_ps1(self):
        self.assertIn("function Save-ChaosEngineProjectBytes", self.ps1)
        self.assertIn("function Restore-ChaosEngineProjectBytes", self.ps1)
        self.assertIn("function Test-ChaosEngineSurfacePath", self.ps1)
        self.assertIn("$script:ChaosEngineStateDirectory", self.ps1)
        self.assertIn(CE_STATE_DIR, self.ps1)
        self.assertIn(".chaos-engine", self.ps1)
        # Scope is project-root `.chaos-engine*`, not the whole project.
        self.assertRegex(self.ps1, r'StartsWith\("\.chaos-engine"')

    def test_never_delete_chaos_engine_state_diagnostics_on_restore_ps1(self):
        restore = re.search(r"function Restore-ChaosEngineProjectBytes.*?(?=\nfunction )", self.ps1, re.S)
        self.assertIsNotNone(restore)
        body = restore.group(0)
        # `.chaos-engine-state` is excluded from scanning AND from deletion.
        self.assertIn(CE_STATE_DIR, body)
        self.assertIn(r"\.chaos-engine-state", body)
        self.assertRegex(body, r"if \(\$extra -match.*chaos-engine-state.*continue")
        # Save never snapshots .chaos-engine-state.
        save = re.search(r"function Save-ChaosEngineProjectBytes.*?(?=\nfunction )", self.ps1, re.S)
        self.assertIsNotNone(save)
        self.assertIn("Test-ChaosEngineSurfacePath", save.group(0))

class PowerShellSnapshotBehaviorTest(unittest.TestCase):
    """Execute the real PowerShell snapshot functions offline (pwsh)."""

    @unittest.skipUnless(PWSH, "PowerShell not available")
    def test_scoped_snapshot_and_state_preserved(self):
        ps1 = _read(INSTALL_PS1)
        block = _extract_ps1_block(ps1, "# #627 scoped CE surface snapshot", "function Install-ChaosEngineFromBundle")
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "proj"
            (proj / ".chaos-engine" / "harness").mkdir(parents=True)
            snap = Path(td) / "snap"
            snap.mkdir()
            (proj / ".chaos-engine" / "harness" / "x.txt").write_text("a", encoding="utf-8")
            (proj / "AGENTS.md").write_text("user", encoding="utf-8")
            (proj / CE_STATE_DIR).mkdir()
            (proj / CE_STATE_DIR / "install-trace.json").write_text("trace", encoding="utf-8")

            script = block + r"""
Save-ChaosEngineProjectBytes -Project $args[0] -Snap $args[1]
Set-Content -LiteralPath (Join-Path $args[0] ".chaos-engine/harness/x.txt") -Value "b"
Set-Content -LiteralPath (Join-Path $args[0] ".chaos-engine/extra.txt") -Value "x"
Set-Content -LiteralPath (Join-Path $args[0] "AGENTS.md") -Value "changed"
Set-Content -LiteralPath (Join-Path $args[0] ".chaos-engine-state/new-diag.txt") -Value "diag"
Restore-ChaosEngineProjectBytes -Project $args[0] -Snap $args[1]
"""
            sp = Path(td) / "t.ps1"
            sp.write_text(script, encoding="utf-8")
            result = subprocess.run([PWSH, "-NoProfile", "-File", str(sp), str(proj), str(snap)], capture_output=True, text=True, )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual("a", (proj / ".chaos-engine" / "harness" / "x.txt").read_text(encoding="utf-8"))
            self.assertFalse((proj / ".chaos-engine" / "extra.txt").exists())
            # scoped CE surface: user file outside scope untouched
            self.assertEqual("changed", (proj / "AGENTS.md").read_text(encoding="utf-8").strip())
            # .chaos-engine-state diagnostics preserved; new diagnostics not deleted
            self.assertEqual("trace", (proj / CE_STATE_DIR / "install-trace.json").read_text(encoding="utf-8"))
            self.assertEqual("diag", (proj / CE_STATE_DIR / "new-diag.txt").read_text(encoding="utf-8").strip())
            # snapshot scope: nothing outside `.chaos-engine*`, no `.chaos-engine-state`
            snap_names = [p.name for p in snap.rglob("*")]
            self.assertIn("x.txt", snap_names)
            self.assertNotIn("AGENTS.md", snap_names)
            self.assertNotIn("install-trace.json", snap_names)

class ShellStage0Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sh = _read(INSTALL_SH)

    def test_shell_utf8_no_bom(self):
        raw = INSTALL_SH.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\xef\xbb\xbf", raw)

    def test_homebrew_path_prepend(self):
        self.assertIn("prepend_homebrew_path", self.sh)
        self.assertIn("/opt/homebrew/bin", self.sh)
        self.assertIn("/usr/local/bin", self.sh)
        self.assertIn(".linuxbrew/bin", self.sh)
        self.assertIn("brew shellenv", self.sh)
        self.assertRegex(self.sh, r'PATH="\$_brew_bin:\$PATH"')
        # called at startup
        self.assertIn("prepend_homebrew_path\n", self.sh)

    def test_command_line_tools_stub_guard(self):
        self.assertIn("command_line_tools_available", self.sh)
        self.assertIn("xcode-select", self.sh)
        self.assertIn("/Library/Developer/CommandLineTools", self.sh)
        self.assertIn("is_clt_stub", self.sh)
        self.assertIn("/usr/bin/*", self.sh)
        # /usr/bin/python3 fallback requires CLT
        self.assertRegex(self.sh, r"/usr/bin/python3.*command_line_tools_available|command_line_tools_available.*usr/bin/python3")

    def test_xattr_quarantine_clear(self):
        self.assertIn("clear_quarantine", self.sh)
        self.assertIn("com.apple.quarantine", self.sh)
        self.assertIn("xattr", self.sh)
        self.assertIn("xattr -d com.apple.quarantine", self.sh)
        self.assertIn("command -v xattr", self.sh)

    def test_wsl_mnt_match_without_trailing_slash(self):
        # /mnt/<drive> and /mnt/<drive>/... match; no trailing slash required.
        self.assertIn("/mnt/?*", self.sh)
        self.assertNotIn("/mnt/*/)", self.sh)
        self.assertNotIn("/mnt/*/\n", self.sh)

    def test_tar_fallbacks(self):
        self.assertIn("extract_tar", self.sh)
        self.assertIn("tar -xzf", self.sh)
        self.assertIn("tar -xf", self.sh)
        self.assertIn("-m tarfile", self.sh)

    def test_openssl_fallbacks(self):
        self.assertIn("sha256_file", self.sh)
        self.assertIn("sha256sum", self.sh)
        self.assertIn("shasum -a 256", self.sh)
        self.assertIn("openssl dgst -sha256", self.sh)

    def test_scoped_ce_surface_snapshot_sh(self):
        self.assertIn("snapshot_project_bytes", self.sh)
        self.assertIn("restore_project_bytes", self.sh)
        self.assertIn("_ce_scoped", self.sh)
        self.assertIn(CE_STATE_DIR, self.sh)
        self.assertIn("startswith(\".chaos-engine\")", self.sh)

    def test_never_delete_chaos_engine_state_diagnostics_on_restore_sh(self):
        restore = _extract_sh_python(self.sh, "restore_project_bytes")
        self.assertIn(CE_STATE_DIR, restore)
        self.assertNotIn("shutil.rmtree", restore)
        snap = _extract_sh_python(self.sh, "snapshot_project_bytes")
        self.assertIn(CE_STATE_DIR, snap)

class ShellSnapshotBehaviorTest(unittest.TestCase):
    """Execute the embedded snapshot/restore Python offline."""

    @classmethod
    def setUpClass(cls):
        sh = _read(INSTALL_SH)
        cls.snap_body = _extract_sh_python(sh, "snapshot_project_bytes")
        cls.restore_body = _extract_sh_python(sh, "restore_project_bytes")

    def test_scoped_snapshot_and_state_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "proj"
            (proj / ".chaos-engine" / "harness").mkdir(parents=True)
            snap = Path(td) / "snap"
            snap.mkdir()
            (proj / ".chaos-engine" / "harness" / "x.txt").write_text("a", encoding="utf-8")
            (proj / "AGENTS.md").write_text("user", encoding="utf-8")
            (proj / CE_STATE_DIR).mkdir()
            (proj / CE_STATE_DIR / "install-trace.json").write_text("trace", encoding="utf-8")

            subprocess.run([sys.executable, "-c", self.snap_body, str(proj), str(snap)], check=True)

            # snapshot scope: only CE surface; .chaos-engine-state excluded
            snap_names = [p.name for p in snap.rglob("*")]
            self.assertIn("x.txt", snap_names)
            self.assertNotIn("AGENTS.md", snap_names)
            self.assertNotIn("install-trace.json", snap_names)

            # mutate: CE surface + user file + diagnostics
            (proj / ".chaos-engine" / "harness" / "x.txt").write_text("b", encoding="utf-8")
            (proj / ".chaos-engine" / "extra.txt").write_text("x", encoding="utf-8")
            (proj / "AGENTS.md").write_text("changed", encoding="utf-8")
            (proj / CE_STATE_DIR / "new-diag.txt").write_text("diag", encoding="utf-8")

            subprocess.run([sys.executable, "-c", self.restore_body, str(proj), str(snap)], check=True)

            self.assertEqual("a", (proj / ".chaos-engine" / "harness" / "x.txt").read_text(encoding="utf-8"))
            self.assertFalse((proj / ".chaos-engine" / "extra.txt").exists())
            self.assertEqual("changed", (proj / "AGENTS.md").read_text(encoding="utf-8"))
            # never delete .chaos-engine-state diagnostics on restore
            self.assertEqual("trace", (proj / CE_STATE_DIR / "install-trace.json").read_text(encoding="utf-8"))
            self.assertEqual("diag", (proj / CE_STATE_DIR / "new-diag.txt").read_text(encoding="utf-8"))

class ShellSyntaxTest(unittest.TestCase):
    def test_posix_sh_parse(self):
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("no sh")
        result = subprocess.run([sh, "-n", str(INSTALL_SH)], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_powershell_parse(self):
        if not PWSH:
            self.skipTest("no pwsh")
        cmd = ("$errs=$null;" "[void][System.Management.Automation.Language.Parser]::ParseFile(" f"'{INSTALL_PS1}', [ref]$null, [ref]$errs);" "if ($errs) { $errs | ForEach-Object { $_.ToString() }; exit 1 }")
        result = subprocess.run([PWSH, "-NoProfile", "-Command", cmd], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

if __name__ == "__main__":
    unittest.main()
