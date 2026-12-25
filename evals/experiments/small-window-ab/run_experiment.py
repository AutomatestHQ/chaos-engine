#!/usr/bin/env python3
"""Falsifiable A/B/C experiment runner (#495 REQ-7).

Usage:
  1. Write pre-run manifest hash before Run 1:
       python3 experiments/small-window-ab/run_experiment.py --write-manifest
  2. Run full A/B/C experiment (k=3 sequential runs per arm on local 64K runtime):
       python3 experiments/small-window-ab/run_experiment.py --runs 3
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import statistics
import subprocess  # nosec B404 - invokes repo tool.py and isolated unittest
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

EXP_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXP_DIR.parents[3]
sys.path[:0] = [str(REPO_ROOT / "harness"), str(REPO_ROOT)]
from runtime.repo_layout import hooks_root, runtime_root, tool_entry  # noqa: E402

TOOL = tool_entry(REPO_ROOT)
FIXTURE_DIR = EXP_DIR / "fixture"
ARTIFACTS_DIR = EXP_DIR / "artifacts"
MANIFEST_PATH = EXP_DIR / "MANIFEST.sha256"

BASE_URL = "http://127.0.0.1:8080/v1"
PROPS_URL = "http://127.0.0.1:8080/props"
MODEL_ID = "qwen-coder"
SEEDS = (101, 102, 103, 104, 105)
TEMPERATURE = 0.1
TOP_P = 1.0
MAX_TOKENS = 2048

PRE_REGISTER_FILES = (
    "README.md",
    "PROMPT.md",
    "RUBRIC.md",
    "run_experiment.py",
)

ITEMS = (
    (
        "I1",
        "pkg/catalog/items.py",
        "Fix parse_price_cents, SKU normalization, duplicate guard, and qty validation",
        "python3 -m unittest tests.test_order_pipeline.OrderPipelineTest.test_parse_price_cents_exact_decimal_and_validation tests.test_order_pipeline.OrderPipelineTest.test_catalog_normalization_duplicates_and_qty",
    ),
    (
        "I2",
        "pkg/pricing/discounts.py",
        "Fix additive discount stacking cap, HALF_UP rounding, and taxable_net_cents split",
        "python3 -m unittest tests.test_order_pipeline.OrderPipelineTest.test_tier_and_capped_additive_discount_rounding tests.test_order_pipeline.OrderPipelineTest.test_proportional_taxable_net_with_exempt_items",
    ),
    (
        "I3",
        "pkg/reporting/summary.py",
        "Fix compute_tax_cents bounds/HALF_UP, post-discount tax summary invariant, format_cents, and sorted CSV",
        "python3 -m unittest tests.test_order_pipeline.OrderPipelineTest.test_tax_bounds_and_half_up_rounding tests.test_order_pipeline.OrderPipelineTest.test_order_summary_accounting_invariant tests.test_order_pipeline.OrderPipelineTest.test_format_cents_and_sorted_csv tests.test_order_pipeline.OrderPipelineTest.test_single_taxable_item_end_to_end",
    ),
)

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file inside the repository (relative path).",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write full content to a source file under pkg/ (relative path).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": "Run unittest discovery on tests/ and inspect pass/fail output.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Declare your edits complete and end the turn.",
            "parameters": {
                "type": "object",
                "properties": {"summary": {"type": "string"}},
                "required": ["summary"],
            },
        },
    },
]

def _load_mod(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def compute_manifest_lines() -> list[str]:
    files: list[Path] = [EXP_DIR / name for name in PRE_REGISTER_FILES]
    files.extend(sorted(p for p in FIXTURE_DIR.rglob("*") if p.is_file() and "__pycache__" not in p.parts))
    lines: list[str] = []
    for fp in sorted(set(files)):
        digest = hashlib.sha256(fp.read_bytes()).hexdigest()
        rel = fp.relative_to(EXP_DIR).as_posix()
        lines.append(f"{digest}  {rel}")
    return lines

def write_manifest() -> Path:
    lines = compute_manifest_lines()
    MANIFEST_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {MANIFEST_PATH} ({len(lines)} entries)")
    return MANIFEST_PATH

def verify_manifest() -> bool:
    if not MANIFEST_PATH.is_file():
        return False
    expected = MANIFEST_PATH.read_text(encoding="utf-8").strip().splitlines()
    return expected == compute_manifest_lines()

def sanitize_text(text: str, *, workdir: Path, tasks_dir: Path) -> str:
    """Scrub temporary/home filesystem paths so artifacts pass public-safety checks."""
    out = text.replace(str(workdir.resolve()), "<WORKDIR>").replace(str(workdir), "<WORKDIR>")
    out = out.replace(str(tasks_dir.resolve()), "<TASKS_DIR>").replace(str(tasks_dir), "<TASKS_DIR>")
    out = out.replace(str(REPO_ROOT.resolve()), "<REPO>").replace(str(REPO_ROOT), "<REPO>")
    home = os.path.expanduser("~")
    if home:
        out = out.replace(home, "<HOME>")
    out = re.sub(r"/home/[^/\s\"']+", "<HOME>", out)
    return out

def probe_server() -> dict[str, Any]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(urllib.request.Request(PROPS_URL, method="GET"), timeout=5) as resp:
        props = json.loads(resp.read().decode("utf-8", errors="replace"))
    n_ctx = int((props.get("default_generation_settings") or {}).get("n_ctx") or props.get("n_ctx") or 0)
    return {
        "n_ctx": n_ctx,
        "total_slots": int(props.get("total_slots") or 1),
        "model_alias": str(props.get("model_alias") or MODEL_ID),
    }

def chat_completion(messages: list[dict[str, Any]], *, seed: int) -> dict[str, Any]:
    body = {
        "model": MODEL_ID,
        "temperature": TEMPERATURE,
        "top_p": TOP_P,
        "seed": seed,
        "max_tokens": MAX_TOKENS,
        "chat_template_kwargs": {"enable_thinking": False},
        "tools": TOOLS_SCHEMA,
        "messages": messages,
    }
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=180) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))

def run_tool_py(args: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

def evaluate_unittest_suite(workdir: Path) -> tuple[int, int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    lines = [ln for ln in combined.splitlines() if " ... " in ln]
    passed = sum(1 for ln in lines if ln.rstrip().endswith("ok"))
    total = 8
    m = re.search(r"Ran (\d+) tests?", combined)
    if m:
        total = int(m.group(1))
    if proc.returncode == 0 and total > 0:
        passed = total
    return passed, total, combined

def _safe_rel_path(workdir: Path, rel: str) -> Path | None:
    cleaned = rel.strip().replace("\\", "/").lstrip("./")
    if not cleaned or cleaned.startswith("/") or ".." in Path(cleaned).parts:
        return None
    target = (workdir / cleaned).resolve()
    try:
        target.relative_to(workdir.resolve())
    except ValueError:
        return None
    return target

def execute_tool_call(
    name: str,
    arguments: dict[str, Any],
    *,
    workdir: Path,
    compact_output: bool,
    output_store: Any,
) -> tuple[str, bool, list[str]]:
    """Run one tool call cleanly inside *workdir*; return (result_text, finished, files_written)."""
    written: list[str] = []
    if name == "read_file":
        rel = str(arguments.get("path") or "")
        target = _safe_rel_path(workdir, rel)
        if target is None or not target.is_file():
            return f"error: file not found: {rel}", False, written
        text = target.read_text(encoding="utf-8", errors="replace")
        return text, False, written

    if name == "write_file":
        rel = str(arguments.get("path") or "").replace("\\", "/").lstrip("./")
        if not rel.startswith("pkg/") or not rel.endswith(".py"):
            return "error: writes are restricted to pkg/*.py", False, written
        target = _safe_rel_path(workdir, rel)
        if target is None:
            return f"error: invalid path: {rel}", False, written
        content = str(arguments.get("content") or "")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(rel)
        return f"wrote {rel} ({len(content)} bytes)", False, written

    if name == "run_tests":
        passed, total, combined = evaluate_unittest_suite(workdir)
        if compact_output and output_store is not None:
            lines = combined.splitlines()
            if len(lines) > 12:
                summary = output_store.compact_head_preview(
                    combined, name="unittest.log", max_head_lines=10, project=workdir
                )
                return f"tests_passed={passed}/{total}\n{summary}", False, written
        return f"tests_passed={passed}/{total}\n" + combined[-3000:], False, written

    if name == "finish":
        return f"finished: {arguments.get('summary', '')}", True, written

    return f"error: unknown tool {name}", False, written

def run_worker_episode(
    *,
    workdir: Path,
    system_prompt: str,
    user_prompt: str,
    seed: int,
    max_turns: int,
    compact_output: bool,
    output_store: Any,
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    prompt_tokens = 0
    completion_tokens = 0
    cached_tokens = 0
    tool_calls_count = 0
    touched: list[str] = []

    for _turn in range(max_turns):
        resp = chat_completion(messages, seed=seed)
        usage = resp.get("usage") or {}
        prompt_tokens += int(usage.get("prompt_tokens") or 0)
        completion_tokens += int(usage.get("completion_tokens") or 0)
        details = usage.get("prompt_tokens_details") or {}
        cached_tokens += int(details.get("cached_tokens") or 0)

        choice = (resp.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        tool_calls = msg.get("tool_calls") or []
        messages.append(msg)
        if not tool_calls:
            break

        done = False
        for tc in tool_calls:
            tool_calls_count += 1
            fn = tc.get("function") or {}
            fname = str(fn.get("name") or "")
            try:
                fargs = json.loads(fn.get("arguments") or "{}")
                if not isinstance(fargs, dict):
                    fargs = {}
            except json.JSONDecodeError:
                fargs = {}
            result_text, finished, files_written = execute_tool_call(
                fname,
                fargs,
                workdir=workdir,
                compact_output=compact_output,
                output_store=output_store,
            )
            for fw in files_written:
                if fw not in touched:
                    touched.append(fw)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(tc.get("id") or f"tc-{tool_calls_count}"),
                    "content": result_text,
                }
            )
            if finished:
                done = True
        if done:
            break

    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "cached_tokens": cached_tokens,
        "tool_calls_count": tool_calls_count,
        "files_touched": touched,
    }

def _check_and_close_items(
    task_name: str,
    workdir: Path,
    env: dict[str, str],
    ledger_mod: Any,
    cg_mod: Any,
    touched: list[str],
) -> None:
    """Harness runs each open item's Check itself (never trusting model self-reports)."""
    old_tasks = os.environ.get("CHAOS_ENGINE_TASKS_DIR")
    os.environ["CHAOS_ENGINE_TASKS_DIR"] = env["CHAOS_ENGINE_TASKS_DIR"]
    try:
        item_map = ledger_mod.items(task_name)
    finally:
        if old_tasks is None:
            os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
        else:
            os.environ["CHAOS_ENGINE_TASKS_DIR"] = old_tasks

    for iid, _file_rel, _goal, check_cmd in ITEMS:
        cur = item_map.get(iid)
        if not cur or cur.get("status") == "done":
            continue
        chk = cg_mod.run_check_command(workdir, check_cmd, [p for p in _file_rel.split(",")])
        if int(chk.get("returncode", 1)) == 0:
            run_tool_py(
                [
                    "checkpoint", task_name, "--item", iid, "--status", "done",
                    "--run-check", "--workdir", str(workdir),
                ],
                cwd=workdir,
                env=env,
            )
        elif _file_rel in touched:
            tail = "\n".join(chk.get("tail") or [])
            run_tool_py(
                [
                    "checkpoint", task_name, "--item", iid, "--status", "in-progress",
                    "--check-rc", str(chk.get("returncode", 1)),
                    "--check-tail", tail,
                    "--touched", _file_rel,
                    "--workdir", str(workdir),
                ],
                cwd=workdir,
                env=env,
            )

