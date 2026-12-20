"""Counterbalanced ABC-CBA bootstrap benchmark, Peak-RSS & ROG thermal/VRAM gate."""
from __future__ import annotations

import argparse, glob, itertools, json, math, os, re, shlex, shutil, statistics, subprocess, sys, time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

_res = __import__("resource") if os.name == "posix" else None
ORDER_SALT, RESAMPLES, MIN_RUNS, DEFAULT_RUNS, DEFAULT_MAX_RUNS, DEFAULT_WARMUP = 3, 2000, 3, 7, 21, 1
DEFAULT_MIN_GAIN_PCT, DEFAULT_MAX_MEM_GROWTH_PCT, NOISE_FLOOR = 3.0, 15.0, 0.005
THERMAL_PAUSE_C, THERMAL_COOLDOWN_CEIL_C, THERMAL_ABORT_C, THERMAL_WAIT_S = 88.0, 90.0, 95.0, 15.0
MAX_THERMAL_DRIFT_C, MAX_VRAM_MIB = 4.0, 4740.0
EXIT_FASTER, EXIT_SLOWER, EXIT_ERROR, EXIT_INCONCLUSIVE = 0, 1, 2, 3
SIDES = ("base", "cand", "control")
_PERMS = tuple(itertools.permutations((0, 1, 2)))
LATIN_SQUARE = ((0, 1, 2), (2, 1, 0), (1, 2, 0), (0, 2, 1), (2, 0, 1), (1, 0, 2))
_DANGER = re.compile(r"(?i)(?:\brm\s+-[a-z]*r[a-z]*f\b|\bsudo\b|\bmkfs\b|\bdd\s+if=|\bcurl\b|\bwget\b|\bchmod\s+777\b|git\s+push\s+(?:--force|-f)\b)")

def _sib(name: str, rel: str | None = None) -> Any | None:
    p = (Path(__file__).resolve().parents[1] / rel) if rel else Path(__file__).resolve().with_name(f"{name}.py")
    if not p.is_file(): return None
    try:
        from hooks import _part_loader
    except ImportError:
        r = str(Path(__file__).resolve().parents[1])
        if r not in sys.path: sys.path.insert(0, r)
        from hooks import _part_loader
    return _part_loader.load_optional(f"_ce_bg_{name}", p)

def _nint(name: str, v: Any) -> int:
    ys = _sib("yield_stats")
    if ys and hasattr(ys, "_check_non_negative_int"): return int(ys._check_non_negative_int(name, v))
    if isinstance(v, bool) or not isinstance(v, int) or v < 0: raise ValueError(f"{name} must be non-negative int")
    return v

def _pct(name: str, v: Any, *, lt100: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(f := float(v)) or f < 0.0 or (lt100 and f >= 100.0):
        raise ValueError(f"{name} out of range: {v!r}")
    return f

def _pos(vals: Sequence[Any]) -> list[float]:
    return [float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0.0]

def mix_u32(seed: int, salt: int = ORDER_SALT) -> int:
    x = (int(seed) ^ (int(salt) * 0x9E3779B1)) & 0xFFFFFFFF
    x = ((x ^ (x >> 16)) * 0x85EBCA6B) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 0xC2B2AE35) & 0xFFFFFFFF
    return (x ^ (x >> 16)) & 0xFFFFFFFF

def build_schedule(rounds: int, seed: int = 0) -> list[tuple[str, str, str]]:
    n, perm = _nint("rounds", rounds), _PERMS[mix_u32(seed, ORDER_SALT) % 6]
    return [tuple(SIDES[perm[s]] for s in LATIN_SQUARE[r % 6]) for r in range(n)]  # type: ignore[misc]

def _unquoted_meta(cmd: str) -> bool:
    q, i, n = None, 0, len(cmd)
    while i < n:
        c = cmd[i]
        if q:
            if c == "\\" and q == '"' and i + 1 < n: i += 2; continue
            if c == q: q = None
        elif c in ("'", '"'): q = c
        elif c == "\\" and i + 1 < n: i += 2; continue
        elif c in (";", "|", "`", "&", "\n", "\r") or cmd[i : i + 2] == "$(": return True
        i += 1
    return False

def validate_command(cmd: str) -> list[str]:
    if not isinstance(cmd, str) or not cmd.strip() or "\x00" in cmd: raise ValueError("command must be non-empty without NUL")
    if _unquoted_meta(cmd) or _DANGER.search(cmd): raise ValueError("command rejected by safety policy")
    ssg = _sib("_secret_sandbox_guard", "hooks/_secret_sandbox_guard.py")
    if ssg and (r := ssg.indirect_secret_read_reason("Bash", {}, (cmd,))): raise ValueError(r)
    argv = shlex.split(cmd, posix=(os.name != "nt"))
    if not argv: raise ValueError("command parsed empty argv")
    return argv

