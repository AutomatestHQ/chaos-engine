"""Wave-1 tests for bench_gate.py (#1068) and self_modify.py worktree/mutant gate (#1069)."""
from __future__ import annotations

import contextlib, hashlib, io, json, os, stat, subprocess, sys, tempfile, types, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import bench_gate as bg  # noqa: E402
from runtime import self_modify as sm  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


def _init_repo(tmp: str) -> Path:
    repo = Path(tmp)
    (repo / ".chaos-engine").mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    (repo / "calc.py").write_text(
        "def score(x):\n    if x > 10:\n        return x + 2\n    return 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-m", "init")
    return repo


def _make_patch(repo: Path, rel: str, new_text: str) -> str:
    p = repo / rel
    old = p.read_text(encoding="utf-8")
    p.write_text(new_text, encoding="utf-8")
    diff = _git(repo, "diff", rel)
    p.write_text(old, encoding="utf-8")
    return diff


class BenchGateTests(unittest.TestCase):
    def test_latin_square_and_mix_u32_determinism(self):
        self.assertEqual(bg.mix_u32(42, bg.ORDER_SALT), bg.mix_u32(42, bg.ORDER_SALT))
        sched = bg.build_schedule(6, seed=7)
        self.assertEqual(sched, bg.build_schedule(6, seed=7))
        for slot in range(3):
            counts = {s: sum(1 for r in sched if r[slot] == s) for s in bg.SIDES}
            self.assertEqual(counts, {"base": 2, "cand": 2, "control": 2})

    def test_evaluate_verdicts_and_rss_table(self):
        rss_ok = [20.0] * 7
        cases = [
            ("faster", [1.00] * 7, [0.85] * 7, [1.00] * 7, rss_ok, [21.0] * 7, 3.0, "FASTER", 0, None),
            ("slower", [1.00] * 7, [1.20] * 7, [1.00] * 7, rss_ok, rss_ok, 3.0, "SLOWER", 1, None),
            ("tiny_gain", [1.00] * 7, [0.985] * 7, [1.00] * 7, rss_ok, rss_ok, 3.0, "INCONCLUSIVE", 3, "below_threshold_ci"),
            ("noisy", [0.8, 1.2, 0.9, 1.1, 1.0, 0.85, 1.15], [0.78, 1.18, 0.88, 1.08, 0.98, 0.83, 1.13], [0.85, 1.15, 0.9, 1.1, 1.0, 0.9, 1.1], rss_ok, rss_ok, 3.0, "INCONCLUSIVE", 3, "below_threshold_ci"),
            ("missing_rss", [1.00] * 7, [0.80] * 7, [1.00] * 7, [20.0] * 6 + [0.0], rss_ok, 3.0, "INCONCLUSIVE", 3, "missing_rss_telemetry"),
            ("rss_blowup", [1.00] * 7, [0.80] * 7, [1.00] * 7, rss_ok, [24.0] * 7, 3.0, "INCONCLUSIVE", 3, "rss_limit_exceeded"),
            ("too_few", [1.0, 1.0], [0.5, 0.5], [1.0, 1.0], [10.0, 10.0], [10.0, 10.0], 3.0, "INCONCLUSIVE", 3, "insufficient_or_invalid_samples"),
        ]
        for nm, b, c, ctrl, br, cr, mg, exp_v, exp_c, exp_r in cases:
            with self.subTest(case=nm):
                out = bg.evaluate_timings(b, c, ctrl, base_rss_mib=br, cand_rss_mib=cr, min_gain_pct=mg, seed=3)
                self.assertEqual((out["verdict"], out["exit_code"], out["reason"]), (exp_v, exp_c, exp_r))
        a = bg.evaluate_timings([1.0] * 7, [0.85] * 7, [1.0] * 7, base_rss_mib=rss_ok, cand_rss_mib=rss_ok, seed=9)
        b = bg.evaluate_timings([1.0] * 7, [0.85] * 7, [1.0] * 7, base_rss_mib=rss_ok, cand_rss_mib=rss_ok, seed=9)
        self.assertEqual(a["ci_ab"], b["ci_ab"])

    def test_thermal_drift_neutralized_by_abc_cba(self):
        seq_b = [1.0 + 0.02 * i for i in range(6)]
        seq_c = [1.0 + 0.02 * (i + 6) for i in range(6)]
        self.assertLess(seq_b[2] / seq_c[2], 0.92)
        buckets: dict[str, list[float]] = {s: [] for s in bg.SIDES}
        step = 0
        for rnd in bg.build_schedule(6, seed=1):
            for side in rnd:
                buckets[side].append(1.0 + 0.02 * step); step += 1
        out = bg.evaluate_timings(buckets["base"], buckets["cand"], buckets["control"], base_rss_mib=[10.0] * 6, cand_rss_mib=[10.0] * 6, seed=1)
        self.assertNotEqual(out["verdict"], "FASTER")
        self.assertAlmostEqual(out["median_ratio"], 1.0, delta=0.05)

    def test_rss_normalization_and_command_safety(self):
        self.assertAlmostEqual(bg.normalize_ru_maxrss_mib(1024.0, platform="linux"), 1.0)
        self.assertAlmostEqual(bg.normalize_ru_maxrss_mib(1048576.0, platform="darwin"), 1.0)
        self.assertAlmostEqual(bg.normalize_ru_maxrss_mib(2097152.0, platform="win32"), 2.0)
        self.assertIsNone(bg.normalize_ru_maxrss_mib(0.0, platform="linux"))
        self.assertEqual(bg.validate_command("python3 -c 'x = 1; print(x)'")[:2], ["python3", "-c"])
        for bad in ("cat .env", "echo hi; rm -rf /", "sudo ls", "echo $(id)"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError): bg.validate_command(bad)

    def test_rog_guard_cooldown_abort_drift_and_vram(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            clk = [0.0]
            snaps = iter([{"cpu_c": 89.0, "gpu_c": 60.0, "vram_mib": 1000.0}, {"cpu_c": 84.0, "gpu_c": 60.0, "vram_mib": 1000.0}])
            ok = bg.check_rog_guard(project=proj, probe_fn=lambda: next(snaps), sleep_fn=lambda s: clk.__setitem__(0, clk[0] + s), monotonic_fn=lambda: clk[0])
            self.assertTrue(ok["ok"]); self.assertGreater(ok["waited_s"], 0.0)
            for tag, snap, init_c, exp_status in (
                ("hot", {"cpu_c": 96.0, "gpu_c": 60.0, "vram_mib": 1000.0}, None, "thermal_abort"),
                ("vram", {"cpu_c": 60.0, "gpu_c": 60.0, "vram_mib": 4741.0}, None, "vram_limit_exceeded"),
                ("drift", {"cpu_c": 75.0, "gpu_c": 60.0, "vram_mib": 1000.0}, 70.0, "thermal_drift"),
            ):
                with self.subTest(tag=tag):
                    res = bg.check_rog_guard(initial_cpu_c=init_c, project=proj, probe_fn=lambda s=snap: s)
                    self.assertFalse(res["ok"]); self.assertEqual(res["status"], exp_status)
            self.assertTrue((proj / ".chaos-engine-state" / "env-blockers.jsonl").is_file())

    def test_close_call_extension_and_cli(self):
        b_seq = [1.00, 1.01, 0.99, 1.00, 1.00, 1.01, 0.99] + [1.00] * 14
        c_seq = [0.89, 1.04, 0.95, 0.96, 0.91, 1.05, 0.95] + [0.95] * 14
        idx = {"base": 0, "cand": 0, "control": 0}
        orig_run, orig_ov = bg._run_once, bg.measure_spawn_overhead
        def fake_run(argv, cwd=None, timeout_s=120.0):
            tag = argv[0]
            if tag not in idx: return (0.001, 10.0, 0)
            i = idx[tag]; idx[tag] += 1
            val = (b_seq if tag != "cand" else c_seq)[min(i - 1, 20)] if i > 0 else 1.0
            return (val, 10.0, 0)
        try:
            bg._run_once, bg.measure_spawn_overhead = fake_run, lambda argv, samples=3: 0.0
            res = bg.run_benchmark("base", "cand", control_cmd="control", runs=7, max_runs=21, warmup=1, probe_fn=lambda: {"cpu_c": None, "gpu_c": None, "vram_mib": None})
        finally:
            bg._run_once, bg.measure_spawn_overhead = orig_run, orig_ov
        self.assertEqual(res.get("extended_from"), 7)
        self.assertEqual(res["runs"], 21)
        py, buf = sys.executable, io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = bg.main(["--base-cmd", f'"{py}" -c "pass"', "--cand-cmd", f'"{py}" -c "pass"', "--runs", "3", "--max-runs", "3", "--warmup", "0", "--json"])
        doc = json.loads(buf.getvalue())
        self.assertIn(rc, (0, 1, 3))
        self.assertIn("spawn_overhead_ms", doc)

    def test_split_command_nt_strips_quotes_and_preserves_escapes(self):
        self.assertEqual(
            bg.split_command(r'"C:\Program Files\Python\python.exe" -c "pass"', posix=False),
            [r"C:\Program Files\Python\python.exe", "-c", "pass"],
        )
        self.assertEqual(
            bg.split_command(r'"C:\py.exe" -c "import calc; print(\"token=sk-secret999\")"', posix=False),
            [r"C:\py.exe", "-c", 'import calc; print("token=sk-secret999")'],
        )
        self.assertEqual(
            bg.split_command("python3 -c 'x = 1; print(x)'", posix=False),
            ["python3", "-c", "'x", "=", "1;", "print(x)'"],
        )
        self.assertEqual(
            bg.split_command('python3 -c "x = 1; print(x)"', posix=False),
            ["python3", "-c", "x = 1; print(x)"],
        )
        self.assertEqual(bg.split_command(r'"a\\"', posix=False), ["a\\"])
        with self.assertRaises(ValueError):
            bg.split_command('"unclosed', posix=False)

    def test_win_bind_api_declares_explicit_ctypes_signatures(self):
        class _Fn:
            def __init__(self, ret=0):
                self.argtypes = None
                self.restype = None
                self._ret = ret

            def __call__(self, *args):
                return self._ret

        h64 = 0x1_0000_0040
        k32 = types.SimpleNamespace(
            CreateJobObjectW=_Fn(h64),
            AssignProcessToJobObject=_Fn(1),
            QueryInformationJobObject=_Fn(0),
            CloseHandle=_Fn(1),
        )
        psapi = types.SimpleNamespace(GetProcessMemoryInfo=_Fn(0))
        wt = types.SimpleNamespace(HANDLE=object(), LPVOID=object(), LPCWSTR=object(), BOOL=object(), DWORD=object())
        ct = types.SimpleNamespace(
            c_int=object(),
            c_uint64=int,
            c_size_t=int,
            c_int64=int,
            POINTER=lambda x: ("PTR", x),
            windll=types.SimpleNamespace(kernel32=k32, psapi=psapi),
        )
        got_k32, got_mem = bg._win_bind_api(ct, wt)
        self.assertIs(got_k32, k32)
        self.assertIs(got_mem, psapi.GetProcessMemoryInfo)
        self.assertIs(k32.CreateJobObjectW.restype, wt.HANDLE)
        self.assertEqual(k32.CreateJobObjectW.argtypes, [wt.LPVOID, wt.LPCWSTR])
        self.assertIs(k32.AssignProcessToJobObject.restype, wt.BOOL)
        self.assertEqual(k32.AssignProcessToJobObject.argtypes, [wt.HANDLE, wt.HANDLE])
        self.assertIs(k32.QueryInformationJobObject.restype, wt.BOOL)
        self.assertEqual(
            k32.QueryInformationJobObject.argtypes,
            [wt.HANDLE, ct.c_int, wt.LPVOID, wt.DWORD, ("PTR", wt.DWORD)],
        )
        self.assertIs(k32.CloseHandle.restype, wt.BOOL)
        self.assertEqual(k32.CloseHandle.argtypes, [wt.HANDLE])
        self.assertIs(psapi.GetProcessMemoryInfo.restype, wt.BOOL)
        self.assertEqual(psapi.GetProcessMemoryInfo.argtypes, [wt.HANDLE, wt.LPVOID, wt.DWORD])

    def test_posix_wait4_timeout_kills_process_group(self):
        if os.name != "posix":
            self.skipTest("POSIX only")
        with self.assertRaises(subprocess.TimeoutExpired):
            bg._run_once([sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=0.1)

    def test_rog_guard_cooldown_timeout_in_pause_band(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            clk = [0.0]
            res = bg.check_rog_guard(
                project=proj,
                probe_fn=lambda: {"cpu_c": 89.0, "gpu_c": 60.0, "vram_mib": 1000.0},
                sleep_fn=lambda s: clk.__setitem__(0, clk[0] + s),
                monotonic_fn=lambda: clk[0],
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "thermal_cooldown_timeout")
            self.assertGreaterEqual(res["waited_s"], bg.THERMAL_WAIT_S)
            clk2 = [0.0]
            snaps = iter([
                {"cpu_c": 89.0, "gpu_c": 60.0, "vram_mib": 1000.0},
                {"cpu_c": 87.9, "gpu_c": 60.0, "vram_mib": 1000.0},
            ])
            ok = bg.check_rog_guard(
                project=proj,
                probe_fn=lambda: next(snaps),
                sleep_fn=lambda s: clk2.__setitem__(0, clk2[0] + s),
                monotonic_fn=lambda: clk2[0],
            )
            self.assertTrue(ok["ok"])


class SelfModifyWorktreeTests(unittest.TestCase):
    def test_witness_scrub_tolerance_and_mutants(self):
        secret = "sk-abc1234567890XYZ"
        hi = "aB3dE5fG7hJ9kL2mN4pQ6rS8"
        scrubbed = sm.scrub_witness_text(f"tok={secret} api_key=mysecretvalue123 {hi}")
        self.assertNotIn(secret, scrubbed); self.assertNotIn("mysecretvalue123", scrubbed); self.assertNotIn(hi, scrubbed)
        with tempfile.TemporaryDirectory() as tmp:
            wp = Path(tmp) / "witness.json"
            ok = sm.compare_witnesses(
                {"exit_code": 0, "stdout": 'ts=123\n{"v": 1.0000000001}\n', "output_files": {"a": "h1"}},
                {"exit_code": 0, "stdout": 'ts=999\n{"v": 1.0000000002}\n', "output_files": {"a": "h1"}},
                ignore_line_regex=r"^ts=", witness_path=wp,
            )
            self.assertTrue(ok["equivalent"])
            if os.name == "posix": self.assertEqual(stat.S_IMODE(wp.stat().st_mode), 0o600)
            bad = sm.compare_witnesses({"exit_code": 0, "stdout": "ok"}, {"exit_code": 0, "stdout": "ok"}, control={"exit_code": 0, "stdout": "flaky"})
            self.assertFalse(bad["equivalent"]); self.assertIn("control_stdout_mismatch", bad["reasons"])
        src = "def f(x):\n    if x > 0:\n        return x + 1\n    return 0\n"
        muts = sm.generate_ast_mutants(src, func_name="f", limit=3)
        self.assertEqual([k for k, _ in muts], ["compare_invert", "const_perturb", "branch_skip"])

    def test_worktree_trial_mutants_apply_and_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(tmp)
            orig = (repo / "calc.py").read_text(encoding="utf-8")
            patch = _make_patch(repo, "calc.py", "def score(x):\n    if x > 10:\n        return x + 1 + 1\n    return 0\n")
            py = sys.executable
            strong = f'"{py}" -c "import calc; assert calc.score(11) == 13 and calc.score(2) == 0"'
            vacuous = f'"{py}" -c "pass"'
            wcmd = f'"{py}" -c "import calc; print(calc.score(11)); print(\\"token=sk-secret999999999\\")"'
            sess = sm.run_worktree_trial("s-ok", patch, project=repo, witness_cmd=wcmd, mutant_file="calc.py", mutant_func="score", check_cmd=strong)
            self.assertTrue(sess["witness"]["equivalent"])
            self.assertTrue(sess["mutants"]["ok"]); self.assertGreater(sess["mutants"]["killed"], 0)
            self.assertEqual((repo / "calc.py").read_text(encoding="utf-8"), orig)
            self.assertEqual(len(_git(repo, "worktree", "list").splitlines()), 1)
            excl = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
            self.assertIn(".chaos-engine-state/bench-sessions/", excl)
            wjson = (repo / ".chaos-engine-state" / "bench-sessions" / "s-ok" / "witness.json").read_text(encoding="utf-8")
            self.assertNotIn("sk-secret999999999", wjson)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE((repo / ".chaos-engine-state" / "bench-sessions" / "s-ok").stat().st_mode), 0o700)
            bad_sess = sm.run_worktree_trial("s-weak", patch, project=repo, mutant_file="calc.py", mutant_func="score", check_cmd=vacuous)
            self.assertEqual((bad_sess["mutants"]["status"], bad_sess["mutants"]["exit_code"]), ("ORACLE_INSENSITIVE", 3))
            with self.assertRaises(ValueError):
                sm.apply_patch("s-weak", patch, project=repo, bench_result={"verdict": "FASTER"}, witness_result={"equivalent": True}, mutant_result=bad_sess["mutants"])
            with self.assertRaises(ValueError):
                sm.apply_patch("s-ok", patch, project=repo, bench_result={"verdict": "INCONCLUSIVE"}, witness_result=sess["witness"], mutant_result=sess["mutants"])
            ap = sm.apply_patch("s-ok", patch, project=repo, bench_result={"verdict": "FASTER"}, witness_result=sess["witness"], mutant_result=sess["mutants"])
            self.assertTrue(ap["applied"])
            self.assertIn("x + 1 + 1", (repo / "calc.py").read_text(encoding="utf-8"))
            (repo / "calc.py").write_text("tampered\n", encoding="utf-8")
            with self.assertRaises(ValueError): sm.undo_patch("s-ok", project=repo)
            (repo / "calc.py").write_text("def score(x):\n    if x > 10:\n        return x + 1 + 1\n    return 0\n", encoding="utf-8")
            un = sm.undo_patch("s-ok", project=repo)
            self.assertTrue(un["undone"])
            self.assertEqual((repo / "calc.py").read_text(encoding="utf-8"), orig)
            with self.assertRaises(subprocess.CalledProcessError):
                sm.run_worktree_trial("s-bad", "--- a/calc.py\n+++ b/calc.py\n@@ -1 +1 @@\n-nope\n+yes\n", project=repo)
            self.assertEqual(len(_git(repo, "worktree", "list").splitlines()), 1)

    def test_apply_patch_rejects_swapped_patch_and_post_sha_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(tmp)
            orig = (repo / "calc.py").read_text(encoding="utf-8")
            p1 = _make_patch(repo, "calc.py", "def score(x):\n    if x > 10:\n        return x + 1 + 1\n    return 0\n")
            p_evil = _make_patch(repo, "calc.py", "def score(x):\n    return 999\n")
            sess = sm.run_worktree_trial("s-swap", p1, project=repo)
            self.assertEqual(sess["patch_sha256"], hashlib.sha256(p1.encode("utf-8")).hexdigest())
            gates = {"bench_result": {"verdict": "FASTER"}, "witness_result": {"equivalent": True}, "mutant_result": {"ok": True}}
            with self.assertRaisesRegex(ValueError, "patch SHA-256"):
                sm.apply_patch("s-swap", p_evil, project=repo, **gates)
            self.assertEqual((repo / "calc.py").read_text(encoding="utf-8"), orig)
            sp = repo / ".chaos-engine-state" / "bench-sessions" / "s-swap" / "session.json"
            no_hash = dict(sess)
            no_hash.pop("patch_sha256")
            sp.write_text(json.dumps(no_hash), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "patch SHA-256"):
                sm.apply_patch("s-swap", p1, project=repo, **gates)
            bad_post = dict(sess)
            bad_post["post_sha256"] = {"calc.py": "0" * 64}
            sp.write_text(json.dumps(bad_post), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "post-image SHA-256"):
                sm.apply_patch("s-swap", p1, project=repo, **gates)
            self.assertEqual((repo / "calc.py").read_text(encoding="utf-8"), orig)
            self.assertFalse((sp.parent / "journal.json").exists())

    def test_patch_paths_rejects_escapes_quotes_renames_symlinks_and_case_variants(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(tmp)
            bad_patches = [
                '--- /dev/null\n+++ "b/.git/config"\n',
                "--- /dev/null\n+++ b/.git\\config\n",
                'diff --git "a/calc.py" "b/calc.py"\n--- a/calc.py\n+++ b/calc.py\n',
                "--- /dev/null\n+++ b/.GIT/config\n",
                "--- /dev/null\n+++ b/sub/.Git/hooks/pre-commit\n",
                "--- a/IDENTITY.MD\n+++ b/IDENTITY.MD\n",
                "--- a/Companions/Ethics-Card.MD\n+++ b/Companions/Ethics-Card.MD\n",
                "rename from calc.py\nrename to evil.py\n--- a/calc.py\n+++ b/evil.py\n",
                "copy from calc.py\ncopy to evil.py\n--- a/calc.py\n+++ b/evil.py\n",
                "new file mode 120000\n--- /dev/null\n+++ b/link\n",
                "deleted file mode 120000\n--- a/link\n+++ /dev/null\n",
                "old mode 120000\nnew mode 100644\n--- a/link\n+++ b/link\n",
                "old mode 100644\nnew mode 120000\n--- a/calc.py\n+++ b/calc.py\n",
                "index 1111111..2222222 120000\n--- a/link\n+++ b/link\n",
                "--- a/../outside.py\n+++ b/../outside.py\n",
                "--- /etc/passwd\n+++ /etc/passwd\n",
                "--- /dev/null\n+++ b/C:/Windows/win.ini\n",
                "--- /dev/null\n+++ b/c:foo\n",
                "--- a/calc.py\x00.txt\n+++ b/calc.py\n",
            ]
            for patch in bad_patches:
                with self.subTest(patch=patch.splitlines()[0]):
                    with self.assertRaises(ValueError):
                        sm._patch_paths(patch, repo)
            if os.name == "posix":
                outside = Path(tempfile.mkdtemp())
                try:
                    (repo / "linkdir").symlink_to(outside)
                    (repo / "linkfile").symlink_to(repo / "calc.py")
                    with self.assertRaisesRegex(ValueError, "symlink"):
                        sm._patch_paths("--- /dev/null\n+++ b/linkdir/evil.py\n", repo)
                    with self.assertRaisesRegex(ValueError, "symlink"):
                        sm._patch_paths("--- a/linkfile\n+++ b/linkfile\n", repo)
                    with self.assertRaisesRegex(ValueError, "symlink"):
                        sm._safe_rel_path(repo, "linkdir/evil.py", label="staged target")
                finally:
                    (repo / "linkdir").unlink(missing_ok=True)
                    (repo / "linkfile").unlink(missing_ok=True)
                    outside.rmdir()

    def test_write_bytes_atomic_cleanup_and_bearer_scrub(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out.txt"
            with mock.patch("os.replace", side_effect=OSError("boom")):
                with self.assertRaises(OSError):
                    sm._write_bytes_atomic(target, b"payload")
            self.assertEqual([p.name for p in Path(tmp).iterdir() if p.name.startswith(".ce-tmp-")], [])
            self.assertFalse(target.exists())
        scrubbed = sm.scrub_witness_text("Authorization: Bearer abc123 token=short")
        self.assertIn("Authorization: Bearer [REDACTED]", scrubbed)
        self.assertNotIn("abc123", scrubbed)
        self.assertIn("token=short", scrubbed)
        basic = sm.scrub_witness_text("Authorization: Basic abcdEFGHij")
        self.assertIn("Authorization: Basic [REDACTED]", basic)
        self.assertNotIn("abcdEFGHij", basic)

    def test_r2_patch_paths_binary_mode_only_prefix_and_split_nt_quote(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(tmp)
            r2_bad = [
                "diff --git a/calc.py b/calc.py\nGIT binary patch\nliteral 0\n",
                "diff --git a/calc.py b/calc.py\nBinary files a/calc.py and b/calc.py differ\n",
                "diff --git a/calc.py b/calc.py\nold mode 100644\nnew mode 100755\n",
                "diff --git a/calc.py b/evil.py\n--- a/calc.py\n+++ b/calc.py\n",
                "diff --git a/calc.py b/.git/config\n--- a/calc.py\n+++ b/calc.py\n",
                "--- calc.py\n+++ b/calc.py\n",
                "--- a/calc.py\n+++ evil.py\n",
                "diff --git a/calc.py b/calc.py\n--- a/calc.py\n+++ b/other.py\n",
            ]
            for patch in r2_bad:
                with self.subTest(patch=patch.splitlines()[0]):
                    with self.assertRaises(ValueError):
                        sm._patch_paths(patch, repo)
            self.assertEqual(sm._patch_paths("diff --git a/calc.py b/calc.py\n--- a/calc.py\n+++ b/calc.py\n", repo), ["calc.py"])
        self.assertEqual(bg.split_command("echo O'Brien", posix=False), ["echo", "O'Brien"])


if __name__ == "__main__":
    unittest.main()
