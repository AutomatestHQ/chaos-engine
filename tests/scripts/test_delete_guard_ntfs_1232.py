"""Regression tests for #1232: configurable delete-check timeout, bounded NTFS walks, same-FS mv -n, runner config.sh."""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import delete_guard as G  # noqa: E402


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class DeleteGuardTimeout1232Test(unittest.TestCase):
    def test_configured_shell_timeout_env_validation(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(G.SHELL_CHECK_TIMEOUT_ENV, None)
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(60, G._configured_shell_timeout_s())
            self.assertEqual("", err.getvalue())

        for raw, expected in (("1", 1), ("180", 180), ("3600", 3600)):
            with mock.patch.dict(os.environ, {G.SHELL_CHECK_TIMEOUT_ENV: raw}):
                err = io.StringIO()
                with redirect_stderr(err):
                    self.assertEqual(expected, G._configured_shell_timeout_s())
                self.assertEqual("", err.getvalue())

        for bad in ("abc", "12.5", "0", "-5"):
            with mock.patch.dict(os.environ, {G.SHELL_CHECK_TIMEOUT_ENV: bad}):
                err = io.StringIO()
                with redirect_stderr(err):
                    self.assertEqual(60, G._configured_shell_timeout_s())
                self.assertIn("warning:", err.getvalue())

        with mock.patch.dict(os.environ, {G.SHELL_CHECK_TIMEOUT_ENV: "99999"}):
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(3600, G._configured_shell_timeout_s())
            self.assertIn("clamping", err.getvalue())

    def test_run_configured_shell_check_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            done = subprocess.CompletedProcess(["true"], 0)
            with mock.patch.object(G.subprocess, "run", return_value=done) as run_mock:
                with mock.patch.dict(os.environ, {G.SHELL_CHECK_TIMEOUT_ENV: "240"}):
                    G._run_configured_shell_check("true", cwd=cwd)
                self.assertEqual(240, run_mock.call_args.kwargs["timeout"])

                G._run_configured_shell_check("true", cwd=cwd, timeout=0)
                self.assertEqual(60, run_mock.call_args.kwargs["timeout"])

                G._run_configured_shell_check("true", cwd=cwd, timeout=-9)
                self.assertEqual(60, run_mock.call_args.kwargs["timeout"])

                G._run_configured_shell_check("true", cwd=cwd, timeout=True)  # type: ignore[arg-type]
                self.assertEqual(60, run_mock.call_args.kwargs["timeout"])

                G._run_configured_shell_check("true", cwd=cwd, timeout=99999)
                self.assertEqual(3600, run_mock.call_args.kwargs["timeout"])

    def test_main_uses_configured_timeout_and_reports_value(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            target = _write(base / "victim.txt", "data")
            prev = os.getcwd()
            os.chdir(base)
            try:
                with mock.patch.object(G, "DEFAULT_ALLOW", ()), \
                     mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(base / "state"), G.SHELL_CHECK_TIMEOUT_ENV: "180"}):
                    code = G.request_code([target])
                    err = io.StringIO()
                    out = io.StringIO()
                    with mock.patch.object(
                        G,
                        "_run_configured_shell_check",
                        side_effect=subprocess.TimeoutExpired(cmd="rm", timeout=180),
                    ) as run_mock, redirect_stderr(err), redirect_stdout(out):
                        rc = G.main(["--code", code, "--command", f"rm -f -- {target}"])
                    self.assertEqual(1, rc)
                    self.assertEqual(180, run_mock.call_args.kwargs["timeout"])
                    self.assertIn("timed out after 180s", err.getvalue())
            finally:
                os.chdir(prev)