def normalize_ru_maxrss_mib(raw: float, *, platform: str = sys.platform) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(f := float(raw)) or f <= 0.0: return None
    return f / (1048576.0 if platform in ("darwin", "win32") else 1024.0)

def _win_peak_rss_mib(handle: int) -> float | None:
    if os.name != "nt": return None
    import ctypes
    from ctypes import wintypes
    u64, sz, dw, i64 = ctypes.c_uint64, ctypes.c_size_t, wintypes.DWORD, ctypes.c_int64
    class _Io(ctypes.Structure): _fields_ = [(n, u64) for n in "rwobcd"]
    class _Bas(ctypes.Structure): _fields_ = [("u", i64), ("j", i64), ("l", dw), ("mn", sz), ("mx", sz), ("al", dw), ("af", sz), ("pc", dw), ("sc", dw)]
    class _Ext(ctypes.Structure): _fields_ = [("b", _Bas), ("io", _Io), ("pm", sz), ("jm", sz), ("pp", sz), ("pj", sz)]
    class _Pmc(ctypes.Structure): _fields_ = [("cb", dw), ("pf", dw), ("pws", sz), ("ws", sz), ("qpp", sz), ("qp", sz), ("qnp", sz), ("qn", sz), ("pu", sz), ("ppu", sz)]
    k32, h = ctypes.windll.kernel32, wintypes.HANDLE(handle)  # type: ignore[attr-defined]
    if job := k32.CreateJobObjectW(None, None):
        try:
            k32.AssignProcessToJobObject(job, h); info = _Ext()
            if k32.QueryInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info), None) and (p := normalize_ru_maxrss_mib(info.pj, platform="win32")): return p
        finally: k32.CloseHandle(job)
    pmc = _Pmc(); pmc.cb = ctypes.sizeof(pmc)
    if getattr(ctypes.windll, "psapi", k32).GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):  # type: ignore[attr-defined]
        return normalize_ru_maxrss_mib(pmc.pws, platform="win32")
    return None

def _run_once(argv: Sequence[str], *, cwd: Path | None = None, timeout_s: float = 120.0) -> tuple[float, float | None, int]:
    t0 = time.perf_counter()
    proc = subprocess.Popen(list(argv), cwd=str(cwd) if cwd else None, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False)
    rss: float | None = None
    if os.name == "posix":
        try:
            _, st, ru = os.wait4(proc.pid, 0)
            proc.returncode, rss = os.waitstatus_to_exitcode(st), normalize_ru_maxrss_mib(ru.ru_maxrss)
        except ChildProcessError:
            proc.wait(timeout=timeout_s)
            if _res is not None: rss = normalize_ru_maxrss_mib(_res.getrusage(_res.RUSAGE_CHILDREN).ru_maxrss)
    else:
        proc.wait(timeout=timeout_s); rss = _win_peak_rss_mib(int(getattr(proc, "_handle", 0)))
    return max(time.perf_counter() - t0, 1e-9), rss, int(proc.returncode or 0)

def measure_spawn_overhead(argv: Sequence[str], *, samples: int = 3) -> float:
    head = Path(argv[0]).name.casefold() if argv else ""
    probe = [argv[0], "-c", ""] if head.startswith("python") else (["cmd", "/c", "rem"] if os.name == "nt" else ["sh", "-c", ":"])
    return float(statistics.median(_run_once(probe)[0] for _ in range(max(1, samples))))

def _pctile(vals: Sequence[float], q: float) -> float:
    pos = q * (len(vals) - 1); lo = int(pos); hi = min(len(vals) - 1, lo + 1)
    return vals[lo] * (1.0 - (pos - lo)) + vals[hi] * (pos - lo)

def _boot(base: Sequence[float], other: Sequence[float], seed: int, n_res: int) -> tuple[float, float]:
    nb, no, st = len(base), len(other), mix_u32(seed, 0x517CC1B7)
    draws = sorted(
        float(statistics.median(base[(st := (st * 1664525 + 1013904223) & 0xFFFFFFFF) % nb] for _ in range(nb)))
        / float(statistics.median(other[(st := (st * 1664525 + 1013904223) & 0xFFFFFFFF) % no] for _ in range(no)))
        for _ in range(n_res)
    )
    return _pctile(draws, 0.025), _pctile(draws, 0.975)

