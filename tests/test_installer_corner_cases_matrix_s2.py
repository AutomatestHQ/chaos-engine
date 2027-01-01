# SPDX-License-Identifier: MIT
"""100% branch & 90-cell matrix unit tests for Slice 2 (CAL-INS-CE-S2): Cross-OS & 10-Provider Lifecycle."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "installer") not in sys.path:
 sys.path.insert(0, str(ROOT / "installer"))

import os_lifecycle_matrix as olm

BS = chr(92)


class InstallerCornerCasesMatrixS2Tests(unittest.TestCase):
 def test_90_cell_10_provider_x_9_lifecycle_matrix(self) -> None:
  res = olm.verify_provider_lifecycle_matrix()
  self.assertTrue(res["ok"])
  self.assertEqual(res["provider_count"], 10)
  self.assertEqual(res["hooked_count"], 8)
  self.assertEqual(res["bot_count"], 2)
  self.assertEqual(res["scenario_count"], 9)
  self.assertEqual(res["cell_count"], 90)
  downgrade_cells = [c for c in res["cells"] if c["scenario"] == "downgrade-guard"]
  self.assertEqual(len(downgrade_cells), 10)
  self.assertTrue(all(not c["policy"]["allowed"] for c in downgrade_cells))
  self.assertTrue(olm.evaluate_version_transition_policy("2.20261231.4", "2.20261220.0", allow_downgrade=True)["allowed"])
  self.assertEqual(olm.evaluate_version_transition_policy("2.20261231.4", "2.20261231.4")["scenario"], "idempotent-reinstall")

 def test_libc_windows_9009_msys_longpath_wsl_and_symlink_relativize(self) -> None:
  self.assertEqual(olm.detect_linux_libc(elf_header_probe=b"ELF.../lib/ld-musl-x86_64.so.1"), "musl")
  self.assertEqual(olm.detect_linux_libc(elf_header_probe=b"ELF.../lib64/ld-linux-x86-64.so.2"), "glibc")
  stub_win = BS.join(["C:", "Users", "dev", "AppData", "Local", "Microsoft", "WindowsApps", "python3.exe"])
  self.assertTrue(olm.is_windows_store_python_stub(stub_win))
  self.assertTrue(olm.is_windows_store_python_stub("/usr/bin/python3", exit_code=9009))
  self.assertFalse(olm.is_windows_store_python_stub(BS.join(["C:", "Python314", "python.exe"])))

  win_p = olm.normalize_cross_os_path("/c/Users/Mohab Ali/repo", os_name="nt", msys_mode=True)
  self.assertEqual(win_p, BS.join(["C:", "Users", "Mohab Ali", "repo"]))
  deep = "C:" + BS + BS.join(["segment_alpha_12345"] * 16)
  norm_deep = olm.normalize_cross_os_path(deep, os_name="nt")
  self.assertTrue(norm_deep.startswith(olm.WIN_LONG_PREFIX + "C:" + BS))
  unc_deep = BS + BS + BS.join(["server", "share", *(["segment_beta_12345"] * 16)])
  self.assertTrue(olm.normalize_cross_os_path(unc_deep, os_name="nt").startswith(olm.WIN_UNC_LONG_PREFIX + "server" + BS))

  self.assertTrue(olm.is_wsl_drvfs_mount("/mnt/c/Users/dev/project", env={"WSL_DISTRO_NAME": "Ubuntu"}))
  self.assertFalse(olm.is_wsl_drvfs_mount("/home/dev/project", env={"WSL_DISTRO_NAME": "Ubuntu"}))

  with tempfile.TemporaryDirectory() as td:
   real_root = Path(td) / "real_var" / "workspace"
   (real_root / "sub").mkdir(parents=True)
   alias_var = Path(td) / "alias_var"
   alias_var.symlink_to(Path(td) / "real_var")
   self.assertEqual(olm.canonical_relativize(alias_var / "workspace" / "sub", real_root), "sub")

 def test_readonly_fallback_pid_lock_trampoline_ssl_and_launcher(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   base = Path(td)
   ustate = base / "user-state"
   proj = base / "unicode-مشروع-space dir"
   proj.mkdir(parents=True)
   self.assertEqual(olm.resolve_failure_artifact_dir(proj, scope="user", user_state_dir=ustate), ustate / "failures")
   self.assertFalse((proj / ".chaos-engine-state").exists())

   ro_proj = base / "ro_proj"
   ro_proj.mkdir()
   ro_proj.chmod(0o555)
   try:
    fb = olm.resolve_failure_artifact_dir(ro_proj, scope="project", user_state_dir=ustate)
    if os.geteuid() != 0:
     self.assertEqual(fb, ustate / "failures")
   finally:
    ro_proj.chmod(0o755)

   lk = base / "locks" / "install.lock"
   lk.parent.mkdir(parents=True)
   lk.write_text('{"pid": 999991}\n', encoding="utf-8")
   contended = olm.recover_or_acquire_pid_lock(lk, current_pid=100, alive_pids={999991})
   self.assertFalse(contended["acquired"])
   recovered = olm.recover_or_acquire_pid_lock(lk, current_pid=100, alive_pids=set())
   self.assertTrue(recovered["acquired"])

   tgt = base / "chaos.exe"
   stg = base / "chaos.exe.new"
   tgt.write_text("v1", encoding="utf-8")
   stg.write_text("v2", encoding="utf-8")
   rep = olm.windows_self_upgrade_replace(tgt, stg, pid=4242)
   self.assertEqual(tgt.read_text(encoding="utf-8"), "v2")
   self.assertTrue(Path(rep["aside"]).is_file())

   ctx, ca = olm.build_corporate_ssl_context(env={})
   self.assertIsNone(ca)
   self.assertGreaterEqual(ctx.minimum_version, olm.ssl.TLSVersion.TLSv1_2)

  inst_text = (ROOT / "install").read_text(encoding="utf-8")
  self.assertIn("docs/brand/palette.json", inst_text)
  self.assertIn("CHAOS_ENGINE_INSTALL_SHA256", inst_text)
  self.assertNotIn("printf 'ChaosEngine:", inst_text)


if __name__ == "__main__":
 unittest.main()