class DeleteGuardBoundedWalks1232Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()

    def test_bounded_tree_scan_stops_on_entry_depth_and_deadline(self) -> None:
        wide = self.base / "wide"
        wide.mkdir()
        for i in range(10):
            _write(wide / f"f{i}.txt", "x")
        seen: list[str] = []
        trunc = G._bounded_tree_scan(wide, lambda c, _l, _d: (seen.append(c.name) or False), max_entries=3)
        self.assertEqual("entry limit exceeded", trunc)
        self.assertLessEqual(len(seen), 3)

        deep = self.base / "deep"
        cur = deep
        for i in range(6):
            cur = cur / f"d{i}"
        _write(cur / "leaf.txt", "x")
        self.assertEqual("depth limit exceeded", G._bounded_tree_scan(deep, lambda _c, _l, _d: False, max_depth=2))

        self.assertEqual("time budget exceeded", G._bounded_tree_scan(wide, lambda _c, _l, _d: False, deadline=time.monotonic() - 1.0))

    def test_bounded_tree_scan_sort_deterministic_and_early_stop(self) -> None:
        root = self.base / "sort"
        for name in ("c.txt", "a.txt", "b.txt"):
            _write(root / name, "x")
        order: list[str] = []
        self.assertEqual("", G._bounded_tree_scan(root, lambda c, _l, _d: (order.append(c.name) or False), sort_entries=True))
        self.assertEqual(["a.txt", "b.txt", "c.txt"], order)
        stopped: list[str] = []
        self.assertEqual("", G._bounded_tree_scan(root, lambda c, _l, _d: (stopped.append(c.name) or c.name == "b.txt"), sort_entries=True))
        self.assertEqual(["a.txt", "b.txt"], stopped)

    def test_contains_nested_git_fails_closed_on_bounds(self) -> None:
        nm = self.base / "node_modules"
        for i in range(8):
            _write(nm / f"pkg{i}" / "index.js", "x")
        self.assertFalse(G._contains_nested_git(nm))
        with mock.patch.object(G, "_TREE_WALK_MAX_ENTRIES", 3), redirect_stderr(io.StringIO()):
            self.assertTrue(G._contains_nested_git(nm))
        with mock.patch.object(G, "_TREE_WALK_MAX_DEPTH", 0), redirect_stderr(io.StringIO()):
            self.assertTrue(G._contains_nested_git(nm))
        with mock.patch.object(G, "_TREE_WALK_MAX_SECONDS", -1.0), redirect_stderr(io.StringIO()):
            self.assertTrue(G._contains_nested_git(nm))
        with mock.patch.object(G.os, "scandir", side_effect=PermissionError("denied")), redirect_stderr(io.StringIO()):
            self.assertTrue(G._contains_nested_git(nm))

    def test_ce_self_cleanup_fails_closed_on_bounds_and_symlinks(self) -> None:
        wt = self.base / "wt"
        for rel in (".chaos-engine-state/sub", ".chaos-engine/sub", "extra/sub"):
            for i in range(5):
                _write(wt / rel / f"f{i}.txt", "x")
        with mock.patch.object(G, "_TREE_WALK_MAX_ENTRIES", 2), redirect_stderr(io.StringIO()):
            for line in ("?? .chaos-engine-state/", "?? .chaos-engine/", "?? extra/"):
                ok, bad = G._is_ce_self_cleanup_entry(wt, line, adopted={}, primary=None)
                self.assertFalse(ok, line)
                self.assertEqual(line[3:].rstrip("/"), bad)
        # Small clean .chaos-engine-state/ still allowed; symlink still refused.
        ok, _ = G._is_ce_self_cleanup_entry(wt, "?? .chaos-engine-state/", adopted={}, primary=None)
        self.assertTrue(ok)
        (wt / ".chaos-engine-state" / "link").symlink_to(self.base)
        ok, bad = G._is_ce_self_cleanup_entry(wt, "?? .chaos-engine-state/", adopted={}, primary=None)
        self.assertFalse(ok)
        self.assertEqual(".chaos-engine-state/link", bad)

    def test_walk_preexist_root_bounded_and_delete_check_code_fast(self) -> None:
        root = self.base / "pre"
        for i in range(10):
            _write(root / f"d{i}" / "a.txt", "x")
        paths: set[str] = set()
        inodes: set[str] = set()
        self.assertEqual("entry limit exceeded", G._walk_preexist_root(root, paths, inodes, 50_000, max_entries=4))
        self.assertLessEqual(len(paths), 4)
        self.assertEqual("depth limit exceeded", G._walk_preexist_root(root, set(), set(), 50_000, max_depth=0))
        self.assertEqual("time budget exceeded", G._walk_preexist_root(root, set(), set(), 50_000, deadline=time.monotonic() - 1.0))

        # End-to-end delete-check --code remains bounded on large gitignored node_modules.
        repo = self.base / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _write(repo / ".gitignore", "node_modules/\n")
        _git(repo, "add", ".gitignore")
        _git(repo, "commit", "-qm", "init")
        nm = repo / "node_modules"
        for i in range(25):
            _write(nm / f"p{i}" / "index.js", "module.exports = 1;\n")
        with mock.patch.object(G, "DEFAULT_ALLOW", ()), \
             mock.patch.object(G, "_TREE_WALK_MAX_ENTRIES", 5), \
             mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.base / "state")}), \
             redirect_stderr(io.StringIO()):
            t0 = time.monotonic()
            refused = G.block_reason(f"rm -rf -- {nm}", repo, repo)
            code = G.request_code([nm])
            reason, warnings = G.check(f"rm -rf -- {nm}", repo, repo, code)
            elapsed = time.monotonic() - t0
        self.assertNotEqual("", refused)
        self.assertEqual("", reason)
        self.assertTrue(warnings)
        self.assertLess(elapsed, 15.0)


