"""Regression tests for #1575: slim installer payload tarball, SHA-256 verification & fallback."""
from __future__ import annotations
import ast, hashlib, io, os, re, shlex, subprocess, tarfile, unittest, urllib.parse
from pathlib import Path
from tests.support import ROOT, _TD, _rt, load_path_mod

BSP = load_path_mod(ROOT / "scripts" / "ci" / "build_slim_payload.py", "ce_build_slim_payload_1575")
INSTALL = ROOT / "install"
RELEASE_DAILY = ROOT / ".github" / "workflows" / "release-daily.yml"
COMMIT_SHA = "b" * 40


def _make_stub_tgz(path: Path, marker: str) -> bytes:
 buf = io.BytesIO()
 boot_py = (
  f"import os, sys\nsys.stdout.write('BOOT:{marker}:' + str(bool(os.environ.get('CHAOS_ENGINE_STAGE_DIR'))) + '\\n')\n"
 ).encode("utf-8")
 with tarfile.open(fileobj=buf, mode="w:gz") as tf:
  for rel, body in (
   (f"chaos-engine-{COMMIT_SHA}/installer/bootstrap.py", boot_py),
   (f"chaos-engine-{COMMIT_SHA}/VERSION", b"2.20270101.7\n"),
  ):
   ti = tarfile.TarInfo(name=rel)
   ti.size = len(body)
   tf.addfile(ti, io.BytesIO(body))
 raw = buf.getvalue()
 path.write_bytes(raw)
 return raw


def _logged_hosts(calls: list[str]) -> list[str]:
 hosts: list[str] = []
 for line in calls:
  for tok in shlex.split(line):
   if tok.startswith("https://"):
    h = urllib.parse.urlparse(tok).hostname
    if h:
     hosts.append(h)
 return hosts


def _write_fake_curl(
 bindir: Path,
 log: Path,
 *,
 slim_sha_text: str | None = None,
 slim_tgz: Path | None = None,
 slim_tar_exit: int | None = None,
 codeload_tgz: Path | None = None,
) -> None:
 bindir.mkdir(parents=True, exist_ok=True)
 script = bindir / "curl"
 log_q = shlex.quote(str(log))
 slim_q = shlex.quote(str(slim_tgz)) if slim_tgz is not None else "''"
 full_q = shlex.quote(str(codeload_tgz)) if codeload_tgz is not None else "''"
 if slim_sha_text is None:
  sha_arm = "  *releases/latest/download/chaos-engine-slim-*.tar.gz.sha256) exit 22 ;;\n"
 else:
  sha_arm = f"  *releases/latest/download/chaos-engine-slim-*.tar.gz.sha256) printf '%s\\n' {shlex.quote(slim_sha_text)} ;;\n"
 if slim_tar_exit is not None:
  tar_arm = f"  *releases/latest/download/chaos-engine-slim-*.tar.gz) exit {int(slim_tar_exit)} ;;\n"
 elif slim_tgz is None:
  tar_arm = "  *releases/latest/download/chaos-engine-slim-*.tar.gz) exit 22 ;;\n"
 else:
  tar_arm = f"  *releases/latest/download/chaos-engine-slim-*.tar.gz) cp {slim_q} \"$out\" ;;\n"
 script.write_text(
  "#!/bin/sh\n"
  f"printf '%s\\n' \"$*\" >> {log_q}\n"
  "out=''\nurl=''\nprev=''\n"
  "for a in \"$@\"; do\n"
  "  if [ \"$prev\" = '-o' ]; then out=$a; prev=''; continue; fi\n"
  "  case \"$a\" in\n"
  "    -o|--proto|--retry|--connect-timeout|--max-time|--max-filesize|--speed-time|--speed-limit) prev=$a ;;\n"
  "    https://*) url=$a ;;\n"
  "  esac\n"
  "done\n"
  "case \"$url\" in\n"
  f"  *api.github.com/repos/*/commits/*) printf '{{\"sha\":\"{COMMIT_SHA}\"}}' ;;\n"
  + sha_arm
  + tar_arm
  + f"  *codeload.github.com/*/tar.gz/*) cp {full_q} \"$out\" ;;\n"
  + "  *) printf 'UNEXPECTED_URL:%s\\n' \"$url\" >&2; exit 99 ;;\n"
  + "esac\nexit 0\n",
  encoding="utf-8",
 )
 script.chmod(0o755)


def _clean_env(bindir: Path, tmp: Path) -> dict[str, str]:
 drop = {
  "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_DERIVED_VERSION",
  "CHAOS_ENGINE_INSTALL_SHA256", "CHAOS_ENGINE_REPO", "CHAOS_ENGINE_REPOSITORY",
  "CHAOS_ENGINE_REF", "CHAOS_ENGINE_BRANCH", "CHAOS_ENGINE_VERSION",
  "CHAOS_ENGINE_STAGE_DIR", "CHAOS_ENGINE_OFFLINE", "CHAOS_ENGINE_SCOPE",
 }
 env = {k: v for k, v in os.environ.items() if k not in drop}
 env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
 env["CHAOS_ENGINE_NO_NATIVE"] = "1"
 env["CHAOS_ENGINE_NO_INPUT"] = "1"
 env["HOME"] = str(tmp / "home")
 (tmp / "home").mkdir(exist_ok=True)
 return env