def evaluate_timings(
    base_s: Sequence[float], cand_s: Sequence[float], control_s: Sequence[float], *,
    base_rss_mib: Sequence[float | None], cand_rss_mib: Sequence[float | None],
    min_gain_pct: float = DEFAULT_MIN_GAIN_PCT, max_mem_growth_pct: float = DEFAULT_MAX_MEM_GROWTH_PCT,
    seed: int = 0, resamples: int = RESAMPLES,
) -> dict[str, Any]:
    gp, mp, n_res = _pct("min_gain_pct", min_gain_pct, lt100=True), _pct("max_mem_growth_pct", max_mem_growth_pct), max(100, _nint("resamples", resamples))
    sides = (base_s, cand_s, control_s)
    if any(len(s) < MIN_RUNS or len(_pos(s)) != len(s) for s in sides):
        return {"verdict": "INCONCLUSIVE", "reason": "insufficient_or_invalid_samples", "exit_code": EXIT_INCONCLUSIVE, "min_gain_pct": gp, "max_mem_growth_pct": mp}
    b_med, c_med, ctrl_med = (float(statistics.median(s)) for s in sides)
    ab_lo, ab_hi = _boot(base_s, cand_s, seed, n_res)
    aa_lo, aa_hi = _boot(base_s, control_s, seed ^ 0x9E37, n_res)
    noise = max(abs(aa_lo - 1.0), abs(aa_hi - 1.0), NOISE_FLOOR)
    fa, sb = max(1.0 + noise, 1.0 / (1.0 - gp / 100.0)), 1.0 / (1.0 + noise)
    verdict, code, reason = ("FASTER", EXIT_FASTER, None) if ab_lo > fa else (("SLOWER", EXIT_SLOWER, None) if ab_hi < sb else ("INCONCLUSIVE", EXIT_INCONCLUSIVE, "below_threshold_ci"))
    br, cr, rss_ratio = _pos(base_rss_mib), _pos(cand_rss_mib), None
    if len(br) < len(base_s) or len(cr) < len(cand_s):
        verdict, code, reason = "INCONCLUSIVE", EXIT_INCONCLUSIVE, "missing_rss_telemetry"
    else:
        rss_ratio = float(statistics.median(cr)) / float(statistics.median(br))
        if rss_ratio > 1.0 + mp / 100.0: verdict, code, reason = "INCONCLUSIVE", EXIT_INCONCLUSIVE, "rss_limit_exceeded"
    ys = _sib("yield_stats")
    wci = [round(v, 6) for v in ys.wilson_interval(sum(1 for v in cand_s if v < b_med), len(cand_s))] if ys and hasattr(ys, "wilson_interval") else None
    ab, aa = b_med / c_med, b_med / ctrl_med
    return {
        "verdict": verdict, "reason": reason, "exit_code": code, "runs": len(base_s), "resamples": n_res,
        "min_gain_pct": gp, "max_mem_growth_pct": mp, "median_base_s": round(b_med, 6), "median_cand_s": round(c_med, 6),
        "median_control_s": round(ctrl_med, 6), "median_ratio": round(ab, 6), "aa_ratio": round(aa, 6),
        "ci_ab": [round(ab_lo, 6), round(ab, 6), round(ab_hi, 6)], "ci_aa": [round(aa_lo, 6), round(aa, 6), round(aa_hi, 6)],
        "noise": round(noise, 6), "faster_above": round(fa, 6), "slower_below": round(sb, 6),
        "rss_ratio": round(rss_ratio, 6) if rss_ratio is not None else None,
        "base_rss_mib": round(float(statistics.median(br)), 3) if br else None,
        "cand_rss_mib": round(float(statistics.median(cr)), 3) if cr else None, "win_rate_ci": wci,
    }

def probe_rog_telemetry() -> dict[str, float | None]:
    temps: list[float] = []
    for pat in ("/sys/class/thermal/thermal_zone*/temp", "/sys/class/hwmon/hwmon*/temp*_input"):
        for path in glob.glob(pat):
            try:
                v = float(Path(path).read_text(encoding="utf-8").strip())
                temps.append(v / 1000.0 if v > 200.0 else v)
            except (OSError, ValueError): pass
    vram, gpu_c = None, None
    if shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,temperature.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3.0, check=False)
            rows = [[float(x.strip()) for x in ln.split(",")[:2]] for ln in r.stdout.strip().splitlines() if r.returncode == 0 and "," in ln]
            if rows: vram, gpu_c = max(x[0] for x in rows), max(x[1] for x in rows)
        except (OSError, ValueError, subprocess.SubprocessError): pass
    return {"cpu_c": max(temps) if temps else None, "gpu_c": gpu_c, "vram_mib": vram}