class DeleteGuardSameFsMv1232Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.p_allow = mock.patch.object(G, "DEFAULT_ALLOW", ())
        self.p_allow.start()
        self.addCleanup(self.p_allow.stop)
        self.src = self.base / "remotion" / "node_modules"
        _write(self.src / "pkg" / "index.js", "ok")
        self.dst_parent = self.base / "archive"
        self.dst_parent.mkdir(parents=True)

    def reason(self, cmd: str, cwd: Path | None = None) -> str:
        return G.block_reason(cmd, cwd or self.base, None)

    def test_same_fs_no_clobber_allowed(self) -> None:
        self.assertEqual("", self.reason(f"mv -n {self.src} {self.dst_parent / 'node_modules'}"))
        self.assertEqual("", self.reason(f"mv --no-clobber {self.src} {self.dst_parent}"))
        self.assertEqual("", self.reason(f"mv -nv -t {self.dst_parent} {self.src}"))

    def test_negative_cases_refused(self) -> None:
        # Without -n stays refused (preserves #7251).
        self.assertIn("outside git", self.reason(f"mv {self.src} {self.dst_parent / 'node_modules'}"))

        # Overwrite / unsafe flags refused even with -n.
        dst = self.dst_parent / "nm2"
        for flags in (
            "-n -f", "-nf", "-n --force", "-n -b", "-n --backup=numbered",
            "-n -u", "-n --update=all", "-n -i", "-n -S .bak", "-n -T",
            "-n --exchange", "-n --strip-trailing-slashes",
        ):
            self.assertNotEqual("", self.reason(f"mv {flags} {self.src} {dst}"), flags)
        self.assertNotEqual("", self.reason(f"mv -n {self.src} -f {dst}"))

        # Existing file / existing landing entry / symlink dest refused.
        existing = _write(self.base / "existing.txt", "keep")
        self.assertNotEqual("", self.reason(f"mv -n {self.src} {existing}"))
        _write(self.dst_parent / "node_modules" / "keep.txt", "keep")
        self.assertNotEqual("", self.reason(f"mv -n {self.src} {self.dst_parent}"))
        sym_dst = self.base / "sym_dst"
        sym_dst.symlink_to(self.dst_parent)
        self.assertNotEqual("", self.reason(f"mv -n {self.src} {sym_dst}"))

        # Traversal, trailing slash, symlink source, symlink parent outside root.
        self.assertNotEqual("", self.reason(f"mv -n {self.src} {self.base}/archive/../archive/x"))
        self.assertNotEqual("", self.reason(f"mv -n {self.src}/ {self.base / 'new_nm'}"))
        sym_src = self.base / "sym_src"
        sym_src.symlink_to(self.src)
        moved_sym = self.base / "moved_sym"
        self.assertFalse(G._mv_same_fs_non_overwrite([(str(sym_src), None)], (str(moved_sym), None), ["-n", str(sym_src), str(moved_sym)], self.base))
        self.assertNotEqual("", self.reason(f"mv -n {sym_src}/ {moved_sym}"))
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        _write(outside / "file.txt", "outside")
        sym_dir = self.base / "sym_out"
        sym_dir.symlink_to(outside)
        self.assertNotEqual("", self.reason(f"mv -n {sym_dir / 'file.txt'} {self.base / 'stolen.txt'}"))

        # Trash, /dev/null, never-touch, into self, cwd.
        trash = self.base / ".Trash-1000"
        trash.mkdir()
        self.assertNotEqual("", self.reason(f"mv -n {self.src} {trash / 'node_modules'}"))
        self.assertNotEqual("", self.reason(f"mv -n {self.src} /dev/null"))
        yt_src = _write(self.base / "yt" / "clip.mp4", "raw")
        self.assertIn("never-touch", self.reason(f"mv -n {yt_src} {self.base / 'moved.mp4'}"))
        self.assertNotEqual("", self.reason(f"mv -n {self.src} {self.src / 'sub'}"))
        self.assertNotEqual("", self.reason(f"mv -n {self.src} {self.base / 'rel'}", cwd=self.src))

        # Duplicate basenames into directory.
        a = _write(self.base / "d1" / "same.txt", "1")
        b = _write(self.base / "d2" / "same.txt", "2")
        d_target = self.base / "dup_dst"
        d_target.mkdir()
        self.assertNotEqual("", self.reason(f"mv -n {a} {b} {d_target}"))

        # Cross-FS & mountpoint check via mocked lstat st_dev.
        real_lstat = os.lstat
        dst_parent_s = os.path.normpath(str(self.dst_parent))
        src_s = os.path.normpath(str(self.src))
        def _diff_dev(p: os.PathLike[str] | str, *args: object, **kwargs: object) -> os.stat_result:
            st = real_lstat(p, *args, **kwargs)
            fake_dev = 999 if os.path.normpath(os.fspath(p)) == dst_parent_s else st.st_dev
            return os.stat_result((st.st_mode, st.st_ino, fake_dev, st.st_nlink, st.st_uid, st.st_gid, st.st_size, st.st_atime, st.st_mtime, st.st_ctime))
        with mock.patch.object(G.os, "lstat", side_effect=_diff_dev):
            self.assertNotEqual("", self.reason(f"mv -n {self.src} {self.base / 'archive' / 'x'}"))
        def _mount_dev(p: os.PathLike[str] | str, *args: object, **kwargs: object) -> os.stat_result:
            st = real_lstat(p, *args, **kwargs)
            fake_dev = 777 if os.path.normpath(os.fspath(p)) == src_s else st.st_dev
            return os.stat_result((st.st_mode, st.st_ino, fake_dev, st.st_nlink, st.st_uid, st.st_gid, st.st_size, st.st_atime, st.st_mtime, st.st_ctime))
        with mock.patch.object(G.os, "lstat", side_effect=_mount_dev):
            self.assertNotEqual("", self.reason(f"mv -n {self.src} {self.base / 'new_x'}"))

        # Moving out of git repo with mv -n stays refused; moving repo root (.git) refused.
        repo = self.base / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        rf = _write(repo / "keep.txt", "only")
        self.assertIn("untracked", self.reason(f"mv -n {rf} {self.base / 'outside.txt'}", cwd=repo))
        self.assertNotEqual("", self.reason(f"mv -n {repo} {self.base / 'moved_repo'}"))