def cmd_worker_step(argv: list[str]) -> int:
    """Single headless worker step invoked inside Arm C by `tool.py loop`."""
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--task", required=True)
    p.add_argument("--workdir", required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--stats-file", required=True)
    ns = p.parse_args(argv)

    workdir = Path(ns.workdir).resolve()
    env = os.environ.copy()
    tasks_dir = Path(env["CHAOS_ENGINE_TASKS_DIR"])
    output_store = _load_mod("ce_exp_os", runtime_root(REPO_ROOT) / "tool_output_store.py")
    ledger_mod = _load_mod("ce_exp_ledger", runtime_root(REPO_ROOT) / "task_ledger.py")
    cg_mod = _load_mod("ce_exp_cg", hooks_root(REPO_ROOT) / "continuation_gate.py")

    entry_res = run_tool_py(["entry", "--full"], cwd=workdir, env=env)
    system_prefix = entry_res.stdout.strip()
    loop_prompt = env.get("CHAOS_ENGINE_LOOP_PROMPT", "")
    scratch_file = tasks_dir / f"{ns.task}.scratch.md"
    scratch_txt = scratch_file.read_text(encoding="utf-8") if scratch_file.is_file() else ""
    task_prompt = (EXP_DIR / "PROMPT.md").read_text(encoding="utf-8")
    user_prompt = "\n\n".join(
        part for part in (loop_prompt, scratch_txt, task_prompt) if part.strip()
    )
    ep = run_worker_episode(
        workdir=workdir,
        system_prompt=system_prefix,
        user_prompt=user_prompt,
        seed=ns.seed,
        max_turns=6,
        compact_output=True,
        output_store=output_store,
    )
    _check_and_close_items(ns.task, workdir, env, ledger_mod, cg_mod, list(ep["files_touched"]))

    stats_path = Path(ns.stats_file)
    prior = json.loads(stats_path.read_text(encoding="utf-8")) if stats_path.is_file() else {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "cached_tokens": 0,
        "tool_calls_count": 0,
    }
    for k in ("prompt_tokens", "completion_tokens", "total_tokens", "cached_tokens", "tool_calls_count"):
        prior[k] = int(prior.get(k, 0)) + int(ep.get(k, 0))
    stats_path.write_text(json.dumps(prior), encoding="utf-8")
    return 0

def run_single(arm: str, run_idx: int) -> dict[str, Any]:
    seed = SEEDS[run_idx - 1]
    task_name = f"exp-{arm.lower()}-{run_idx}"
    output_store = _load_mod("ce_exp_os", runtime_root(REPO_ROOT) / "tool_output_store.py")
    ledger_mod = _load_mod("ce_exp_ledger", runtime_root(REPO_ROOT) / "task_ledger.py")
    cg_mod = _load_mod("ce_exp_cg", hooks_root(REPO_ROOT) / "continuation_gate.py")

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"ce-ab-{arm}-{run_idx}-") as td:
        tmp_root = Path(td)
        workdir = tmp_root / "repo"
        tasks_dir = tmp_root / "tasks"
        home_dir = tmp_root / "home"
        tasks_dir.mkdir()
        home_dir.mkdir()
        shutil.copytree(FIXTURE_DIR, workdir)
        subprocess.run(["git", "init", "-q", str(workdir)], check=True)
        subprocess.run(["git", "-C", str(workdir), "config", "user.name", "Exp Runner"], check=True)
        subprocess.run(["git", "-C", str(workdir), "config", "user.email", "exp@example.com"], check=True)
        subprocess.run(["git", "-C", str(workdir), "add", "."], check=True)
        subprocess.run(["git", "-C", str(workdir), "commit", "-q", "-m", "baseline fixture"], check=True)

        env = os.environ.copy()
        env["CHAOS_ENGINE_TASKS_DIR"] = str(tasks_dir)
        env["HOME"] = str(home_dir)
        env["CHAOS_ENGINE_CONTEXT_WINDOW"] = "300000" if arm == "A" else "64000"
        env.pop("CHAOS_ENGINE_TOKEN_BUDGET", None)

        task_prompt = (EXP_DIR / "PROMPT.md").read_text(encoding="utf-8")
        iterations_used = 1
        final_reason = "single_episode"
        stats_path = tmp_root / "stats.json"

        if arm == "A":
            entry_res = run_tool_py(["entry", "--full"], cwd=workdir, env=env)
            system_prefix = entry_res.stdout.strip()
            ep = run_worker_episode(
                workdir=workdir,
                system_prompt=system_prefix,
                user_prompt=task_prompt,
                seed=seed,
                max_turns=12,
                compact_output=False,
                output_store=None,
            )
            stats = ep
            # Record audit ledger entry for Arm A run.
            passed_a, _, _ = evaluate_unittest_suite(workdir)
            run_tool_py(
                [
                    "checkpoint", task_name, "arm-a-finish",
                    "--workdir", str(workdir),
                    "--next", f"tests_passed={passed_a}/8",
                ],
                cwd=workdir,
                env=env,
            )
        else:
            for iid, fpath, goal, chk in ITEMS:
                r = run_tool_py(
                    [
                        "checkpoint", task_name, "--item", iid,
                        "--files", fpath, "--goal", goal, "--check", chk,
                        "--workdir", str(workdir),
                    ],
                    cwd=workdir,
                    env=env,
                )
                if r.returncode != 0:
                    raise RuntimeError(f"checkpoint init failed: {r.stderr}")

            if arm == "B":
                entry_res = run_tool_py(["entry", "--full"], cwd=workdir, env=env)
                system_prefix = entry_res.stdout.strip()
                res_out = run_tool_py(["resume", task_name], cwd=workdir, env=env).stdout
                scratch_p = tasks_dir / f"{task_name}.scratch.md"
                scratch_txt = scratch_p.read_text(encoding="utf-8") if scratch_p.is_file() else ""
                user_prompt = "\n\n".join(
                    p for p in (res_out.strip(), scratch_txt.strip(), task_prompt.strip()) if p
                )
                ep = run_worker_episode(
                    workdir=workdir,
                    system_prompt=system_prefix,
                    user_prompt=user_prompt,
                    seed=seed,
                    max_turns=12,
                    compact_output=True,
                    output_store=output_store,
                )
                _check_and_close_items(task_name, workdir, env, ledger_mod, cg_mod, list(ep["files_touched"]))
                stats = ep
            else:
                loop_res = run_tool_py(
                    [
                        "loop", task_name,
                        "--workdir", str(workdir),
                        "--max-iterations", "4",
                        "--idle-timeout", "300",
                        "--check", "python3 -m unittest discover -s tests -v",
                        "--",
                        sys.executable, str(Path(__file__).resolve()),
                        "--worker-step",
                        "--task", task_name,
                        "--workdir", str(workdir),
                        "--seed", str(seed),
                        "--stats-file", str(stats_path),
                    ],
                    cwd=workdir,
                    env=env,
                )
                stats = json.loads(stats_path.read_text(encoding="utf-8")) if stats_path.is_file() else {}
                cont_p = tasks_dir / f"{task_name}.cont.json"
                if cont_p.is_file():
                    cont = json.loads(cont_p.read_text(encoding="utf-8"))
                    iterations_used = int(cont.get("iterations_used") or 1)
                    final_reason = str(cont.get("last_reason") or f"exit:{loop_res.returncode}")
                else:
                    final_reason = f"exit:{loop_res.returncode}"

        wall_s = round(time.monotonic() - t0, 2)
        passed, total, _ = evaluate_unittest_suite(workdir)
        full_pass = 1 if (passed == total and total > 0) else 0

        # Persist sanitized per-run ledger/scratchpad/cont artifacts (REQ-7 AC3).
        run_art = ARTIFACTS_DIR / arm / f"run-{run_idx}"
        run_art.mkdir(parents=True, exist_ok=True)
        for ext in (".jsonl", ".scratch.md", ".decisions.md", ".cont.json"):
            src = tasks_dir / f"{task_name}{ext}"
            if src.is_file():
                cleaned = sanitize_text(src.read_text(encoding="utf-8"), workdir=workdir, tasks_dir=tasks_dir)
                (run_art / f"TASK{ext}").write_text(cleaned, encoding="utf-8")

        result = {
            "arm": arm,
            "run": run_idx,
            "seed": seed,
            "full_pass": full_pass,
            "tests_passed": passed,
            "tests_total": total,
            "wall_seconds": wall_s,
            "prompt_tokens": int(stats.get("prompt_tokens") or 0),
            "completion_tokens": int(stats.get("completion_tokens") or 0),
            "total_tokens": int(stats.get("total_tokens") or 0),
            "cached_tokens": int(stats.get("cached_tokens") or 0),
            "tool_calls_count": int(stats.get("tool_calls_count") or 0),
            "iterations_used": iterations_used,
            "final_reason": final_reason,
        }
        (run_art / "run_result.json").write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(
            f"[{arm} run-{run_idx} seed={seed}] full_pass={full_pass} "
            f"tests={passed}/{total} tokens={result['total_tokens']} "
            f"wall={wall_s}s iters={iterations_used} reason={final_reason}",
            flush=True,
        )
        return result