class SlimInstallerPayload1575Test(unittest.TestCase):
 def test_allowlist_matches_install_script_and_excludes_tests_docs_evals_with_size_reduction(self) -> None:
  inst_txt = _rt(INSTALL)
  m = re.search(r"w,ex,mm,mf,mt,px=(\([^)]+\)),(\{[^}]+\}),", inst_txt)
  self.assertIsNotNone(m, "could not parse install allowlist")
  assert m is not None
  inst_prefixes = ast.literal_eval(m.group(1))
  inst_exact = ast.literal_eval(m.group(2))
  self.assertEqual(BSP.ALLOWLIST_PREFIXES, inst_prefixes)
  self.assertEqual(BSP.ALLOWLIST_EXACT, frozenset(inst_exact))

  head_sha = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
  with _TD() as td:
   # Non-existent commit SHA against git repo must fail closed (never package unverified tree)
   with self.assertRaises(ValueError):
    BSP.build_slim_payload(ROOT, "0" * 40, Path(td) / BSP.slim_archive_name("0" * 40))

   out1 = Path(td) / BSP.slim_archive_name(head_sha)
   out2 = Path(td) / "second" / BSP.slim_archive_name(head_sha)
   r1 = BSP.build_slim_payload(ROOT, head_sha, out1)
   r2 = BSP.build_slim_payload(ROOT, head_sha, out2)
   self.assertTrue(r1["ok"])
   self.assertEqual(r1["sha256"], r2["sha256"], "slim tarball must be deterministic")
   self.assertEqual(r1["sha256"], BSP.verify_slim_payload(out1, Path(str(r1["sha256File"]))))

   with tarfile.open(out1, "r:gz") as tf:
    names = tf.getnames()
   self.assertTrue(names)
   prefix = f"chaos-engine-{head_sha}/"
   rels = [n.removeprefix(prefix) for n in names]
   self.assertTrue(all(n.startswith(prefix) for n in names))
   for rel in rels:
    self.assertTrue(BSP.is_allowlisted_relative(rel), rel)
    self.assertFalse(rel.startswith("tests/"), rel)
    self.assertFalse(rel.startswith("evals/"), rel)
    if rel.startswith("docs/"):
     self.assertEqual(rel, "docs/brand/palette.json")
   for req in BSP.REQUIRED_MEMBERS:
    self.assertIn(req, rels)

   full_tar = Path(td) / "full.tar.gz"
   subprocess.check_call(["git", "-C", str(ROOT), "archive", "--format=tar.gz", "-o", str(full_tar), "HEAD"])
   full_size = full_tar.stat().st_size
   slim_size = out1.stat().st_size
   with tarfile.open(full_tar, "r:gz") as ftf:
    full_members = [m for m in ftf.getmembers() if m.isfile()]
   full_raw = sum(m.size for m in full_members)
   gz_reduction = 1.0 - (slim_size / full_size)
   raw_reduction = 1.0 - (int(r1["rawBytes"]) / full_raw)
   file_reduction = 1.0 - (len(rels) / len(full_members))
   self.assertGreaterEqual(gz_reduction, 0.35, f"expected >=35% compressed reduction, got {gz_reduction:.1%} ({slim_size}/{full_size})")
   self.assertLessEqual(gz_reduction, 0.65, f"unexpected compressed reduction {gz_reduction:.1%} ({slim_size}/{full_size})")
   self.assertGreaterEqual(raw_reduction, 0.38, f"expected >=38% raw reduction, got {raw_reduction:.1%} ({r1['rawBytes']}/{full_raw})")
   self.assertGreaterEqual(file_reduction, 0.45, f"expected >=45% fewer files, got {file_reduction:.1%} ({len(rels)}/{len(full_members)})")

   # Fail-closed verify_slim_payload on tampered archive & wrong sidecar name
   tampered = Path(td) / "tampered.tar.gz"
   tampered.write_bytes(out1.read_bytes() + b"x")
   with self.assertRaises(ValueError):
    BSP.verify_slim_payload(tampered, Path(str(r1["sha256File"])), expected_name=out1.name)
   bad_sidecar = Path(td) / "bad.sha256"
   bad_sidecar.write_text(f"{r1['sha256']}  wrong-name.tar.gz\n", encoding="utf-8")
   with self.assertRaises(ValueError):
    BSP.verify_slim_payload(out1, bad_sidecar)
   bare_sidecar = Path(td) / "bare.sha256"
   bare_sidecar.write_text(f"{r1['sha256']}\n", encoding="utf-8")
   with self.assertRaises(ValueError):
    BSP.verify_slim_payload(out1, bare_sidecar)

 @unittest.skipIf(os.name == "nt", "POSIX shell installer E2E")
 def test_install_uses_verified_slim_payload_fails_closed_on_mismatch_and_falls_back_on_404(self) -> None:
  with _TD() as td:
   root = Path(td)
   slim_tgz = root / "slim.tgz"
   full_tgz = root / "full.tgz"
   slim_raw = _make_stub_tgz(slim_tgz, "SLIM")
   _make_stub_tgz(full_tgz, "CODELOAD")
   slim_sha = hashlib.sha256(slim_raw).hexdigest()
   slim_name = BSP.slim_archive_name(COMMIT_SHA)

   # 1. Valid slim payload + matching SHA-256: uses slim, skips codeload completely
   log1 = root / "curl1.log"
   bin1 = root / "bin1"
   _write_fake_curl(bin1, log1, slim_sha_text=f"{slim_sha}  {slim_name}", slim_tgz=slim_tgz, codeload_tgz=full_tgz)
   res1 = subprocess.run(["sh", str(INSTALL)], cwd=root, env=_clean_env(bin1, root), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(0, res1.returncode, res1.stderr + res1.stdout)
   self.assertIn("BOOT:SLIM:True", res1.stdout)
   calls1 = _rt(log1).splitlines()
   self.assertEqual(3, len(calls1), calls1)
   self.assertIn(f"{slim_name}.sha256", calls1[1])
   self.assertIn(slim_name, calls1[2])
   self.assertNotIn("codeload.github.com", _logged_hosts(calls1), calls1)

   # 2. Tampered slim tarball (SHA-256 mismatch): MUST fail closed, never extract or fall back
   log2 = root / "curl2.log"
   bin2 = root / "bin2"
   _write_fake_curl(bin2, log2, slim_sha_text=f"{'0' * 64}  {slim_name}", slim_tgz=slim_tgz, codeload_tgz=full_tgz)
   res2 = subprocess.run(["sh", str(INSTALL)], cwd=root, env=_clean_env(bin2, root), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(1, res2.returncode, res2.stderr + res2.stdout)
   self.assertIn("SHA-256 mismatch", res2.stderr)
   self.assertNotIn("BOOT:", res2.stdout)
   self.assertNotIn("codeload.github.com", _logged_hosts(_rt(log2).splitlines()))

   # 3. Missing slim payload (404 on fork/unbuilt branch/custom CHAOS_ENGINE_REF): automatic fallback to codeload
   log3 = root / "curl3.log"
   bin3 = root / "bin3"
   _write_fake_curl(bin3, log3, slim_sha_text=None, slim_tgz=None, codeload_tgz=full_tgz)
   env3 = {**_clean_env(bin3, root), "CHAOS_ENGINE_REPO": "SomeFork/chaos-engine", "CHAOS_ENGINE_REF": "feat/unbuilt"}
   res3 = subprocess.run(["sh", str(INSTALL)], cwd=root, env=env3, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(0, res3.returncode, res3.stderr + res3.stdout)
   self.assertIn("BOOT:CODELOAD:True", res3.stdout)
   self.assertIn("codeload.github.com", _logged_hosts(_rt(log3).splitlines()))

   # 4. Sidecar pointing to wrong commit SHA is rejected and falls back cleanly to codeload
   log4 = root / "curl4.log"
   bin4 = root / "bin4"
   wrong_name = BSP.slim_archive_name("c" * 40)
   _write_fake_curl(bin4, log4, slim_sha_text=f"{slim_sha}  {wrong_name}", slim_tgz=slim_tgz, codeload_tgz=full_tgz)
   res4 = subprocess.run(["sh", str(INSTALL)], cwd=root, env=_clean_env(bin4, root), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(0, res4.returncode, res4.stderr + res4.stdout)
   self.assertIn("BOOT:CODELOAD:True", res4.stdout)

   # 5. Oversized slim tarball (curl exit 63): MUST fail closed, never fall back to codeload
   log5 = root / "curl5.log"
   bin5 = root / "bin5"
   _write_fake_curl(bin5, log5, slim_sha_text=f"{slim_sha}  {slim_name}", slim_tar_exit=63, codeload_tgz=full_tgz)
   res5 = subprocess.run(["sh", str(INSTALL)], cwd=root, env=_clean_env(bin5, root), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(1, res5.returncode, res5.stderr + res5.stdout)
   self.assertIn("exceeds size cap", res5.stderr)
   self.assertNotIn("BOOT:", res5.stdout)
   self.assertNotIn("codeload.github.com", _logged_hosts(_rt(log5).splitlines()))

 def test_release_daily_workflow_publishes_slim_tarball_and_sha256(self) -> None:
  wf = _rt(RELEASE_DAILY)
  self.assertIn("scripts/ci/build_slim_payload.py", wf)
  self.assertIn("chaos-engine-slim-", wf)
  self.assertIn("Slim payload SHA-256:", wf)
  self.assertIn('"$SLIM_TAR" "$SLIM_SHA"', wf)


if __name__ == "__main__":
 unittest.main()
