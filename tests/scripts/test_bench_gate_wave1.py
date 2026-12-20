"""Wave-1 tests for bench_gate.py (#1068) and self_modify.py worktree/mutant gate (#1069)."""
from __future__ import annotations

import contextlib, io, json, os, stat, subprocess, sys, tempfile, unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