class DeleteGuardRunnerConfig1232Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.p_allow = mock.patch.object(G, "DEFAULT_ALLOW", ())
        self.p_allow.start()
        self.addCleanup(self.p_allow.stop)

    def _make_runner(self, name: str, script: str, *, with_listener: bool = True, script_name: str = "config.sh") -> Path:
        rdir = self.base / name
        rdir.mkdir(parents=True, exist_ok=True)
        if with_listener:
            _write(rdir / "bin" / "Runner.Listener", "#!/bin/sh\n")
        p = _write(rdir / script_name, script)
        os.chmod(p, 0o755)
        return rdir

    def test_official_runner_config_sh_allowed(self) -> None:
        script = (
            "#!/bin/bash\n"
            'LDCONFIG_COMMAND="ldconfig"\n'
            'if [ ! -x "$(command -v ldconfig)" ]; then\n'
            '    LDCONFIG_COMMAND="/sbin/ldconfig"\n'
            "fi\n"
            "$LDCONFIG_COMMAND -p | grep -q libicu\n"
            '$LDCONFIG_COMMAND -NXv /usr/lib\n'
            './bin/Runner.Listener configure "$@"\n'
        )
        rdir = self._make_runner("runner", script)
        self.assertEqual("", G.block_reason("./config.sh --url https://github.com/org/repo --token X", rdir, rdir))
        self.assertEqual("", G.block_reason("./config.sh --name rog-automatest-website --labels clean,linux", rdir, rdir))
        self.assertEqual("", G.block_reason("bash ./config.sh --url x --labels clean", rdir, rdir))
        self.assertEqual("", G.block_reason(f"cd {self.base}/runner && ./config.sh --labels clean", self.base, self.base))
        self.assertEqual("", G.block_reason("bash -c 'cd . && ./config.sh --labels clean'", rdir, rdir))

        cmd_sub = (
            "#!/bin/bash\n"
            'LDCONFIG_COMMAND="$(command -v ldconfig || echo /sbin/ldconfig)"\n'
            "$LDCONFIG_COMMAND -NXv /usr/lib\n"
            './bin/Runner.Listener configure "$@"\n'
        )
        rdir2 = self._make_runner("runner2", cmd_sub)
        self.assertEqual("", G.block_reason("./config.sh --labels clean", rdir2, rdir2))

    def test_spoofed_config_sh_and_injections_refused(self) -> None:
        good = (
            "#!/bin/bash\n"
            'LDCONFIG_COMMAND="ldconfig"\n'
            "$LDCONFIG_COMMAND -p\n"
            './bin/Runner.Listener configure "$@"\n'
        )
        # Missing bin/Runner.Listener, wrong script name, inline bash -c.
        no_bin = self._make_runner("no_bin", good, with_listener=False)
        self.assertIn("computed command head", G.block_reason("./config.sh --labels clean", no_bin, no_bin))
        wrong = self._make_runner("wrong", good, script_name="evil.sh")
        self.assertIn("computed command head", G.block_reason("./evil.sh --labels clean", wrong, wrong))
        self.assertIn("computed command head", G.block_reason(good.replace("configure", "clean"), self.base, self.base))

        # Symlinked bin/Runner.Listener and symlinked config.sh.
        sym_bin = self.base / "sym_bin"
        sym_bin.mkdir()
        real_listener = _write(self.base / "real_bin" / "Runner.Listener", "#!/bin/sh\n")
        (sym_bin / "bin").symlink_to(real_listener.parent)
        _write(sym_bin / "config.sh", good)
        self.assertIn("computed command head", G.block_reason("./config.sh --labels clean", sym_bin, sym_bin))

        sym_cfg = self._make_runner("sym_cfg_src", good)
        target_dir = self.base / "sym_cfg"
        _write(target_dir / "bin" / "Runner.Listener", "#!/bin/sh\n")
        (target_dir / "config.sh").symlink_to(sym_cfg / "config.sh")
        self.assertFalse(G._is_official_runner_config_sh(target_dir / "config.sh", good))

        # Spoofed config.sh with rm, bad LDCONFIG_COMMAND, eval, printf -v, alias, shadow fn, bad flags.
        spoofed_cases = {
            "rm_inside": good + "rm -rf precious.txt\n",
            "bad_assign": good.replace('"ldconfig"', '"rm"'),
            "bad_branch": good + 'if false; then LDCONFIG_COMMAND="rm"; fi\n',
            "append": good + 'LDCONFIG_COMMAND+=""\n',
            "eval": good + "eval echo ok\n",
            "printf_v": good + "printf -v LDCONFIG_COMMAND rm\n",
            "read_var": good + "read -r LDCONFIG_COMMAND\n",
            "nameref": good + "declare -n X=LDCONFIG_COMMAND\n",
            "shadow_fn": "ldconfig() { rm -f x; }\n" + good,
            "alias": "alias ldconfig=rm\n" + good,
            "flag_r": good.replace("-p", "-r /tmp"),
            "flag_f": good.replace("-p", "-f /etc/ld.so.conf"),
            "no_flags": good.replace("-p", ""),
            "heredoc": good + "cat <<'EOF'\nLDCONFIG_COMMAND=rm\nEOF\n",
        }
        for tag, body in spoofed_cases.items():
            d = self._make_runner(f"spoof_{tag}", body)
            if tag == "rm_inside":
                _write(d / "precious.txt", "keep")
            self.assertNotEqual("", G.block_reason("./config.sh --labels clean", d, d), tag)

        # Outer command overriding LDCONFIG_COMMAND or chaining leaked context.
        ok_dir = self._make_runner("ok_outer", good)
        self.assertIn("computed command head", G.block_reason("LDCONFIG_COMMAND=rm ./config.sh --labels clean", ok_dir, ok_dir))
        self.assertIn("computed command head", G.block_reason("./config.sh --labels clean && $LDCONFIG_COMMAND -p", ok_dir, ok_dir))


if __name__ == "__main__":
    unittest.main()
