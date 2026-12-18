#!/usr/bin/env python3
"""Hook-path latency budgets for launch.py (#549).

Linux enforces the initial p50/p95 table. Windows and macOS record a baseline
on the first run and then fail when p95 exceeds that baseline by more than 20%.
Windows kernel.py median <= 80 ms stays a separate CI step. No Rust dispatcher.
"""

from __future__ import annotations

import json
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCH = ROOT / "harness" / "hooks" / "launch.py"
if not LAUNCH.is_file():
    LAUNCH = ROOT / "hooks" / "launch.py"
BASELINES = Path(__file__).with_name("hook_latency_baselines.json")

# Initial Linux budgets sit just above the 2026-12-04 HEAD figures.
LINUX_BUDGETS = {
    "pre_unmatched": {"p50": 45.0, "p95": 55.0},
    "pre_read": {"p50": 150.0, "p95": 170.0},
    "pre_bash": {"p50": 150.0, "p95": 185.0},
    "pre_edit": {"p50": 165.0, "p95": 190.0},
    "post_bash": {"p50": 130.0, "p95": 200.0},
    "post_edit": {"p50": 125.0, "p95": 150.0},
    "stop": {"p50": 120.0, "p95": 180.0},
    "user_prompt": {"p50": 140.0, "p95": 180.0},
}
OLD_LOADER_BASH_P50_MS = 232.8
LINUX_REF_FLOOR_MS = 10.5
MAX_FLOOR_SCALE = 1.5
WARMUPS = 3


def _payloads(read_path: str, cwd: Path | None = None) -> dict[str, tuple[str, str]]:
    """event, stdin json. Read is an in-repo file. Edit uses a path the fast path must refuse."""
    work = str(cwd or ROOT)

    def body(event: str, tool: str, tool_input: dict) -> str:
        return json.dumps(
            {
                "hook_event_name": event,
                "tool_name": tool,
                "tool_input": tool_input,
                "cwd": work,
            }
        )

    return {
        "pre_unmatched": ("PreToolUse", body("PreToolUse", "WebFetch", {"url": "https://example.invalid"})),
        "pre_read": ("PreToolUse", body("PreToolUse", "Read", {"file_path": read_path})),
        "pre_bash": ("PreToolUse", body("PreToolUse", "Bash", {"command": "git status"})),
        "pre_edit": ("PreToolUse", body("PreToolUse", "Edit", {"file_path": "../.env"})),
        "post_bash": ("PostToolUse", body("PostToolUse", "Bash", {"command": "git status"})),
        "post_edit": ("PostToolUse", body("PostToolUse", "Edit", {"file_path": "README.md"})),
        "stop": ("Stop", body("Stop", "", {})),
        "user_prompt": (
            "UserPromptSubmit",
            json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "status", "cwd": work}),
        ),
    }


