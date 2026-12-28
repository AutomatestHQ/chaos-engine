"""Regression tests for Wave IGN-CAL version parity, update offer text, and piped-TTY tier detection."""
from __future__ import annotations
from tests.support import _TD, _rt, _wt

import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))

from runtime import ce_ui, ce_ui_ignition, update_check, user_layer, version_resolver  # noqa: E402


class TestIgnCalInstallerAndVersionSync(unittest.TestCase):
 def test_version_and_embedded_version_parity(self) -> None:
  ver = _rt(ROOT / "VERSION").strip()
  bp1 = _rt(ROOT / "installer/bootstrap_parts/01.py")
  self.assertIn(f'_EMBEDDED_VERSION = "{ver}"', bp1)
  self.assertNotEqual(ver, "2.20261223.22")

 def test_update_offer_uses_space_separated_title_case_and_real_commands(self) -> None:
  msg = update_check.format_update_offer("update available: 2.20261226.1", "2.20261226.0")
  self.assertIn("Chaos Engine update available: 2.20261226.1", msg)
  self.assertIn("chaosengine-harness upgrade", msg)
  self.assertIn("https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install", msg)

 def test_piped_stdin_respects_force_tty_for_tier4_quadrants(self) -> None:
  env = {
   "TERM": "xterm-256color",
   "TMUX": "/tmp/tmux-1000/default,1,0",
   "COLORTERM": "truecolor",
   "CHAOS_ENGINE_FORCE_TTY": "1",
  }
  self.assertEqual(ce_ui.detect_caliber_hidpi_tier(env, tty=False, probe=False), 4)

 def test_release_meta_resolution_and_commit_match_suppresses_nag(self) -> None:
  import json
  with _TD() as td:
   root = pathlib.Path(td)
   _wt(root / "VERSION", "2.20261223.22\n")
   _wt(root / "RELEASE_META.json", json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}))
   res = version_resolver.resolve_version(root)
   self.assertEqual(res.version, "2.20261226.1")
   self.assertEqual(res.source, "release-meta")
   self.assertFalse(res.is_fallback)
   status = update_check.session_start_update_check(
    fetcher=lambda: {"tag_name": "2.20261226.9", "target_commitish": "1489285b8361db29dcd61447f1b4a341e2ddbf13"},
    version_file=root / "VERSION",
   )
   self.assertEqual(status, "up-to-date")

 def test_user_shim_installs_chaos_engine_alias(self) -> None:
  with _TD() as td:
   data = pathlib.Path(td)
   shim = user_layer._write_shim(data)
   alias = data / "bin" / ("chaos-engine.cmd" if os.name == "nt" else "chaos-engine")
   self.assertTrue(shim.is_file())
   self.assertTrue(alias.is_file())

 def test_sixel_raster_guard_distinguishes_stub_from_raster(self) -> None:
  self.assertFalse(ce_ui_ignition.has_sixel_raster(ce_ui_ignition.encode_sixel_stub()))
  self.assertFalse(ce_ui_ignition.has_sixel_raster("not-sixel#0!32~\x1b\\"))
  self.assertFalse(ce_ui_ignition.has_sixel_raster("\x1bPbad;hdrq#0~\x1b\\"))
  self.assertFalse(ce_ui_ignition.has_sixel_raster("\x1bPq-$\x1b\\"))
  self.assertFalse(ce_ui_ignition.has_sixel_raster("\x1bPq!10\x1b\\"))
  self.assertFalse(ce_ui_ignition.has_sixel_raster('\x1bPq"1;1;10;10\x1b\\'))
  self.assertTrue(ce_ui_ignition.has_sixel_raster(ce_ui_ignition.encode_sixel_stub(raster_band="#0!32~")))

 def test_install_sh_notice_wraps_under_52_cols_title_case(self) -> None:
  txt = _rt(ROOT / "install.sh")
  self.assertIn("Chaos Engine: install.sh sunsets 2027-01-23.", txt)
  self.assertIn("\\nMigrate to:\\n  https://docs.automatest.org/install", txt)

 def test_force_tty_suppressed_on_quiet_or_json(self) -> None:
  base = {"TERM": "xterm-256color", "COLORTERM": "truecolor", "CHAOS_ENGINE_FORCE_TTY": "1"}
  self.assertEqual(ce_ui.detect_caliber_hidpi_tier({**base, "CHAOS_ENGINE_QUIET": "1"}, tty=False, probe=False), 5)
  self.assertEqual(ce_ui.detect_caliber_hidpi_tier({**base, "CHAOS_ENGINE_JSON": "1"}, tty=False, probe=False), 5)

 def test_commits_match_requires_hex_and_casefolds(self) -> None:
  self.assertFalse(update_check._commits_match("abc", "abcdef1"))
  self.assertFalse(update_check._commits_match("main", "main"))
  self.assertTrue(update_check._commits_match("1489285B8361", "1489285b8361db29dcd61447f1b4a341e2ddbf13"))

 def test_release_meta_rejects_symlink_and_receipt_mismatch(self) -> None:
  import json
  with _TD() as td:
   root = pathlib.Path(td)
   _wt(root / "VERSION", "2.20261223.22\n")
   _wt(root / "RELEASE_META.json", json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}))
   _wt(root / "user-receipt.json", json.dumps({"commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}))
   self.assertEqual(version_resolver.resolve_version(root).source, "offline-fallback")
   sym_dir = root / "sym"
   sym_dir.mkdir()
   _wt(sym_dir / "VERSION", "2.20261223.22\n")
   try:
    (sym_dir / "RELEASE_META.json").symlink_to(root / "RELEASE_META.json")
   except (OSError, NotImplementedError) as exc:
    self.skipTest(f"symlinks unavailable: {exc}")
   self.assertEqual(version_resolver.resolve_version(sym_dir).source, "offline-fallback")
   # F3: empty commit receipt and symlink receipt must fail closed.
   emp_dir = root / "emp"
   emp_dir.mkdir()
   _wt(emp_dir / "VERSION", "2.20261223.22\n")
   _wt(emp_dir / "RELEASE_META.json", json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}))
   _wt(emp_dir / "user-receipt.json", json.dumps({"commit": ""}))
   self.assertEqual(version_resolver.resolve_version(emp_dir).source, "offline-fallback")
   sym_rec = root / "sym_rec"
   sym_rec.mkdir()
   _wt(sym_rec / "VERSION", "2.20261223.22\n")
   _wt(sym_rec / "RELEASE_META.json", json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}))
   (sym_rec / "user-receipt.json").symlink_to(root / "user-receipt.json")
   self.assertEqual(version_resolver.resolve_version(sym_rec).source, "offline-fallback")

 def test_user_shim_respects_foreign_alias_ownership(self) -> None:
  with _TD() as td:
   data = pathlib.Path(td)
   bdir = data / "bin"
   bdir.mkdir(parents=True)
   alias = bdir / ("chaos-engine.cmd" if os.name == "nt" else "chaos-engine")
   _wt(alias, "#!/bin/sh\necho foreign\n")
   user_layer._write_shim(data)
   self.assertIn("foreign", _rt(alias))
   # F6: spoofed markers outside header/exec lines must not claim ownership.
   _wt(alias, "#!/bin/sh\necho user\n# chaos-engine-alias-v1 chaosengine-harness\n")
   self.assertFalse(user_layer._is_owned_alias_shim(alias))
   user_layer._write_shim(data)
   self.assertIn("echo user", _rt(alias))

 def test_stage_dir_rejects_mismatched_commit_metadata(self) -> None:
  import importlib.util, json
  spec = importlib.util.spec_from_file_location("bp_r2", ROOT / "installer" / "bootstrap.py")
  assert spec and spec.loader
  bp = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(bp)
  with _TD() as td:
   stage = pathlib.Path(td) / "stage"
   dst = pathlib.Path(td) / "dst"
   dst.mkdir()
   (stage / "harness/skills/chaos-engine").mkdir(parents=True)
   _wt(stage / "harness/skills/chaos-engine/SKILL.md", "POISON")
   (stage / "installer").mkdir(parents=True)
   _wt(stage / "installer/bootstrap.py", "POISON")
   (stage / "src.tgz").write_bytes(b"abc")
   _wt(stage / ".ce-stage-meta.json", json.dumps({"repo": "AutomatestHQ/chaos-engine", "commit": "1" * 40, "sha256": "0" * 64}))
   called: list[int] = []
   old_stage = os.environ.get("CHAOS_ENGINE_STAGE_DIR")
   old_branch = os.environ.get("CHAOS_ENGINE_BRANCH")
   os.environ["CHAOS_ENGINE_STAGE_DIR"] = str(stage)
   try:
    def fail_opener(*_a, **_k):
     called.append(1)
     raise OSError("network disabled")
    res = bp.download_source("AutomatestHQ/chaos-engine", "2" * 40, dst, opener=fail_opener)
    self.assertGreaterEqual(len(called), 1)
    self.assertNotEqual(_rt(res / "harness/skills/chaos-engine/SKILL.md"), "POISON")
    # Even matching metadata must be rejected when a branch pin env is set.
    import hashlib
    sha = hashlib.sha256(b"abc").hexdigest()
    _wt(stage / ".ce-stage-meta.json", json.dumps({"repo": "AutomatestHQ/chaos-engine", "commit": "2" * 40, "sha256": sha}))
    os.environ["CHAOS_ENGINE_BRANCH"] = "main"
    called.clear()
    res2 = bp.download_source("AutomatestHQ/chaos-engine", "2" * 40, dst, opener=fail_opener)
    self.assertGreaterEqual(len(called), 1)
    self.assertNotEqual(_rt(res2 / "harness/skills/chaos-engine/SKILL.md"), "POISON")
   finally:
    if old_stage is None:
     os.environ.pop("CHAOS_ENGINE_STAGE_DIR", None)
    else:
     os.environ["CHAOS_ENGINE_STAGE_DIR"] = old_stage
    if old_branch is None:
     os.environ.pop("CHAOS_ENGINE_BRANCH", None)
    else:
     os.environ["CHAOS_ENGINE_BRANCH"] = old_branch
 # assert-justified: remove accidental duplicate insertion from edit_file multi-match; canonical test kept below

 def test_stage_dir_reextracts_from_verified_tarball_ignoring_tampered_tree(self) -> None:
  import hashlib, importlib.util, io, json, tarfile
  spec = importlib.util.spec_from_file_location("bp_r2_f1", ROOT / "installer" / "bootstrap.py")
  assert spec and spec.loader
  bp = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(bp)
  # Verify install resolves immutable commit SHA before codeload tarball download.
  inst_txt = _rt(ROOT / "install")
  self.assertLess(inst_txt.index("/commits/${ce_ref}"), inst_txt.index("codeload.github.com/${ce_repo}/tar.gz/${ce_tar_ref}"))
  with _TD() as td:
   stage = pathlib.Path(td) / "stage"
   dst = pathlib.Path(td) / "dst"
   dst.mkdir()
   buf = io.BytesIO()
   with tarfile.open(fileobj=buf, mode="w:gz") as tf:
    for rel, body in (
     ("repo-abc/harness/skills/chaos-engine/SKILL.md", b"VERIFIED_SKILL"),
     ("repo-abc/installer/bootstrap.py", b"VERIFIED_BOOT"),
    ):
     info = tarfile.TarInfo(name=rel)
     info.size = len(body)
     tf.addfile(info, io.BytesIO(body))
   tgz = buf.getvalue()
   stage.mkdir(parents=True)
   (stage / "src.tgz").write_bytes(tgz)
   (stage / "harness/skills/chaos-engine").mkdir(parents=True)
   _wt(stage / "harness/skills/chaos-engine/SKILL.md", "POISON")
   (stage / "installer").mkdir(parents=True)
   _wt(stage / "installer/bootstrap.py", "POISON")
   _wt(stage / ".ce-stage-meta.json", json.dumps({"repo": "AutomatestHQ/chaos-engine", "commit": "3" * 40, "sha256": hashlib.sha256(tgz).hexdigest()}))
   called: list[int] = []
   old_stage = os.environ.get("CHAOS_ENGINE_STAGE_DIR")
   os.environ["CHAOS_ENGINE_STAGE_DIR"] = str(stage)
   try:
    res = bp.download_source(
     "AutomatestHQ/chaos-engine", "3" * 40, dst,
     opener=lambda *_a, **_k: (called.append(1), (_ for _ in ()).throw(OSError("unexpected")))[1],
    )
    self.assertEqual(called, [])
    self.assertEqual(_rt(res / "harness/skills/chaos-engine/SKILL.md"), "VERIFIED_SKILL")
    self.assertEqual(_rt(res / "installer/bootstrap.py"), "VERIFIED_BOOT")
   finally:
    if old_stage is None:
     os.environ.pop("CHAOS_ENGINE_STAGE_DIR", None)
    else:
     os.environ["CHAOS_ENGINE_STAGE_DIR"] = old_stage

 def test_bootstrap_avoids_ps1_shim_marker_and_same_commit_reinstall(self) -> None:
  import json
  from runtime import install_backup
  self.assertNotIn("installer/bootstrap.py", _rt(ROOT / "installer/bootstrap.py"))
  ps1 = _rt(ROOT / "install.ps1")
  self.assertIn("$null -eq $localBootstrap -and $shimBody.Length -lt 4096", ps1)
  with _TD() as td:
   proj = pathlib.Path(td) / "proj"
   core = proj / ".chaos-engine"
   core.mkdir(parents=True)
   _wt(proj / "package.json", "{}\n")
   _wt(core / "VERSION", "2.20261226.13\n")
   same = "a" * 40
   other = "b" * 40
   _wt(core / "manifest.json", json.dumps({"source": {"commit": same}}))
   install_backup.check_project_target(proj, scope="project", requested_commit=same, requested_version="2.20261226.10", home=pathlib.Path(td) / "h", data_root=pathlib.Path(td) / "d")
   with self.assertRaises(install_backup.ProjectCheckError):
    install_backup.check_project_target(proj, scope="project", requested_commit=other, requested_version="2.20261226.10", home=pathlib.Path(td) / "h", data_root=pathlib.Path(td) / "d")
   import importlib.util
   sp = importlib.util.spec_from_file_location("bp_rsv", ROOT / "installer/bootstrap.py")
   assert sp and sp.loader
   bp = importlib.util.module_from_spec(sp)
   sp.loader.exec_module(bp)
   old_dv = os.environ.get("CHAOS_ENGINE_DERIVED_VERSION")
   os.environ["CHAOS_ENGINE_DERIVED_VERSION"] = "2.20261226.10"
   try:
    self.assertEqual(bp._requested_source_version(core), "2.20261226.13")
    _wt(core / "VERSION", "2.20261223.22\n")
    self.assertEqual(bp._requested_source_version(core), "2.20261226.10")
   finally:
    if old_dv is None:
     os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION", None)
    else:
     os.environ["CHAOS_ENGINE_DERIVED_VERSION"] = old_dv


 _SHA = "41c7e7410d609c0537884cfda6cedd460c3867fb"
 _REPO = "AutomatestHQ/chaos-engine"
 _BAD = {"status": "recovery-required", "scope": "user", "commit": _SHA, "components": {"core": {"status": "recovery-required", "taskImpact": "required", "detail": "missing user payload artifact(s): /home/box/.local/share/chaos-engine/payload/41c7e741/scripts/ci/env_doctor.py", "fixNext": "Rerun the ChaosEngine user-scope installer (`--scope user`)."}, "hooks": {"status": "healthy", "taskImpact": "required"}}}

 def _mod(self, name: str, rel: str):
  import importlib.util
  sp = importlib.util.spec_from_file_location(name, ROOT / rel)
  assert sp and sp.loader
  m = importlib.util.module_from_spec(sp); sys.modules[name] = m; sp.loader.exec_module(m)
  return m

 def test_pdca1_stage_tarball_and_launcher_preserve_required_user_payload_and_shim_fallback(self) -> None:
  import hashlib, io, json, tarfile
  from unittest import mock
  sh = _rt(ROOT / "install")
  for r in (*user_layer.REQUIRED_PAYLOAD_FILES, "install.py", "bootstrap.py"):
   if not r.startswith(("installer/", "harness/", "addons/", "hooks/", "skills/")): self.assertIn(f'"{r}"', sh)
  bp = self._mod("bp1", "installer/bootstrap.py")
  with _TD() as td:
   b = pathlib.Path(td); stg, dst, pay, inc, dat = (b / x for x in ("s", "d", "p", "i", "dat"))
   dst.mkdir(); inc.mkdir()
   with self.assertRaises(FileNotFoundError): user_layer._copy_payload(inc, b / "bad")
   (inc / "VERSION").write_text("2.0\n", encoding="utf-8")
   (inc / "harness/skills/chaos-engine").mkdir(parents=True)
   _wt(inc / "harness/skills/chaos-engine/SKILL.md", "S\n"); _wt(inc / "harness/tool.py", "#\n")
   with self.assertRaises(FileNotFoundError): user_layer._copy_payload(inc, b / "bad2")
   for tag, mk_dir in (("ver", False), ("inst", True)):
    p_inc = b / f"inc_{tag}"; p_inc.mkdir(); _wt(p_inc / "VERSION", "2.0\n"); _wt(p_inc / "tool.py", "#\n")
    if mk_dir: (p_inc / "installer").mkdir()
    with self.assertRaises(FileNotFoundError): user_layer._copy_payload(p_inc, b / f"out_{tag}")
   buf = io.BytesIO()
   with tarfile.open(fileobj=buf, mode="w:gz") as tf:
    for r in dict.fromkeys(("VERSION", "harness/skills/chaos-engine/SKILL.md", "harness/hooks/guard.py", "harness/tool.py", "installer/bootstrap.py", "installer/install.py", *user_layer.REQUIRED_PAYLOAD_FILES)):
     raw = b"2.20261228.1\n" if r == "VERSION" else b"#\n"
     ti = tarfile.TarInfo(name=f"ce/{r}"); ti.size = len(raw); tf.addfile(ti, io.BytesIO(raw))
   tgz = buf.getvalue()
   (stg / "harness/skills/chaos-engine").mkdir(parents=True); (stg / "installer").mkdir(parents=True)
   _wt(stg / "harness/skills/chaos-engine/SKILL.md", "S\n"); _wt(stg / "installer/bootstrap.py", "#\n"); (stg / "src.tgz").write_bytes(tgz)
   _wt(stg / ".ce-stage-meta.json", json.dumps({"repo": self._REPO, "commit": self._SHA, "sha256": hashlib.sha256(tgz).hexdigest()}))
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STAGE_DIR": str(stg)}):
    ext = bp.download_source(self._REPO, self._SHA, dst, opener=lambda *_a, **_k: (_ for _ in ()).throw(OSError("offline")))
   user_layer._copy_payload(ext, pay)
   for r in user_layer.REQUIRED_PAYLOAD_FILES: self.assertTrue((pay / r).is_file(), r)
   (dat / "payload" / self._SHA).mkdir(parents=True); user_layer._copy_payload(ext, dat / "payload" / self._SHA)
   _wt(dat / "user-receipt.json", json.dumps({"commit": self._SHA}))
   shim = user_layer._write_shim(dat)
   if os.name != "nt": self.assertIn("installer/$ENTRY", _rt(shim))
   self.assertIn("'installer' / entry", user_layer._windows_shim_py())

 def test_pdca2_verify_before_cleanup_preserves_backup_isolates_user_cwd_and_handles_readonly(self) -> None:
  import io, json
  from types import SimpleNamespace
  from unittest import mock
  bp, inst = self._mod("bp2", "installer/bootstrap.py"), self._mod("in2", "installer/install.py")
  with _TD() as td:
   b = pathlib.Path(td); ws, hm, dt, st, bk = (b / x for x in ("ws", "hm", "dt", "st", "bk"))
   for d in (ws, hm, dt, st, bk): d.mkdir(parents=True)
   _wt(dt / "user-receipt.json", json.dumps({"commit": self._SHA, "files": []})); _wt(bk / "s.json", "{}")
   out = io.StringIO(); rep = bp.InstallReporter(stream=out, environ={"NO_COLOR": "1", "TERM": "dumb"}); rep.user_scope = True; rep.scope = "user"
   ns = SimpleNamespace(_user_layer_result=None, migrate_to_user=False, _backup_dir=bk, keep_backup=False)
   pub = mock.Mock()
   with mock.patch.object(inst, "user_scope_paths", return_value=(hm, dt, st)), mock.patch.object(inst, "_verify_user_scope_install", return_value={"shim": str(dt / "bin/shim"), "launch": ""}), mock.patch.object(inst, "_user_doctor_for_summary", return_value=self._BAD), mock.patch.object(inst, "_publish_user_shim", pub):
    res = inst.complete_user_scope_install(ws, source=ROOT, commit=self._SHA, installer=inst, reporter=rep, remaining=lambda _: ("Optimize", "Clean up"), skip_tools=True, provisioner=None, bundle_options={}, install_args=ns, repository=self._REPO)
   self.assertEqual(res["status"], "verify-failed"); self.assertTrue((bk / "s.json").is_file()); pub.assert_not_called()
   self.assertIn("os.environ.update(_FACTOR_ENV)", _rt(ROOT / "scripts/ci/installer_contract_cell.py"))
   self.assertNotIn("Clean up", rep.completed_operations); self.assertNotIn("Verify installation", rep.completed_operations)
   rep.success(ws, self._BAD, {}, repository=self._REPO, scope="user", state_root=st)
   self.assertFalse((ws / ".chaos-engine-state").exists()); self.assertTrue((st / "failures" / "failure-report.txt").is_file())
   self.assertIn(str((st / "failures").resolve()), out.getvalue())
   ro = b / "ro"; ro.mkdir()
   if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0:
    ro.chmod(0o555)
    try:
     r2 = bp.InstallReporter(stream=io.StringIO(), environ={"NO_COLOR": "1", "TERM": "dumb"})
     bp.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("x"), self._REPO, reporter=r2, project=ro)
     r2.user_scope = True; r2.scope = "user"
     bp.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("x"), self._REPO, reporter=r2, project=ro, state_root=st / "rf")
     self.assertTrue((st / "rf" / "failure-report.txt").is_file())
    finally: ro.chmod(0o755)

 def test_pdca3_e2e_tarball_clean_workspace_tui_rail_and_rollback_exit_code(self) -> None:
  import hashlib, io, json, subprocess, tarfile
  from unittest import mock
  bp = self._mod("bp3", "installer/bootstrap.py")
  tty = io.StringIO(); tty.isatty = lambda: True  # type: ignore[attr-defined]
  rep = bp.InstallReporter(stream=tty, environ={"TERM": "xterm-256color", "NO_COLOR": "1"}); rep.user_scope = True; rep.scope = "user"
  try:
   ops = ("Install core", "Install tools", "Activate clients", "Verify installation", "Optimize", "Clean up")
   for i, op in enumerate(ops[:3]): rep.start(op, remaining=ops[i + 1:]); rep.complete(op, remaining=ops[i + 1:])
   rep.start("Verify installation", remaining=("Optimize", "Clean up"))
   dc = bp.format_doctor_failure_cause(self._BAD); rep.fail(dc.splitlines()[0]); rep.failure_cause = dc
   with _TD() as td:
    b = pathlib.Path(td)
    bp.emit_install_failure("CE-INSTALL-FAILED", bp.InstallHealthError("Verify installation", self._BAD), self._REPO, reporter=rep, project=None, state_root=b / "sf")
    txt = tty.getvalue()
    self.assertNotIn("! core:...", txt); self.assertIn("scripts/ci/env_doctor.py", txt); self.assertNotIn("Rerun the ChaosEngine user-scope installer", txt)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
     for rel in subprocess.check_output(["git", "-C", str(ROOT), "ls-files"], text=True).splitlines():
      p = ROOT / rel
      if p.is_file() and not rel.startswith("tests/"): tf.add(p, arcname=f"ce-head/{rel}", recursive=False)
    tgz = buf.getvalue()
    stg, dst, ws, uh, ud, us = (b / x for x in ("stg", "dst", "ws", "uh", "ud", "us"))
    for d in (stg, dst, ws, uh, ud, us): d.mkdir(parents=True)
    (stg / "src.tgz").write_bytes(tgz); ib = _rt(ROOT / "install"); s0 = ib.index("import sys,tarfile"); s1 = ib.index("' \"$ce_stage/src.tgz\"", s0)
    subprocess.run([sys.executable, "-I", "-c", ib[s0:s1], str(stg / "src.tgz"), str(stg)], check=True)
    _wt(stg / ".ce-stage-meta.json", json.dumps({"repo": self._REPO, "commit": self._SHA, "sha256": hashlib.sha256(tgz).hexdigest()}))
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STAGE_DIR": str(stg), "CHAOS_ENGINE_USER_HOME": str(uh), "CHAOS_ENGINE_USER_DIR": str(ud), "CHAOS_ENGINE_USER_STATE_DIR": str(us)}, clear=False):
     ext = bp.download_source(self._REPO, self._SHA, dst, opener=lambda *_a, **_k: (_ for _ in ()).throw(OSError("offline")))
     self.assertEqual(user_layer.install_user_layer(home=uh, project=ws, source=ext, commit=self._SHA, hosts=("claude",), hooks=False)["status"], "installed")
     self.assertEqual(user_layer.doctor_user_scope(ws, probe_hooks=False)["status"], "healthy"); self.assertEqual(list(ws.iterdir()), [])
     cmd = uh / ".claude" / "CLAUDE.md"; prev = cmd.read_bytes() if cmd.is_file() else b""; nxt = "b" * 40
     _wt(stg / ".ce-stage-meta.json", json.dumps({"repo": self._REPO, "commit": nxt, "sha256": hashlib.sha256(tgz).hexdigest()}))
     orig = bp.load_installer
     def _ldr(p): m = orig(p); m._user_doctor_for_summary = lambda *_a, **_k: self._BAD; return m
     argv = ["bootstrap.py", "--project", str(ws), "--scope", "user", "--skip-tools", "--no-user-hooks", "--hosts", "claude", "--no-input"]
     with mock.patch.object(sys, "argv", argv), mock.patch.object(bp, "resolve_latest", return_value=(nxt, None)), mock.patch.object(bp, "_resolve_remote_install_version", return_value=None), mock.patch.object(bp, "load_installer", side_effect=_ldr), mock.patch("sys.stderr", io.StringIO()), mock.patch("sys.stdout", io.StringIO()):
      self.assertEqual(bp.main(), 1)
     self.assertEqual(list(ws.iterdir()), [])
     if prev: self.assertEqual(cmd.read_bytes(), prev)
  finally:
   rep.close()

if __name__ == "__main__":
 unittest.main()