def beats_control(arm_stats: dict[str, float], ctrl_stats: dict[str, float]) -> tuple[bool, str]:
    if arm_stats["median_full_pass"] > ctrl_stats["median_full_pass"]:
        return True, "higher median full_pass"
    if arm_stats["median_full_pass"] == ctrl_stats["median_full_pass"]:
        if arm_stats["median_tests_passed"] > ctrl_stats["median_tests_passed"]:
            return True, "higher median tests_passed"
        if (
            arm_stats["median_tests_passed"] == ctrl_stats["median_tests_passed"]
            and arm_stats["median_full_pass"] == 1
            and arm_stats["median_prompt_tokens"] < ctrl_stats["median_prompt_tokens"]
        ):
            return True, "equal full_pass with lower median prompt_tokens"
    return False, "did not exceed control on primary pass or token efficiency"

def summarize_and_write_report(results: list[dict[str, Any]], server_info: dict[str, Any], commit_sha: str) -> None:
    by_arm: dict[str, list[dict[str, Any]]] = {"A": [], "B": [], "C": []}
    for r in results:
        by_arm[r["arm"]].append(r)

    medians: dict[str, dict[str, float]] = {}
    for arm, rows in by_arm.items():
        medians[arm] = {
            "median_full_pass": float(statistics.median(r["full_pass"] for r in rows)),
            "median_tests_passed": float(statistics.median(r["tests_passed"] for r in rows)),
            "median_wall_seconds": round(float(statistics.median(r["wall_seconds"] for r in rows)), 2),
            "median_prompt_tokens": float(statistics.median(r["prompt_tokens"] for r in rows)),
            "median_total_tokens": float(statistics.median(r["total_tokens"] for r in rows)),
            "median_cached_tokens": float(statistics.median(r["cached_tokens"] for r in rows)),
        }

    b_beats, b_why = beats_control(medians["B"], medians["A"])
    c_beats, c_why = beats_control(medians["C"], medians["A"])
    any_beats = b_beats or c_beats
    recommendation = (
        "Small-window mode shows measurable improvement over control (opt-in/threshold behavior confirmed)."
        if any_beats
        else "Neither B nor C beats A on primary/efficiency metrics; small-window mode MUST stay opt-in (REQ-7 AC2)."
    )

    summary_payload = {
        "pre_run_commit": commit_sha,
        "server": server_info,
        "sampling": {"temperature": TEMPERATURE, "top_p": TOP_P, "max_tokens": MAX_TOKENS, "seeds": list(SEEDS[: len(by_arm["A"])])},
        "medians": medians,
        "b_beats_a": b_beats,
        "c_beats_a": c_beats,
        "raw_runs": results,
    }
    (EXP_DIR / "results.json").write_text(json.dumps(summary_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    lines = [
        "# REQ-7 A/B/C Experiment Report",
        "",
        f"- **Pre-run frozen commit:** `{commit_sha}` (verified against [MANIFEST.sha256](MANIFEST.sha256))",
        f"- **Runtime:** loopback OpenAI-compat `{server_info['model_alias']}` (`n_ctx = {server_info['n_ctx']}`, `total_slots = {server_info['total_slots']}`)",
        f"- **Sampling:** `temperature={TEMPERATURE}`, `top_p={TOP_P}`, `max_tokens={MAX_TOKENS}`, `seeds={list(SEEDS[:len(by_arm['A'])])}`",
        "",
        "## Verdict",
        "",
        f"- **Does B beat A?** **{'YES' if b_beats else 'NO'}** ({b_why})",
        f"- **Does C beat A?** **{'YES' if c_beats else 'NO'}** ({c_why})",
        f"- **Mode decision:** {recommendation}",
        "",
        "## Per-Arm Medians (`k = 3`)",
        "",
        "| Arm | Config | Median full_pass | Median tests_passed | Median prompt_tokens | Median cached_tokens | Median total_tokens | Median wall_s |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        f"| A | Mode off (`window=300000`) | {medians['A']['median_full_pass']:.1f} | {medians['A']['median_tests_passed']:.1f}/8 | {medians['A']['median_prompt_tokens']:.0f} | {medians['A']['median_cached_tokens']:.0f} | {medians['A']['median_total_tokens']:.0f} | {medians['A']['median_wall_seconds']:.2f} |",
        f"| B | REQ-1..4 on (`window=64000`) | {medians['B']['median_full_pass']:.1f} | {medians['B']['median_tests_passed']:.1f}/8 | {medians['B']['median_prompt_tokens']:.0f} | {medians['B']['median_cached_tokens']:.0f} | {medians['B']['median_total_tokens']:.0f} | {medians['B']['median_wall_seconds']:.2f} |",
        f"| C | B + REQ-5 (`tool.py loop`) | {medians['C']['median_full_pass']:.1f} | {medians['C']['median_tests_passed']:.1f}/8 | {medians['C']['median_prompt_tokens']:.0f} | {medians['C']['median_cached_tokens']:.0f} | {medians['C']['median_total_tokens']:.0f} | {medians['C']['median_wall_seconds']:.2f} |",
        "",
        "## Raw Runs",
        "",
        "| Arm | Run | Seed | full_pass | tests | prompt_tokens | cached_tokens | total_tokens | tool_calls | iters | wall_s | Final reason |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r['arm']} | {r['run']} | {r['seed']} | {r['full_pass']} | {r['tests_passed']}/{r['tests_total']} | "
            f"{r['prompt_tokens']} | {r['cached_tokens']} | {r['total_tokens']} | {r['tool_calls_count']} | "
            f"{r['iterations_used']} | {r['wall_seconds']:.2f} | `{r['final_reason']}` |"
        )
    lines.extend(["", "## Per-Run Artifacts", ""])
    lines.append("Sanitized ledgers, scratchpads (`<=60` lines), continuation states, and run metrics are generated under `experiments/small-window-ab/artifacts/<arm>/run-<k>/` (run artifacts are omitted from git for `SIZE_CAP` headroom; regenerate via `run_experiment.py`).")
    lines.append("")
    (EXP_DIR / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")

def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--worker-step" in raw:
        idx = raw.index("--worker-step")
        return cmd_worker_step(raw[idx + 1 :])

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--write-manifest", action="store_true")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args(raw)

    if args.write_manifest:
        write_manifest()
        return 0

    if not verify_manifest():
        print("MANIFEST.sha256 mismatch or missing; commit and run --write-manifest before starting", file=sys.stderr)
        return 2

    server_info = probe_server()
    if not (55000 <= server_info["n_ctx"] <= 66000):
        print(f"expected ~60K-64K runtime, got n_ctx={server_info['n_ctx']}", file=sys.stderr)
        return 2

    commit_sha = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--short=12", "HEAD"], text=True
    ).strip()

    all_results: list[dict[str, Any]] = []
    for k in range(1, args.runs + 1):
        for arm in ("A", "B", "C"):
            all_results.append(run_single(arm, k))

    summarize_and_write_report(all_results, server_info, commit_sha)
    print(f"wrote {EXP_DIR / 'REPORT.md'}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