def _abort_guard(project: Path | None, status: str, detail: str, snap: dict[str, float | None], waited: float) -> dict[str, Any]:
    root, tl = (project or Path.cwd()).resolve(), _sib("task_ledger")
    if tl and hasattr(tl, "record_environment_blocker"):
        tl.record_environment_blocker(root, kind="flaky_env", tool_name="bench_gate", detail=detail, recoverable=True)
    else:
        p = root / ".chaos-engine-state" / "env-blockers.jsonl"; p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": round(time.time(), 3), "kind": "flaky_env", "tool_name": "bench_gate", "detail": detail[:500], "recoverable": True}, sort_keys=True) + "\n")
    return {"ok": False, "status": status, "reason": detail, "snapshot": snap, "waited_s": round(waited, 3)}

def check_rog_guard(
    *, initial_cpu_c: float | None = None, project: Path | None = None,
    probe_fn: Callable[[], dict[str, float | None]] = probe_rog_telemetry,
    sleep_fn: Callable[[float], None] = time.sleep, monotonic_fn: Callable[[], float] = time.monotonic, wait_s: float = THERMAL_WAIT_S,
) -> dict[str, Any]:
    snap = probe_fn(); cpu, gpu, vram = snap.get("cpu_c"), snap.get("gpu_c"), snap.get("vram_mib"); waited = 0.0
    if cpu is None and gpu is None and vram is None: return {"ok": True, "status": "unavailable", "snapshot": snap, "waited_s": 0.0}
    if vram is not None and vram > MAX_VRAM_MIB: return _abort_guard(project, "vram_limit_exceeded", f"vram_limit_exceeded:{vram:.0f}MiB>{MAX_VRAM_MIB:.0f}MiB", snap, 0.0)
    if cpu is not None and cpu >= THERMAL_ABORT_C: return _abort_guard(project, "thermal_abort", f"thermal_abort:cpu={cpu:.1f}C>={THERMAL_ABORT_C:.1f}C", snap, 0.0)
    if cpu is not None and cpu >= THERMAL_PAUSE_C:
        t0 = monotonic_fn(); dl = t0 + max(0.0, wait_s)
        while cpu is not None and cpu >= THERMAL_PAUSE_C and monotonic_fn() < dl:
            sleep_fn(1.0); snap = probe_fn(); cpu, gpu, vram = snap.get("cpu_c"), snap.get("gpu_c"), snap.get("vram_mib")
            if cpu is not None and cpu >= THERMAL_ABORT_C: break
        waited = max(0.0, monotonic_fn() - t0)
        if vram is not None and vram > MAX_VRAM_MIB: return _abort_guard(project, "vram_limit_exceeded", f"vram_limit_exceeded:{vram:.0f}MiB>{MAX_VRAM_MIB:.0f}MiB", snap, waited)
        if cpu is not None and cpu >= THERMAL_COOLDOWN_CEIL_C: return _abort_guard(project, "thermal_cooldown_timeout", f"thermal_cooldown_timeout:cpu={cpu:.1f}C>={THERMAL_COOLDOWN_CEIL_C:.1f}C", snap, waited)
    if gpu is not None and gpu >= THERMAL_ABORT_C: return _abort_guard(project, "thermal_abort", f"thermal_abort:gpu={gpu:.1f}C>={THERMAL_ABORT_C:.1f}C", snap, waited)
    if initial_cpu_c is not None and cpu is not None and abs(cpu - initial_cpu_c) > MAX_THERMAL_DRIFT_C:
        return _abort_guard(project, "thermal_drift", f"thermal_drift:delta={cpu - initial_cpu_c:.1f}C>{MAX_THERMAL_DRIFT_C:.1f}C", snap, waited)
    return {"ok": True, "status": "ok", "snapshot": snap, "waited_s": round(waited, 3)}

