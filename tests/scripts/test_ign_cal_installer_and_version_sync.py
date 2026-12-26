"""Regression tests for Wave IGN-CAL version parity, update offer text, and piped-TTY tier detection."""
from __future__ import annotations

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
        ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        bp1 = (ROOT / "installer/bootstrap_parts/01.py").read_text(encoding="utf-8")
        self.assertIn(f'_EMBEDDED_VERSION = "{ver}"', bp1)
        self.assertNotEqual(ver, "2.20261223.22")

    def test_update_offer_uses_space_separated_title_case_and_real_commands(self) -> None:
        msg = update_check.format_update_offer("update available: 2.20261226.1", "2.20261226.0")
        self.assertIn("Chaos Engine update available: 2.20261226.1", msg)
        self.assertIn("chaosengine-harness upgrade", msg)
        self.assertIn("https://docs.automatest.org/install", msg)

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
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "VERSION").write_text("2.20261223.22\n", encoding="utf-8")
            (root / "RELEASE_META.json").write_text(
                json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}),
                encoding="utf-8",
            )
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
        with tempfile.TemporaryDirectory() as td:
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
        txt = (ROOT / "install.sh").read_text(encoding="utf-8")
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
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "VERSION").write_text("2.20261223.22\n", encoding="utf-8")
            (root / "RELEASE_META.json").write_text(
                json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}),
                encoding="utf-8",
            )
            (root / "user-receipt.json").write_text(
                json.dumps({"commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}),
                encoding="utf-8",
            )
            self.assertEqual(version_resolver.resolve_version(root).source, "offline-fallback")
            sym_dir = root / "sym"
            sym_dir.mkdir()
            (sym_dir / "VERSION").write_text("2.20261223.22\n", encoding="utf-8")
            try:
                (sym_dir / "RELEASE_META.json").symlink_to(root / "RELEASE_META.json")
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable: {exc}")
            self.assertEqual(version_resolver.resolve_version(sym_dir).source, "offline-fallback")
            # F3: empty commit receipt and symlink receipt must fail closed.
            emp_dir = root / "emp"
            emp_dir.mkdir()
            (emp_dir / "VERSION").write_text("2.20261223.22\n", encoding="utf-8")
            (emp_dir / "RELEASE_META.json").write_text(
                json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}),
                encoding="utf-8",
            )
            (emp_dir / "user-receipt.json").write_text(json.dumps({"commit": ""}), encoding="utf-8")
            self.assertEqual(version_resolver.resolve_version(emp_dir).source, "offline-fallback")
            sym_rec = root / "sym_rec"
            sym_rec.mkdir()
            (sym_rec / "VERSION").write_text("2.20261223.22\n", encoding="utf-8")
            (sym_rec / "RELEASE_META.json").write_text(
                json.dumps({"schema": 1, "version": "2.20261226.1", "commit": "1489285b8361db29dcd61447f1b4a341e2ddbf13"}),
                encoding="utf-8",
            )
            (sym_rec / "user-receipt.json").symlink_to(root / "user-receipt.json")
            self.assertEqual(version_resolver.resolve_version(sym_rec).source, "offline-fallback")

    def test_user_shim_respects_foreign_alias_ownership(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data = pathlib.Path(td)
            bdir = data / "bin"
            bdir.mkdir(parents=True)
            alias = bdir / ("chaos-engine.cmd" if os.name == "nt" else "chaos-engine")
            alias.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
            user_layer._write_shim(data)
            self.assertIn("foreign", alias.read_text(encoding="utf-8"))
            # F6: spoofed markers outside header/exec lines must not claim ownership.
            alias.write_text("#!/bin/sh\necho user\n# chaos-engine-alias-v1 chaosengine-harness\n", encoding="utf-8")
            self.assertFalse(user_layer._is_owned_alias_shim(alias))
            user_layer._write_shim(data)
            self.assertIn("echo user", alias.read_text(encoding="utf-8"))

    def test_stage_dir_rejects_mismatched_commit_metadata(self) -> None:
        import importlib.util, json
        spec = importlib.util.spec_from_file_location("bp_r2", ROOT / "installer" / "bootstrap.py")
        assert spec and spec.loader
        bp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bp)
        with tempfile.TemporaryDirectory() as td:
            stage = pathlib.Path(td) / "stage"
            dst = pathlib.Path(td) / "dst"
            dst.mkdir()
            (stage / "harness/skills/chaos-engine").mkdir(parents=True)
            (stage / "harness/skills/chaos-engine/SKILL.md").write_text("POISON", encoding="utf-8")
            (stage / "installer").mkdir(parents=True)
            (stage / "installer/bootstrap.py").write_text("POISON", encoding="utf-8")
            (stage / "src.tgz").write_bytes(b"abc")
            (stage / ".ce-stage-meta.json").write_text(
                json.dumps({"repo": "AutomatestHQ/chaos-engine", "commit": "1" * 40, "sha256": "0" * 64}),
                encoding="utf-8",
            )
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
                self.assertNotEqual((res / "harness/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8"), "POISON")
                # Even matching metadata must be rejected when a branch pin env is set.
                import hashlib
                sha = hashlib.sha256(b"abc").hexdigest()
                (stage / ".ce-stage-meta.json").write_text(
                    json.dumps({"repo": "AutomatestHQ/chaos-engine", "commit": "2" * 40, "sha256": sha}),
                    encoding="utf-8",
                )
                os.environ["CHAOS_ENGINE_BRANCH"] = "main"
                called.clear()
                res2 = bp.download_source("AutomatestHQ/chaos-engine", "2" * 40, dst, opener=fail_opener)
                self.assertGreaterEqual(len(called), 1)
                self.assertNotEqual((res2 / "harness/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8"), "POISON")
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
        inst_txt = (ROOT / "install").read_text(encoding="utf-8")
        self.assertLess(inst_txt.index("/commits/${ce_ref}"), inst_txt.index("codeload.github.com/${ce_repo}/tar.gz/${ce_tar_ref}"))
        with tempfile.TemporaryDirectory() as td:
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
            (stage / "harness/skills/chaos-engine/SKILL.md").write_text("POISON", encoding="utf-8")
            (stage / "installer").mkdir(parents=True)
            (stage / "installer/bootstrap.py").write_text("POISON", encoding="utf-8")
            (stage / ".ce-stage-meta.json").write_text(
                json.dumps({"repo": "AutomatestHQ/chaos-engine", "commit": "3" * 40, "sha256": hashlib.sha256(tgz).hexdigest()}),
                encoding="utf-8",
            )
            called: list[int] = []
            old_stage = os.environ.get("CHAOS_ENGINE_STAGE_DIR")
            os.environ["CHAOS_ENGINE_STAGE_DIR"] = str(stage)
            try:
                res = bp.download_source(
                    "AutomatestHQ/chaos-engine", "3" * 40, dst,
                    opener=lambda *_a, **_k: (called.append(1), (_ for _ in ()).throw(OSError("unexpected")))[1],
                )
                self.assertEqual(called, [])
                self.assertEqual((res / "harness/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8"), "VERIFIED_SKILL")
                self.assertEqual((res / "installer/bootstrap.py").read_text(encoding="utf-8"), "VERIFIED_BOOT")
            finally:
                if old_stage is None:
                    os.environ.pop("CHAOS_ENGINE_STAGE_DIR", None)
                else:
                    os.environ["CHAOS_ENGINE_STAGE_DIR"] = old_stage

    def test_bootstrap_avoids_ps1_shim_marker_and_same_commit_reinstall(self) -> None:
        import json
        from runtime import install_backup
        self.assertNotIn("installer/bootstrap.py", (ROOT / "installer/bootstrap.py").read_text(encoding="utf-8"))
        ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("$null -eq $localBootstrap -and $shimBody.Length -lt 4096", ps1)
        with tempfile.TemporaryDirectory() as td:
            proj = pathlib.Path(td) / "proj"
            core = proj / ".chaos-engine"
            core.mkdir(parents=True)
            (proj / "package.json").write_text("{}\n", encoding="utf-8")
            (core / "VERSION").write_text("2.20261226.13\n", encoding="utf-8")
            same = "a" * 40
            other = "b" * 40
            (core / "manifest.json").write_text(json.dumps({"source": {"commit": same}}), encoding="utf-8")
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
                (core / "VERSION").write_text("2.20261223.22\n", encoding="utf-8")
                self.assertEqual(bp._requested_source_version(core), "2.20261226.10")
            finally:
                if old_dv is None:
                    os.environ.pop("CHAOS_ENGINE_DERIVED_VERSION", None)
                else:
                    os.environ["CHAOS_ENGINE_DERIVED_VERSION"] = old_dv


if __name__ == "__main__":
    unittest.main()