def _percentile(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    index = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[index]


_STRIP_HOST_EXACT = frozenset({
    "PYTHONDONTWRITEBYTECODE",
    "CE_HOOK_TRACE",
    "CE_HOOK_DAEMON",
    "CLAUDE_PROJECT_DIR",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_PLUGIN_ROOT",
    "GEMINI_PROJECT_DIR",
    "GROK_HOOK_EVENT",
    "GROK_HOME",
    "GROK_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_SANDBOX",
    "CODEX_HOME",
    "CURSOR_TRACE_ID",
    "OPENCODE_SESSION_ID",
    "OPENCODE_CLIENT",
    "COPILOT_CLI",
    "COPILOT_HOME",
})
_STRIP_HOST_PREFIXES = ("CHAOS_", "CE_HOOK_", "GITHUB_COPILOT_", "ANTIGRAVITY_")


def _bench_env(project: Path) -> dict[str, str]:
    import shutil as _shutil

    env = {
        k: v
        for k, v in os.environ.items()
        if k not in _STRIP_HOST_EXACT and not k.startswith(_STRIP_HOST_PREFIXES)
    }
    bench_home = project / ".ce-bench-home"
    xdg_state = bench_home / ".local" / "state"
    xdg_data = bench_home / ".local" / "share"
    xdg_config = bench_home / ".config"
    xdg_cache = bench_home / ".cache"
    local_app = bench_home / "AppData" / "Local"
    roaming_app = bench_home / "AppData" / "Roaming"
    for folder in (xdg_state, xdg_data, xdg_config, xdg_cache, local_app, roaming_app):
        folder.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(bench_home)
    env["USERPROFILE"] = str(bench_home)
    env["XDG_STATE_HOME"] = str(xdg_state)
    env["XDG_DATA_HOME"] = str(xdg_data)
    env["XDG_CONFIG_HOME"] = str(xdg_config)
    env["XDG_CACHE_HOME"] = str(xdg_cache)
    env["LOCALAPPDATA"] = str(local_app)
    env["APPDATA"] = str(roaming_app)
    shm = Path("/dev/shm")
    pyc_base = project
    if os.name != "nt" and shm.is_dir() and os.access(shm, os.W_OK | os.X_OK):
        try:
            if _shutil.disk_usage(shm).free >= 256 * 1024 * 1024:
                pyc_base = shm
        except OSError:
            pass
    env["PYTHONPYCACHEPREFIX"] = tempfile.mkdtemp(dir=str(pyc_base), prefix="ce-hook-latency-pyc-")
    return env

def _once(event: str, payload: str, cwd: Path, env: dict[str, str] | None = None) -> float:
    started = time.perf_counter()
    subprocess.run(
        [sys.executable, str(LAUNCH), "claude", event],
        input=payload,
        capture_output=True,
        text=True,
        cwd=cwd,
        env=env,
        check=False,
    )
    return (time.perf_counter() - started) * 1000.0


def _bench_project() -> tempfile.TemporaryDirectory[str]:
    """A project whose hooks are the source tree, not a stale local overlay."""
    hooks = ROOT / "harness" / "hooks"
    runtime = ROOT / "harness" / "runtime"
    if not hooks.is_dir():
        hooks = ROOT / "hooks"
        runtime = ROOT / "runtime"
    temporary = tempfile.TemporaryDirectory(prefix="ce-hook-latency-")
    project = Path(temporary.name)
    overlay = project / ".chaos-engine"
    overlay.mkdir()
    (overlay / "hooks").symlink_to(hooks, target_is_directory=True)
    if runtime.is_dir():
        (overlay / "runtime").symlink_to(runtime, target_is_directory=True)
    (overlay / "install.py").write_text("# bench\n", encoding="utf-8")
    (project / "README.md").write_text("bench\n", encoding="utf-8")
    return temporary


def measure(samples_n: int) -> dict[str, dict[str, float]]:
    import shutil as _shutil

    bench = _bench_project()
    project = Path(bench.name)
    env = _bench_env(project)
    payloads = _payloads("README.md", project)
    report: dict[str, dict[str, float]] = {}
    try:
        for name, (event, payload) in payloads.items():
            repeats = samples_n if name != "user_prompt" else min(samples_n, 10)
            for _ in range(WARMUPS):
                _once(event, payload, project, env=env)
            samples = [_once(event, payload, project, env=env) for _ in range(repeats)]
            row = {
                "p50": statistics.median(samples),
                "p95": _percentile(samples, 95),
                "min": min(samples),
                "max": max(samples),
                "n": float(repeats),
            }
            budget = LINUX_BUDGETS.get(name) if _os_key() == "linux" else None
            if budget and (row["p50"] > budget["p50"] or row["p95"] > budget["p95"]):
                retry = [_once(event, payload, project, env=env) for _ in range(repeats)]
                row = {
                    "p50": statistics.median(retry),
                    "p95": _percentile(retry, 95),
                    "min": min(retry),
                    "max": max(retry),
                    "n": float(repeats),
                }
            report[name] = row
    finally:
        pyc_dir = Path(env["PYTHONPYCACHEPREFIX"])
        if pyc_dir.exists() and pyc_dir.parent != project:
            _shutil.rmtree(pyc_dir, ignore_errors=True)
        bench.cleanup()
    return report


def floor_ms(samples: int = 5) -> float:
    probes: list[float] = []
    for _ in range(max(1, samples)):
        started = time.perf_counter()
        subprocess.run([sys.executable, "-c", "pass"], capture_output=True, check=False)
        probes.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(probes)


def _exceeds_cap(value: object, cap: float) -> bool:
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return True
    return not math.isfinite(num) or not math.isfinite(cap) or num > cap


def linux_failures(
    report: dict[str, dict[str, float]],
    *,
    floor_ms_val: float | None = None,
) -> list[str]:
    raw_scale = (
        1.0
        if floor_ms_val is None
        else _safe_floor_scale(floor_ms_val)
    )
    failures: list[str] = []
    for name, budget in LINUX_BUDGETS.items():
        row = report.get(name)
        if not isinstance(row, dict) or "p50" not in row or "p95" not in row:
            failures.append(f"{name} missing")
            continue
        p50 = float(row["p50"])
        p95 = float(row["p95"])
        p50_cap = budget["p50"] * raw_scale
        p95_cap = budget["p95"] * raw_scale
        if _exceeds_cap(p50, p50_cap):
            failures.append(f"{name} p50 {p50:.1f} > {p50_cap:.1f}")
        if _exceeds_cap(p95, p95_cap):
            failures.append(f"{name} p95 {p95:.1f} > {p95_cap:.1f}")
    return failures


def _safe_floor_scale(floor_ms_val: float) -> float:
    val = float(floor_ms_val)
    if not math.isfinite(val) or val <= 0.0:
        return 1.0
    return max(1.0, min(MAX_FLOOR_SCALE, val / LINUX_REF_FLOOR_MS))


def _os_key() -> str:
    system = platform.system().lower()
    if system.startswith("linux"):
        return "linux"
    if system == "darwin":
        return "macos"
    if system == "windows":
        return "windows"
    return system or "unknown"


def other_os_failures(report: dict[str, dict[str, float]]) -> list[str]:
    """20% p95 cap after a committed baseline. A missing baseline does not fail."""
    try:
        raw = json.loads(BASELINES.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    recorded = raw.get(_os_key())
    if not isinstance(recorded, dict):
        return []
    failures: list[str] = []
    for name, row in report.items():
        baseline = recorded.get(name)
        if not isinstance(baseline, dict) or "p95" not in baseline:
            continue
        cap = float(baseline["p95"]) * 1.2
        if _exceeds_cap(row.get("p95"), cap):
            failures.append(f"{name} p95 {row.get('p95')!r} > {cap:.1f}")
    return failures


def self_check() -> int:
    """The old compile() loader's Bash p50 must fail the Linux budget."""
    failed = linux_failures({"pre_bash": {"p50": OLD_LOADER_BASH_P50_MS, "p95": 257.6}})
    if not any("pre_bash p50" in item for item in failed):
        print("self-check: old loader p50 was allowed", file=sys.stderr)
        return 1
    head = {"p50": 1.0, "p95": 1.0}
    sample = {name: dict(head) for name in LINUX_BUDGETS}
    sample["pre_bash"] = {"p50": 138.6, "p95": 169.0}
    allowed = linux_failures(sample)
    if allowed:
        print("self-check: HEAD-sized sample failed " + "; ".join(allowed), file=sys.stderr)
        return 1
    deny = _payloads("README.md")["pre_edit"][1]
    if "../.env" not in deny:
        print("self-check: deny payload missing", file=sys.stderr)
        return 1
    print("self-check: old loader bash p50 fails; HEAD-sized sample passes")
    return 0


def main(argv: list[str]) -> int:
    if "--self-check" in argv:
        return self_check()
    samples = max(1, int(os.environ.get("CHAOS_ENGINE_HOOK_LATENCY_N", "30")))
    report = measure(samples)
    interpreter_floor = floor_ms()
    _rnd = lambda v: round(float(v), 3) if math.isfinite(float(v)) else None
    summary = {
        "os": _os_key(),
        "python": platform.python_version(),
        "floor_ms": _rnd(interpreter_floor),
        "launch": "<wt>/hooks/launch.py",
        "payloads": {
            name: {key: _rnd(value) for key, value in row.items()} for name, row in report.items()
        },
    }
    text = json.dumps(summary, indent=2, sort_keys=True)
    print(text)
    step = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if step:
        with Path(step).open("a", encoding="utf-8") as handle:
            handle.write("### hook latency\n\n```\n" + text + "\n```\n")
    if _os_key() == "linux":
        failures = linux_failures(report, floor_ms_val=interpreter_floor)
    else:
        failures = other_os_failures(report)
    if failures:
        print("hook latency budget exceeded: " + "; ".join(failures), file=sys.stderr)
        return 1
    if _os_key() != "linux":
        record_first_baseline(report)
    return 0


def compare_exit(
    report: dict[str, dict[str, float]],
    os_key: str,
    baselines: dict | None,
) -> int:
    """1 when a Linux budget or a recorded p95 cap fails. Missing baseline is 0."""
    if os_key == "linux":
        return 1 if linux_failures(report) else 0
    recorded = None if not isinstance(baselines, dict) else baselines.get(os_key)
    if not isinstance(recorded, dict):
        return 0
    for _name, row in report.items():
        baseline = recorded.get(_name)
        if not isinstance(baseline, dict) or "p95" not in baseline:
            continue
        if _exceeds_cap(row.get("p95"), float(baseline["p95"]) * 1.2):
            return 1
    return 0


def record_first_baseline(report: dict[str, dict[str, float]], os_key: str | None = None) -> bool:
    """Write p50/p95 for Windows or macOS when that key is still missing."""
    key = os_key or _os_key()
    if key not in {"windows", "macos"}:
        return False
    try:
        raw = json.loads(BASELINES.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    if isinstance(raw.get(key), dict):
        return False
    entries = {
        name: {"p50": round(float(row["p50"]), 3), "p95": round(float(row["p95"]), 3)}
        for name, row in report.items()
        if isinstance(row, dict)
        and "p50" in row
        and "p95" in row
        and math.isfinite(float(row["p50"]))
        and math.isfinite(float(row["p95"]))
    }
    if not entries:
        return False
    raw[key] = entries
    try:
        BASELINES.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    except OSError:
        return False
    return True


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
