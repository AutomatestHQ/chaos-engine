"""Regression tests for #1574: pre-TUI progress, curl stall timeouts & non-blocking version resolution."""
from __future__ import annotations
from tests.support import ROOT, _TD, _rt, _wt
import contextlib
import hashlib
import io
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
import unittest
from pathlib import Path
COMMIT_SHA = "a" * 40
INSTALL = ROOT / "install"
INSTALL_SH = ROOT / "install.sh"
INSTALL_PS1 = ROOT / "install.ps1"
def _which(name: str) -> str | None:
 found = shutil.which(name)
 if found:
  return found
 cand = Path.home() / ".local" / "bin" / name
 return str(cand) if cand.is_file() and os.access(cand, os.X_OK) else None
def _run_pty_stderr(args: list[str], cwd: Path, env: dict[str, str], *, timeout: float = 30.0) -> tuple[int, str, str]:
 import pty
 import select
 master, slave = pty.openpty()
 try:
  proc = subprocess.Popen(args, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=slave, close_fds=True)
  os.close(slave)
  chunks: list[bytes] = []
  deadline = time.monotonic() + timeout
  while True:
   remaining = deadline - time.monotonic()
   if remaining <= 0:
    proc.kill()
    break
   ready, _, _ = select.select([master], [], [], min(0.2, remaining))
   if ready:
    try:
     data = os.read(master, 65536)
    except OSError:
     break
    if not data:
     break
    chunks.append(data)
   elif proc.poll() is not None:
    break
  out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout is not None else ""
  if proc.stdout is not None:
   proc.stdout.close()
  rc = proc.wait(timeout=max(1.0, deadline - time.monotonic()))
  return rc, out, b"".join(chunks).decode("utf-8", errors="replace")
 finally:
  with contextlib.suppress(OSError):
   os.close(master)
def _make_stub_tarball(path: Path) -> bytes:
 buf = io.BytesIO()
 boot_py = (
  b"import os, sys\n"
  b"sys.stdout.write(f\"BOOTSTRAP_OK:{os.environ.get('CHAOS_ENGINE_DERIVED_VERSION', '')}:{bool(os.environ.get('CHAOS_ENGINE_STAGE_DIR'))}\\n\")\n"
 )
 vr_trap = b"raise AssertionError('pre-TUI derive_remote_commit_version must not run')\n"
 with tarfile.open(fileobj=buf, mode="w:gz") as tf:
  for rel, body in (("ce-head/installer/bootstrap.py", boot_py), ("ce-head/harness/runtime/version_resolver.py", vr_trap)):
   ti = tarfile.TarInfo(name=rel)
   ti.size = len(body)
   tf.addfile(ti, io.BytesIO(body))
 raw = buf.getvalue()
 path.write_bytes(raw)
 return raw
def _write_fake_curl(bindir: Path, log: Path, *, tgz: Path | None = None, legacy_body: str = "echo LEGACY_OK\n") -> None:
 bindir.mkdir(parents=True, exist_ok=True)
 script = bindir / "curl"
 tgz_q = shlex.quote(str(tgz)) if tgz is not None else "''"
 log_q = shlex.quote(str(log))
 body_q = shlex.quote(legacy_body)
 script.write_text(
  "#!/bin/sh\n"
  f"printf '%s\\n' \"$*\" >> {log_q}\n"
  "out=''\nurl=''\nprev=''\n"
  "for a in \"$@\"; do\n"
  "  if [ \"$prev\" = '-o' ]; then out=$a; prev=''; continue; fi\n"
  "  case \"$a\" in\n"
  "    -o|--proto|--retry|--retry-delay|--connect-timeout|--max-time|--max-filesize|--speed-time|--speed-limit|--proxy|--cacert) prev=$a ;;\n"
  "    https://*) url=$a ;;\n"
  "  esac\n"
  "done\n"
  "case \"$url\" in\n"
  f"  *api.github.com/repos/*/commits/*) printf '{{\"sha\":\"{COMMIT_SHA}\"}}' ;;\n"
  "  *github.com/*/releases/latest/download/chaos-engine-slim-*.tar.gz.sha256) exit 22 ;;\n"
  f"  *codeload.github.com/*/tar.gz/*) cp {tgz_q} \"$out\" ;;\n"
  f"  */install.sh) printf '%s' {body_q} > \"$out\" ;;\n"
  "  */bootstrap.py) printf 'raise SystemExit(0)\\n' > \"$out\" ;;\n"
  "  *) printf 'UNEXPECTED_URL:%s\\n' \"$url\" >&2; exit 99 ;;\n"
  "esac\n"
  "exit 0\n",
  encoding="utf-8",
 )
 script.chmod(0o755)