def run_benchmark(
    base_cmd: str, cand_cmd: str, *, control_cmd: str | None = None, runs: int = DEFAULT_RUNS, max_runs: int = DEFAULT_MAX_RUNS,
    warmup: int = DEFAULT_WARMUP, min_gain_pct: float = DEFAULT_MIN_GAIN_PCT, max_mem_growth_pct: float = DEFAULT_MAX_MEM_GROWTH_PCT,
    seed: int = 0, cwd: Path | None = None, project: Path | None = None, probe_fn: Callable[[], dict[str, float | None]] = probe_rog_telemetry,
) -> dict[str, Any]:
    r0 = max(MIN_RUNS, _nint("runs", runs))
    n_runs, n_max, n_warm = r0, max(r0, _nint("max_runs", max_runs)), _nint("warmup", warmup)
    cmds = {"base": validate_command(base_cmd), "cand": validate_command(cand_cmd), "control": validate_command(control_cmd or base_cmd)}
    ov, sched = measure_spawn_overhead(cmds["base"]), build_schedule(n_max, seed)
    for _ in range(n_warm):
        for s in SIDES: _run_once(cmds[s], cwd=cwd)
    tim: dict[str, list[float]] = {s: [] for s in SIDES}; rss: dict[str, list[float | None]] = {s: [] for s in SIDES}; init_c: float | None = None

    def _batch(start: int, count: int) -> dict[str, Any] | None:
        nonlocal init_c
        for r in range(count):
            g = check_rog_guard(initial_cpu_c=init_c, project=project, probe_fn=probe_fn)
            if not g["ok"]: return g
            if init_c is None and g["snapshot"].get("cpu_c") is not None: init_c = g["snapshot"]["cpu_c"]
            for s in sched[start + r]:
                raw_s, peak, rc = _run_once(cmds[s], cwd=cwd)
                if rc != 0: return {"ok": False, "status": "command_failed", "reason": f"{s}_exit_{rc}"}
                tim[s].append(max(raw_s - ov, 1e-6)); rss[s].append(peak)
        return None

    ov_ms = round(ov * 1000.0, 3)
    if ab := _batch(0, n_runs): return {"verdict": "INCONCLUSIVE", "reason": ab["reason"], "exit_code": EXIT_INCONCLUSIVE, "guard": ab, "spawn_overhead_ms": ov_ms}
    res = evaluate_timings(tim["base"], tim["cand"], tim["control"], base_rss_mib=rss["base"], cand_rss_mib=rss["cand"], min_gain_pct=min_gain_pct, max_mem_growth_pct=max_mem_growth_pct, seed=seed)
    if res["verdict"] == "INCONCLUSIVE" and res["reason"] == "below_threshold_ci" and res["median_ratio"] > res["faster_above"] and n_runs < n_max:
        if ab := _batch(n_runs, n_max - n_runs): return {"verdict": "INCONCLUSIVE", "reason": ab["reason"], "exit_code": EXIT_INCONCLUSIVE, "guard": ab, "extended_from": n_runs, "spawn_overhead_ms": ov_ms}
        res = evaluate_timings(tim["base"], tim["cand"], tim["control"], base_rss_mib=rss["base"], cand_rss_mib=rss["cand"], min_gain_pct=min_gain_pct, max_mem_growth_pct=max_mem_growth_pct, seed=seed)
        res["extended_from"] = n_runs
    res["spawn_overhead_ms"] = ov_ms; return res

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    for f, kw in (("--base-cmd", {"required": True}), ("--cand-cmd", {"required": True}), ("--control-cmd", {"default": None}),
                  ("--runs", {"type": int, "default": DEFAULT_RUNS}), ("--max-runs", {"type": int, "default": DEFAULT_MAX_RUNS}),
                  ("--warmup", {"type": int, "default": DEFAULT_WARMUP}), ("--min-gain-pct", {"type": float, "default": DEFAULT_MIN_GAIN_PCT}),
                  ("--max-mem-growth-pct", {"type": float, "default": DEFAULT_MAX_MEM_GROWTH_PCT}), ("--seed", {"type": int, "default": 0}),
                  ("--cwd", {"type": Path, "default": None}), ("--project", {"type": Path, "default": None}), ("--json", {"action": "store_true"})):
        p.add_argument(f, **kw)  # type: ignore[arg-type]
    a = p.parse_args(argv)
    try: out = run_benchmark(a.base_cmd, a.cand_cmd, control_cmd=a.control_cmd, runs=a.runs, max_runs=a.max_runs, warmup=a.warmup, min_gain_pct=a.min_gain_pct, max_mem_growth_pct=a.max_mem_growth_pct, seed=a.seed, cwd=a.cwd, project=a.project)
    except ValueError as e: print(json.dumps({"verdict": "ERROR", "reason": str(e), "exit_code": EXIT_ERROR}, sort_keys=True)); return EXIT_ERROR
    print(json.dumps(out, sort_keys=True) if a.json else f"{out['verdict']} ratio={out.get('median_ratio')} rss_ratio={out.get('rss_ratio')} reason={out.get('reason')}")
    return int(out["exit_code"])

if __name__ == "__main__":
    raise SystemExit(main())