def _clean_env(bindir: Path, tmp: Path) -> dict[str, str]:
 drop = {
  "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_DERIVED_VERSION",
  "CHAOS_ENGINE_INSTALL_SHA256", "CHAOS_ENGINE_REPO", "CHAOS_ENGINE_REPOSITORY",
  "CHAOS_ENGINE_REF", "CHAOS_ENGINE_BRANCH", "CHAOS_ENGINE_VERSION",
  "CHAOS_ENGINE_STAGE_DIR", "CHAOS_ENGINE_OFFLINE", "CHAOS_ENGINE_SCOPE", "JAVA_HOME",
 }
 env = {k: v for k, v in os.environ.items() if k not in drop}
 env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
 env["CHAOS_ENGINE_NO_NATIVE"] = "1"
 env["CHAOS_ENGINE_NO_INPUT"] = "1"
 env["HOME"] = str(tmp / "home")
 (tmp / "home").mkdir(exist_ok=True)
 return env
class InstallStubProgress1574Tests(unittest.TestCase):
 @unittest.skipIf(os.name == "nt", "POSIX shell & PTY test")
 def test_install_tty_emits_phases_progress_bar_and_stall_timeouts_without_pre_tui_version_api(self) -> None:
  with _TD() as td:
   root = Path(td)
   tgz = root / "src.tgz"
   _make_stub_tarball(tgz)
   log = root / "curl.log"
   bindir = root / "bin"
   _write_fake_curl(bindir, log, tgz=tgz)
   env = _clean_env(bindir, root)
   rc, out, err = _run_pty_stderr(["sh", str(INSTALL)], root, env)
   self.assertEqual(0, rc, err + out)
   self.assertIn("BOOTSTRAP_OK::True", out)
   for phase in (
    "ChaosEngine: resolving ",
    "ChaosEngine: downloading ",
    "ChaosEngine: extracting installer payload",
    "ChaosEngine: launching installer",
   ):
    self.assertIn(phase, err, err)
   self.assertLess(err.index("ChaosEngine: resolving "), err.index("ChaosEngine: downloading "))
   self.assertLess(err.index("ChaosEngine: downloading "), err.index("ChaosEngine: extracting installer payload"))
   self.assertLess(err.index("ChaosEngine: extracting installer payload"), err.index("ChaosEngine: launching installer"))
   calls = _rt(log).splitlines()
   self.assertEqual(3, len(calls), calls)
   self.assertIn("/commits/main", calls[0])
   for flag in ("--proto =https", "--tlsv1.2", "-fsSL", "--connect-timeout 10", "--max-time 15", "--speed-time 10", "--speed-limit 1024"):
    self.assertIn(flag, calls[0], calls[0])
   self.assertIn(f"chaos-engine-slim-{COMMIT_SHA}.tar.gz.sha256", calls[1])
   self.assertIn(f"codeload.github.com/AutomatestHQ/chaos-engine/tar.gz/{COMMIT_SHA}", calls[2])
   for flag in ("--proto =https", "--tlsv1.2", "-fL --progress-bar", "--connect-timeout 15", "--speed-time 20", "--speed-limit 10240", "--retry 2", "--max-time 120", "--max-filesize 67108864"):
    self.assertIn(flag, calls[2], calls[2])
   self.assertNotIn("-fsSL", calls[2], calls[2])
 @unittest.skipIf(os.name == "nt", "POSIX shell & PTY test")
 def test_install_preserves_derived_version_override_and_silences_quiet_json_non_tty(self) -> None:
  with _TD() as td:
   root = Path(td)
   tgz = root / "src.tgz"
   _make_stub_tarball(tgz)
   log = root / "curl.log"
   bindir = root / "bin"
   _write_fake_curl(bindir, log, tgz=tgz)
   env = _clean_env(bindir, root)
   env["CHAOS_ENGINE_DERIVED_VERSION"] = "2.20270101.7"
   res = subprocess.run(["sh", str(INSTALL)], cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(0, res.returncode, res.stderr + res.stdout)
   self.assertEqual("", res.stderr, res.stderr)
   self.assertIn("BOOTSTRAP_OK:2.20270101.7:True", res.stdout)
   calls = _rt(log).splitlines()
   self.assertEqual(3, len(calls), calls)
   self.assertIn("-fsSL", calls[2])
   self.assertNotIn("--progress-bar", calls[2])
   self.assertIn("--connect-timeout 15 --speed-time 20 --speed-limit 10240", calls[2])
   for label, extra_args, extra_env in (
    ("quiet-flag", ["--quiet"], {}),
    ("short-q", ["-q"], {}),
    ("json-flag", ["--json"], {}),
    ("quiet-env", [], {"CHAOS_ENGINE_QUIET": "1"}),
    ("json-env", [], {"CHAOS_ENGINE_JSON": "1"}),
   ):
    log.unlink(missing_ok=True)
    case_env = {**_clean_env(bindir, root), **extra_env}
    rc, out, err = _run_pty_stderr(["sh", str(INSTALL), *extra_args], root, case_env)
    self.assertEqual(0, rc, f"{label}: {err}{out}")
    self.assertEqual("", err, f"{label}: unexpected stderr: {err!r}")
    case_calls = _rt(log).splitlines()
    self.assertEqual(3, len(case_calls), f"{label}: {case_calls}")
    self.assertIn("-fsSL", case_calls[2], label)
    self.assertNotIn("--progress-bar", case_calls[2], label)
 @unittest.skipIf(os.name == "nt", "POSIX shell & PTY test")
 def test_install_legacy_fallback_progress_stall_flags_and_sha256_gate(self) -> None:
  with _TD() as td:
   root = Path(td)
   legacy_body = "echo LEGACY_OK\n"
   digest = hashlib.sha256(legacy_body.encode("utf-8")).hexdigest()
   log = root / "curl.log"
   bindir = root / "bin"
   _write_fake_curl(bindir, log, legacy_body=legacy_body)
   env = {**_clean_env(bindir, root), "CHAOS_ENGINE_INSTALL_SHA256": digest}
   rc, out, err = _run_pty_stderr(["sh", str(INSTALL)], root, env)
   self.assertEqual(0, rc, err + out)
   self.assertIn("LEGACY_OK", out)
   self.assertIn("ChaosEngine: downloading ", err)
   self.assertIn("ChaosEngine: launching installer", err)
   call = _rt(log).splitlines()[0]
   self.assertIn("-fL --progress-bar", call)
   self.assertIn("--connect-timeout 15 --speed-time 20 --speed-limit 10240", call)
   log.unlink(missing_ok=True)
   res_pipe = subprocess.run(["sh", str(INSTALL)], cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(0, res_pipe.returncode, res_pipe.stderr + res_pipe.stdout)
   self.assertEqual("", res_pipe.stderr)
   call_pipe = _rt(log).splitlines()[0]
   self.assertIn("-fsSL", call_pipe)
   self.assertNotIn("--progress-bar", call_pipe)
   bad_env = {**_clean_env(bindir, root), "CHAOS_ENGINE_INSTALL_SHA256": "0" * 64}
   res_bad = subprocess.run(["sh", str(INSTALL)], cwd=root, env=bad_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(1, res_bad.returncode)
   self.assertIn("SHA-256 mismatch", res_bad.stderr)
 @unittest.skipIf(os.name == "nt", "POSIX shell & PTY test")
 def test_install_sh_tty_progress_bar_stall_timeouts_and_quiet_silence(self) -> None:
  with _TD() as td:
   root = Path(td)
   proj = root / "proj"
   proj.mkdir()
   wrapper = root / "install.sh"
   wrapper.write_bytes(INSTALL_SH.read_bytes())
   wrapper.chmod(0o755)
   log = root / "curl.log"
   bindir = root / "bin"
   _write_fake_curl(bindir, log)
   env = _clean_env(bindir, root)
   rc, _out, err = _run_pty_stderr(["sh", str(wrapper)], proj, env)
   self.assertEqual(0, rc, err)
   for phase in (
    "ChaosEngine: starting user-scoped installation",
    "ChaosEngine: resolving ",
    "ChaosEngine: downloading installer bootstrap...",
    "ChaosEngine: launching installer...",
   ):
    self.assertIn(phase, err, err)
   call_tty = _rt(log).splitlines()[0]
   self.assertIn("-fL --progress-bar", call_tty)
   self.assertIn("--proto =https --tlsv1.2", call_tty)
   self.assertIn("--connect-timeout 15 --max-time 120 --speed-time 20 --speed-limit 10240", call_tty)
   log.unlink(missing_ok=True)
   ca = root / "corp-ca.pem"
   _wt(ca, "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n")
   res_pipe = subprocess.run(
    ["sh", str(wrapper)],
    cwd=proj,
    env={**env, "HTTPS_PROXY": "http://proxy.example:3128", "SSL_CERT_FILE": str(ca)},
    stdin=subprocess.DEVNULL,
    capture_output=True,
    text=True,
    timeout=30,
    check=False,
   )
   self.assertEqual(0, res_pipe.returncode, res_pipe.stderr + res_pipe.stdout)
   self.assertNotIn("ChaosEngine: resolving ", res_pipe.stderr)
   self.assertNotIn("ChaosEngine: launching installer...", res_pipe.stderr)
   call_pipe = _rt(log).splitlines()[0]
   self.assertIn("-fsSL", call_pipe)
   self.assertNotIn("--progress-bar", call_pipe)
   self.assertIn("--proto =https --tlsv1.2", call_pipe)
   self.assertIn("--connect-timeout 15 --max-time 120 --speed-time 20 --speed-limit 10240", call_pipe)
   self.assertIn("--proxy http://proxy.example:3128", call_pipe)
   self.assertIn(f"--cacert {ca}", call_pipe)
   for extra_args, extra_env in (
    (["--quiet"], {}),
    (["-q"], {}),
    (["--json"], {}),
    ([], {"CHAOS_ENGINE_QUIET": "1"}),
    ([], {"CHAOS_ENGINE_JSON": "1"}),
   ):
    log.unlink(missing_ok=True)
    rc_q, _out_q, err_q = _run_pty_stderr(["sh", str(wrapper), *extra_args], proj, {**env, **extra_env})
    self.assertEqual(0, rc_q, err_q)
    self.assertEqual("", err_q, err_q)
    call_q = _rt(log).splitlines()[0]
    self.assertIn("-fsSL", call_q)
    self.assertNotIn("--progress-bar", call_q)
 def test_polyglot_powershell_and_install_ps1_parity(self) -> None:
  raw_install = INSTALL.read_bytes()
  self.assertNotIn(b"\r\n", raw_install)
  install_txt = raw_install.decode("utf-8")
  self.assertNotIn("derive_remote_commit_version", install_txt)
  self.assertIn("_cePhase", install_txt)
  self.assertIn("-TimeoutSec 20", install_txt)
  self.assertIn("[Console]::IsErrorRedirected", install_txt)
  self.assertIn("--tries=3", install_txt)
  ps1_raw = INSTALL_PS1.read_bytes()
  self.assertFalse(ps1_raw.startswith(b"\xef\xbb\xbf"))
  ps1_txt = ps1_raw.decode("utf-8")
  for needle in ("Test-ChaosEngineStage0Tty", "--progress-bar", "--speed-time", "--speed-limit", "10240", "-TimeoutSec 20", "extracting uv runtime...", "launching installer..."):
   self.assertIn(needle, ps1_txt, needle)
  if os.name != "nt":
   for script_path in (INSTALL, INSTALL_SH):
    chk = subprocess.run(["sh", "-n", str(script_path)], capture_output=True, text=True, check=False)
    self.assertEqual(0, chk.returncode, f"{script_path.name}: {chk.stderr}")
  pwsh = _which("pwsh") or _which("powershell")
  if pwsh is None:
   self.skipTest("pwsh not available")
  ps_base = [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
  ps_drop = {
   "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_OFFLINE",
   "CHAOS_ENGINE_INSTALL_SHA256", "CHAOS_ENGINE_REPO", "CHAOS_ENGINE_REPOSITORY",
   "CHAOS_ENGINE_REF", "CHAOS_ENGINE_BRANCH", "CHAOS_ENGINE_VERSION",
  }
  clean_ps_env = {k: v for k, v in os.environ.items() if k not in ps_drop}
  clean_ps_env["POWERSHELL_UPDATECHECK"] = "Off"
  clean_ps_env["POWERSHELL_TELEMETRY_OPTOUT"] = "1"
  with _TD() as td:
   root = Path(td)
   d1 = root / "check.ps1"
   _wt(
    d1,
    "Set-StrictMode -Version Latest\n"
    "$ErrorActionPreference = 'Stop'\n"
    "foreach ($p in @($args[0], $args[1])) {\n"
    "  $tokens = $null; $errs = $null\n"
    "  [void][System.Management.Automation.Language.Parser]::ParseInput([IO.File]::ReadAllText($p), [ref]$tokens, [ref]$errs)\n"
    "  if ($errs.Count -gt 0) { throw \"Parse error in $p\" }\n"
    "}\n"
    ". $args[1] -ParseOnly\n"
    "$r0 = Test-ChaosEngineStage0Tty\n"
    "$Quiet = $true; $rq = Test-ChaosEngineStage0Tty; $Quiet = $false\n"
    "$Json = $true; $rj = Test-ChaosEngineStage0Tty; $Json = $false\n"
    "$env:CHAOS_ENGINE_QUIET = '1'; $req = Test-ChaosEngineStage0Tty; $env:CHAOS_ENGINE_QUIET = $null\n"
    "$env:CHAOS_ENGINE_JSON = '1'; $rej = Test-ChaosEngineStage0Tty; $env:CHAOS_ENGINE_JSON = $null\n"
    "Write-Output \"STATES=$r0,$rq,$rj,$req,$rej\"\n",
   )
   res = subprocess.run([*ps_base, str(d1), str(INSTALL), str(INSTALL_PS1)], env=clean_ps_env, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(0, res.returncode, res.stderr + res.stdout)
   self.assertIn("STATES=False,False,False,False,False", res.stdout)
   d2 = root / "exec.ps1"
   _wt(
    d2,
    "$ErrorActionPreference = 'Stop'\n"
    "function Invoke-WebRequest { param($Uri, $TimeoutSec, [switch]$UseBasicParsing)\n"
    "  if ($TimeoutSec -ne 20) { throw \"expected TimeoutSec 20, got $TimeoutSec\" }\n"
    "  return [pscustomobject]@{ RawContentStream = $null; Content = 'Write-Output \"PS_STUB_LAUNCHED\"' }\n"
    "}\n"
    "$env:CHAOS_ENGINE_NO_NATIVE = '1'\n"
    "$script = [IO.File]::ReadAllText($args[0])\n"
    "$pass = @(if ($args.Count -gt 1) { $args[1..($args.Count - 1)] })\n"
    "& ([scriptblock]::Create($script)) @pass\n",
   )
   res2 = subprocess.run([*ps_base, str(d2), str(INSTALL), "-Quiet"], env=clean_ps_env, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(0, res2.returncode, res2.stderr + res2.stdout)
   self.assertIn("PS_STUB_LAUNCHED", res2.stdout)
   self.assertEqual("", res2.stderr, res2.stderr)
   if os.name != "nt":
    rc_st, out_st, err_st = _run_pty_stderr([*ps_base, str(d1), str(INSTALL), str(INSTALL_PS1)], root, clean_ps_env)
    self.assertEqual(0, rc_st, err_st + out_st)
    self.assertIn("STATES=True,False,False,False,False", out_st)
    curl_log = root / "ps-curl.log"
    fake_curl = root / "fake-curl.sh"
    _wt(fake_curl, f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {shlex.quote(str(curl_log))}\nexit 0\n")
    fake_curl.chmod(0o755)
    d3 = root / "curl_dl.ps1"
    _wt(
     d3,
     "Set-StrictMode -Version Latest\n"
     "$ErrorActionPreference = 'Stop'\n"
     ". $args[0] -ParseOnly\n"
     "$fake = $args[1]\n"
     "function Get-Command { param($Name, $CommandType, $ErrorAction)\n"
     "  if ($Name -eq 'curl.exe') { return [pscustomobject]@{ Source = $fake } }\n"
     "  return Microsoft.PowerShell.Core\\Get-Command @PSBoundParameters\n"
     "}\n"
     "$env:HTTPS_PROXY = 'http://corp.example:8080'\n"
     "$env:CHAOS_ENGINE_CA_BUNDLE = '/tmp/ca.pem'\n"
     "$env:CHAOS_ENGINE_FIXTURE_ORIGIN = ''\n"
     "$ok1 = Invoke-ChaosEngineCurlDownload 'https://example.test/b.py' '/tmp/out1.py'\n"
     "$Quiet = $true\n"
     "$ok2 = Invoke-ChaosEngineCurlDownload 'https://example.test/b.py' '/tmp/out2.py'\n"
     "Write-Output \"CURL_OK=$ok1,$ok2\"\n",
    )
    rc_dl, out_dl, err_dl = _run_pty_stderr([*ps_base, str(d3), str(INSTALL_PS1), str(fake_curl)], root, clean_ps_env)
    self.assertEqual(0, rc_dl, err_dl + out_dl)
    self.assertIn("CURL_OK=True,True", out_dl)
    dl_calls = _rt(curl_log).splitlines()
    self.assertEqual(2, len(dl_calls), dl_calls)
    for flag in ("-fL --progress-bar", "--connect-timeout 15", "--speed-time 20", "--speed-limit 10240", "--max-time 120", "--proxy http://corp.example:8080", "--cacert /tmp/ca.pem", "--proto =https --tlsv1.2"):
     self.assertIn(flag, dl_calls[0], dl_calls[0])
    self.assertNotIn("-fsSL", dl_calls[0])
    self.assertIn("-fsSL", dl_calls[1])
    self.assertNotIn("--progress-bar", dl_calls[1])
    self.assertIn("--speed-time 20 --speed-limit 10240", dl_calls[1])
    rc_tty, out_tty, err_tty = _run_pty_stderr([*ps_base, str(d2), str(INSTALL)], root, clean_ps_env)
    self.assertEqual(0, rc_tty, err_tty + out_tty)
    self.assertIn("PS_STUB_LAUNCHED", out_tty)
    self.assertIn("ChaosEngine: resolving ", err_tty)
    self.assertIn("ChaosEngine: downloading ", err_tty)
    self.assertIn("ChaosEngine: launching installer", err_tty)
    for ps_flags, ps_env in (
     (["-q"], {}),
     (["-Quiet"], {}),
     (["--quiet"], {}),
     (["-Json"], {}),
     (["--json"], {}),
     ([], {"CHAOS_ENGINE_QUIET": "1"}),
     ([], {"CHAOS_ENGINE_JSON": "1"}),
    ):
     rc_q, out_q, err_q = _run_pty_stderr([*ps_base, str(d2), str(INSTALL), *ps_flags], root, {**clean_ps_env, **ps_env})
     self.assertEqual(0, rc_q, f"{ps_flags}/{ps_env}: {err_q}{out_q}")
     self.assertIn("PS_STUB_LAUNCHED", out_q)
     self.assertEqual("", err_q, f"{ps_flags}/{ps_env}: {err_q!r}")

 def test_narrow_69col_piped_pty_exports_columns_and_forwards_default_main_branch(self) -> None:
  """T1-01/T1-02/T1-04: piped `install | sh` at 69 cols never wraps curl progress or drops `--branch main`."""
  if os.name == "nt":
   self.skipTest("POSIX PTY test")
  import fcntl, pty, select, struct, tarfile as _tf, tempfile as _tmpf, termios
  repo_root = Path(__file__).resolve().parents[2]
  with _tmpf.TemporaryDirectory() as td:
   tmp = Path(td)
   bin_dir = tmp / "bin"
   bin_dir.mkdir()
   cols_log = tmp / "curl_cols.log"
   args_log = tmp / "bootstrap_args.log"
   fake_tgz = tmp / "payload.tgz"
   stage_src = tmp / "src_tree" / "chaos-engine-main"
   (stage_src / "installer").mkdir(parents=True)
   (stage_src / "installer" / "bootstrap.py").write_text(
    "import pathlib, sys\n"
    f"pathlib.Path({str(args_log)!r}).write_text(' '.join(sys.argv[1:]), encoding='utf-8')\n",
    encoding="utf-8",
   )
   with _tf.open(fake_tgz, "w:gz") as tf:
    tf.add(stage_src, arcname="chaos-engine-main")
   fake_curl = bin_dir / "curl"
   fake_curl.write_text(
    "#!/bin/sh\n"
    f"printf '%s|%s\\n' \"${{COLUMNS:-UNSET}}\" \"$*\" >> {str(cols_log)!r}\n"
    "out=''\n"
    "while [ $# -gt 0 ]; do\n"
    "  if [ \"$1\" = '-o' ]; then out=\"$2\"; shift 2; continue; fi\n"
    "  url=\"$1\"; shift\n"
    "done\n"
    "case \"$url\" in\n"
    "  *api.github.com*) printf '{\"sha\":\"bd400ddd8552f2f292d144d6a94429365a999f5f\"}\\n' ;;\n"
    f"  *) cp {str(fake_tgz)!r} \"$out\" ;;\n"
    "esac\n",
    encoding="utf-8",
   )
   fake_curl.chmod(0o755)
   master_fd, slave_fd = pty.openpty()
   try:
    fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 38, 69, 0, 0))
    env = {k: v for k, v in os.environ.items() if k not in {"COLUMNS", "CHAOS_ENGINE_REF", "CHAOS_ENGINE_BRANCH"}}
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["CHAOS_ENGINE_NO_NATIVE"] = "1"
    env["TERM"] = "tmux-256color"
    proc = subprocess.Popen(
     ["sh", "-s", "--", "--scope", "user"],
     stdin=subprocess.PIPE,
     stdout=slave_fd,
     stderr=slave_fd,
     env=env,
     close_fds=True,
    )
    os.close(slave_fd)
    slave_fd = -1
    assert proc.stdin is not None
    proc.stdin.write((repo_root / "install").read_bytes())
    proc.stdin.close()
    captured = bytearray()
    while True:
     rlist, _, _ = select.select([master_fd], [], [], 5.0)
     if not rlist:
      break
     try:
      chunk = os.read(master_fd, 4096)
     except OSError:
      break
     if not chunk:
      break
     captured.extend(chunk)
    rc = proc.wait(timeout=10)
   finally:
    if slave_fd >= 0:
     os.close(slave_fd)
    os.close(master_fd)
   self.assertEqual(rc, 0, captured.decode("utf-8", "replace"))
   out_lines = [ln.rstrip("\r") for ln in captured.decode("utf-8", "replace").splitlines() if ln.strip()]
   for ln in out_lines:
    self.assertLessEqual(len(ln), 68, f"Stage-0 line exceeded width-1 (68) on 69-col PTY: {ln!r}")
   curl_invocations = cols_log.read_text(encoding="utf-8")
   self.assertIn("69|", curl_invocations)
   self.assertIn("--progress-bar", curl_invocations)
   forwarded = args_log.read_text(encoding="utf-8")
   self.assertIn("--branch main", forwarded)

 def test_stage1_resolve_latest_reuses_verified_stage_meta_with_zero_http(self) -> None:
  """T1-03: Stage-1 resolve_latest() reuses verified .ce-stage-meta.json with 0 GitHub API calls."""
  import hashlib as _hl, importlib.util as _ilu, json as _json, tempfile as _tmpf
  repo_root = Path(__file__).resolve().parents[2]
  spec = _ilu.spec_from_file_location("ce_bootstrap_t103", repo_root / "installer" / "bootstrap.py")
  assert spec and spec.loader
  mod = _ilu.module_from_spec(spec)
  spec.loader.exec_module(mod)
  with _tmpf.TemporaryDirectory() as td:
   stage = Path(td)
   payload = b"verified-stage0-tarball-bytes"
   sha = _hl.sha256(payload).hexdigest()
   (stage / "src.tgz").write_bytes(payload)
   commit = "bd400ddd8552f2f292d144d6a94429365a999f5f"
   (stage / ".ce-stage-meta.json").write_text(
    _json.dumps({"repo": "AutomatestHQ/chaos-engine", "ref": "main", "commit": commit, "sha256": sha}),
    encoding="utf-8",
   )
   def _forbidden_opener(*_a, **_kw):
    raise AssertionError("resolve_latest made redundant HTTP call despite verified .ce-stage-meta.json")
   old_stage = os.environ.get("CHAOS_ENGINE_STAGE_DIR")
   os.environ["CHAOS_ENGINE_STAGE_DIR"] = str(stage)
   try:
    got_commit, got_ref = mod.resolve_latest("AutomatestHQ/chaos-engine", "main", opener=_forbidden_opener)
    self.assertEqual(got_commit, commit)
    self.assertEqual(got_ref, "main")
    got_commit2, got_ref2 = mod.resolve_latest("AutomatestHQ/chaos-engine", None, opener=_forbidden_opener)
    self.assertEqual(got_commit2, commit)
    self.assertEqual(got_ref2, "main")
   finally:
    if old_stage is None:
     os.environ.pop("CHAOS_ENGINE_STAGE_DIR", None)
    else:
     os.environ["CHAOS_ENGINE_STAGE_DIR"] = old_stage


if __name__ == "__main__":
 unittest.main()
