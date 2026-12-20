#!/usr/bin/env python3
"""Weighted LPT test sharding: ``--shard I --total N`` runs pytest on shard I.

Stdlib only. Weight is file size plus a subprocess-call surcharge, so
monolithic files land on different shards. ``--verify-partition`` checks
the partition is exact (complete, disjoint) and exits 0.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed pytest argv, no shell.
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXTRA_TESTS = Path("harness/skills/local-agency/scripts/tests")
QUARANTINE = Path("tests/scripts/quarantine.txt")
SHARD_TIMINGS_PATH = Path("scripts/ci/shard_timings.json")
_TIMINGS_CACHE: dict[Path, dict[str, float]] = {}

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
try:
    from tests.support.fast_harness import (
        parse_junit_durations,
        select_fast_temp_and_pycache,
        strip_ambient_harness_env,
    )
except ImportError:
    parse_junit_durations = None  # type: ignore[assignment]
    strip_ambient_harness_env = None  # type: ignore[assignment]

    def select_fast_temp_and_pycache(min_free_bytes: int = 2 * 1024 * 1024 * 1024) -> dict[str, str]:
        base = Path(tempfile.gettempdir())
        shm = Path("/dev/shm")
        noexec = getattr(os, "ST_NOEXEC", 0)
        shm_ok = os.name != "nt" and shm.is_dir() and os.access(shm, os.W_OK | os.X_OK)
        if shm_ok and noexec and hasattr(os, "statvfs"):
            try:
                if os.statvfs(shm).f_flag & noexec:
                    shm_ok = False
            except OSError:
                shm_ok = False
        if shm_ok:
            try:
                if shutil.disk_usage(shm).free >= min_free_bytes:
                    base = shm
            except OSError:
                pass
        elif os.name != "nt" and (base == shm or str(base).startswith("/dev/shm/")) and Path("/tmp").is_dir():
            base = Path("/tmp")
        uid_tag = str(os.getuid()) if hasattr(os, "getuid") else os.environ.get("USERNAME", "user")
        tmp_root = base / f"ce-pytest-{uid_tag}"
        pyc_root = base / f"ce-pyc-{uid_tag}"
        tmp_root.mkdir(parents=True, exist_ok=True)
        pyc_root.mkdir(parents=True, exist_ok=True)
        return {
            "TMPDIR": str(tmp_root),
            "TEMP": str(tmp_root),
            "TMP": str(tmp_root),
            "PYTHONPYCACHEPREFIX": str(pyc_root),
        }


def quarantine_files(root: Path) -> set[Path]:
    """Whole-file ``quarantine.txt`` entries. Same set ``collect_ignore`` drops.

    Node ids (``::``) stay collectable so conftest can skip those tests.
    """
    path = root / QUARANTINE
    if not path.is_file():
        return set()
    skipped: set[Path] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.split("#", 1)[0].strip()
        if entry and "::" not in entry:
            skipped.add((root / entry).resolve())
    return skipped


def discover_files(root: Path = ROOT) -> list[Path]:
    """Test files under ``tests/`` plus local-agency tests, minus quarantine files."""
    ignored = quarantine_files(root)
    found: set[Path] = set()
    for base in (root / "tests", root / EXTRA_TESTS):
        if base.is_dir():
            found.update(
                path for path in base.rglob("test_*.py") if path.resolve() not in ignored
            )
    return sorted(found)


def _load_shard_timings(root: Path = ROOT) -> dict[str, float]:
    resolved = root.resolve()
    cached = _TIMINGS_CACHE.get(resolved)
    if cached is not None:
        return cached
    timings_file = resolved / SHARD_TIMINGS_PATH
    loaded: dict[str, float] = {}
    if timings_file.is_file():
        try:
            raw = json.loads(timings_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key, val in raw.items():
                    if isinstance(key, str) and isinstance(val, (int, float)) and val >= 0:
                        norm = key.replace("\\", "/")
                        if not (resolved / norm).is_file():
                            parts = Path(norm).parts
                            for end in range(len(parts) - 1, 0, -1):
                                cand = Path(*parts[: end - 1], f"{parts[end - 1]}.py")
                                if (resolved / cand).is_file():
                                    norm = cand.as_posix()
                                    break
                        loaded[norm] = loaded.get(norm, 0.0) + float(val)
        except (OSError, json.JSONDecodeError):
            loaded = {}
    _TIMINGS_CACHE[resolved] = loaded
    return loaded


def file_weight(path: Path) -> int:
    """Recorded JUnit duration (ms) when available, else static size + process/fixture surcharge."""
    timings = _load_shard_timings(ROOT)
    if timings:
        try:
            rel = path.resolve().relative_to(ROOT.resolve()).as_posix()
            if rel in timings:
                return max(1, int(round(timings[rel] * 1000)))
        except (OSError, ValueError):
            pass
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        size = path.stat().st_size
    except OSError:
        return 0
    return (
        size
        + 2048 * text.count("subprocess")
        + 1536 * text.count("install(")
        + 1024 * text.count("exec_module")
        + 512 * text.count("TemporaryDirectory")
        + 512 * text.count("parametrize")
    )


def partition(files: list[Path], total: int) -> list[list[Path]]:
    """Greedy LPT bin-packing: heaviest first onto the lightest shard."""
    if total < 1:
        raise ValueError("total must be >= 1")
    shards: list[list[Path]] = [[] for _ in range(total)]
    loads = [0] * total
    weights = {p: file_weight(p) for p in files}
    for path in sorted(files, key=lambda p: (-weights[p], p.as_posix())):
        index = min(range(total), key=lambda i: (loads[i], i))
        shards[index].append(path)
        loads[index] += weights[path]
    return shards


def shard_files(root: Path, shard: int, total: int) -> list[Path]:
    """Files for 1-based ``shard`` of ``total`` under ``root``."""
    if not 1 <= shard <= total:
        raise ValueError(f"shard {shard} out of range 1..{total}")
    return partition(discover_files(root), total)[shard - 1]


def verify_partition(root: Path, total: int) -> list[str]:
    """Return problem lines; empty means an exact, disjoint partition."""
    files = discover_files(root)
    shards = partition(files, total)
    problems: list[str] = []
    seen: set[Path] = set()
    for index, shard in enumerate(shards, start=1):
        weight = sum(file_weight(p) for p in shard)
        print(f"shard {index}/{total}: {len(shard)} files weight={weight}")
        for path in shard:
            if path in seen:
                problems.append(f"duplicate file in partition: {path}")
            seen.add(path)
    for path in files:
        if path not in seen:
            problems.append(f"file missing from partition: {path}")
    return problems


def verify_no_stranded_tests(root: Path, total: int) -> list[str]:
    ignored = quarantine_files(root)
    all_tests = {p.resolve() for base in (root / "tests", root / EXTRA_TESTS) if base.is_dir() for p in base.rglob("test_*.py")}
    shards = partition(discover_files(root), total)
    covered = {p.resolve() for s in shards for p in s}
    problems = [f"stranded test file outside all shards and quarantine: {p}" for p in sorted(all_tests - covered - ignored)]
    problems.extend(verify_partition(root, total))
    if not problems:
        print(f"zero stranded tests: {len(covered)} sharded across {total} shard(s), {len(ignored)} whole-file quarantined")
    return problems


def _child_pytest_env(*, wt_iso: bool = False) -> dict[str, str]:
    env = dict(os.environ)
    keep = {k: env[k] for k in ("CHAOS_ENGINE_STATE_DIR", "XDG_STATE_HOME", "HOME", "TMPDIR", "TEMP", "TMP") if env.get(k)} if wt_iso else {}
    if strip_ambient_harness_env: strip_ambient_harness_env(env)
    tmp_val = keep.get("TMPDIR") or keep.get("TEMP") or keep.get("TMP")
    if wt_iso and tmp_val:
        c = Path(tmp_val) / "pyc"; c.mkdir(parents=True, exist_ok=True)
        env.update(keep, TMPDIR=tmp_val, TEMP=tmp_val, TMP=tmp_val, PYTHONPYCACHEPREFIX=str(c))
    else: env.update(select_fast_temp_and_pycache()); env.update(keep)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    return env


def _pytest_cmd(files: list[Path], extra: list[str], *, junitxml: Path | None = None) -> list[str]:
    argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if importlib.util.find_spec("xdist") is not None:
        argv.extend(["-n", "auto", "--dist", "worksteal"])
    if junitxml is not None:
        argv.append(f"--junitxml={junitxml}")
    argv.extend([*extra, *[p.as_posix() for p in files]])
    return argv


def core_shared_changed(changed_paths: list[str]) -> bool:
    """True when a shared core test/installer file changed that warrants running full shards."""
    for raw in changed_paths:
        rel = raw.replace("\\", "/").strip().removeprefix("./")
        if not rel:
            continue
        if rel.startswith("installer/install_parts/") or rel in {
            "harness/runtime/common.py",
            "tests/conftest.py",
            "tests/support/fast_harness.py",
        }:
            return True
    return False


def affected_shards(root: Path, changed_paths: list[str], total: int = 6) -> dict[int, list[Path]]:
    """Map changed hook/runtime/installer/test paths onto affected 1-based shard indices."""
    files = discover_files(root)
    shards = partition(files, total)
    normalized = [p.replace("\\", "/").strip().removeprefix("./") for p in changed_paths if p and p.strip()]
    if not normalized:
        return {}
    tokens: set[str] = set()
    direct_tests: set[Path] = set()
    for rel in normalized:
        p = Path(rel)
        if rel.startswith("tests/") and p.name.startswith("test_") and p.suffix == ".py":
            direct_tests.add((root / rel).resolve())
        elif rel.startswith(("harness/hooks/", "harness/runtime/", "installer/", "scripts/ci/", "scripts/agents/")):
            stem = p.stem
            if stem and stem not in {"__init__", "00", "01", "02", "03", "04", "05", "06", "07", "08"}:
                tokens.add(stem)
            if p.parent.name in {"guard_parts", "kernel_parts", "stores_parts", "install_parts", "bootstrap_parts", "retrieve_justification_parts"}:
                tokens.add(p.parent.name.removesuffix("_parts"))
    token_re = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in sorted(tokens)) + r")\b") if tokens else None
    matched: dict[int, list[Path]] = {}
    for idx, shard_paths in enumerate(shards, start=1):
        hits: list[Path] = []
        for test_path in shard_paths:
            resolved = test_path.resolve()
            if resolved in direct_tests:
                hits.append(test_path)
                continue
            if token_re is not None:
                try:
                    text = test_path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if token_re.search(test_path.name) or token_re.search(text):
                    hits.append(test_path)
        if hits:
            matched[idx] = hits
    return matched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard", type=int, help="1-based shard index to run (omit to run all tests)")
    parser.add_argument("--total", type=int, default=6)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--verify-partition", action="store_true")
    parser.add_argument("--verify-no-stranded-tests", action="store_true")
    parser.add_argument("--list", action="store_true", help="print shard files, do not run")
    parser.add_argument("--local-all", action="store_true", help="run all discovered test files in a single xdist sweep")
    parser.add_argument("--junitxml", type=Path, default=None, help="optional JUnit XML output path")
    parser.add_argument("--write-timings", nargs="*", default=None, help="aggregate JUnit XML reports into scripts/ci/shard_timings.json")
    parser.add_argument("--affected", nargs="*", default=None, help="list or run tests affected by changed paths")
    parser.add_argument("--worktree-isolated", action="store_true")
    parser.add_argument("--extra", nargs="*", default=[], help="extra pytest args")
    args = parser.parse_args(argv)
    if args.write_timings is not None:
        if parse_junit_durations is None:
            print("parse_junit_durations unavailable", file=sys.stderr)
            return 1
        durations = parse_junit_durations([Path(p) for p in args.write_timings], root=args.root)
        compact = {
            k: round(float(v), 1)
            for k, v in durations.items()
            if float(v) >= 1.0
        }
        out = args.root / SHARD_TIMINGS_PATH
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {len(compact)} file durations (>= 1.0s) to {out}")
        return 0
    if args.verify_no_stranded_tests:
        problems = verify_no_stranded_tests(args.root, args.total)
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    if args.verify_partition:
        problems = verify_partition(args.root, args.total)
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    child_env = _child_pytest_env(wt_iso=args.worktree_isolated)
    if args.affected is not None:
        changed = list(args.affected)
        shards_map = affected_shards(args.root, changed, total=args.total)
        if args.list:
            for s, paths in sorted(shards_map.items()):
                print(f"shard {s}/{args.total}: {', '.join(p.relative_to(args.root).as_posix() for p in paths)}")
            return 0
        if core_shared_changed(changed):
            if args.local_all or not os.environ.get("CI"):
                all_files = discover_files(args.root)
                print(f"core shared path changed; running all {len(all_files)} file(s) locally")
                return subprocess.run(
                    _pytest_cmd(all_files, args.extra, junitxml=args.junitxml),
                    cwd=args.root,
                    env=child_env,
                    check=False,
                ).returncode  # nosec B603
            for s in sorted(shards_map):
                files = shard_files(args.root, s, args.total)
                print(f"running affected shard {s}/{args.total} ({len(files)} files)")
                rc = subprocess.run(
                    _pytest_cmd(files, args.extra, junitxml=args.junitxml),
                    cwd=args.root,
                    env=child_env,
                    check=False,
                ).returncode  # nosec B603
                if rc != 0:
                    return rc
            return 0
        hits = sorted({p for paths in shards_map.values() for p in paths})
        if not hits:
            print("no affected test files matched")
            return 0
        print(f"running {len(hits)} affected test file(s)")
        return subprocess.run(
            _pytest_cmd(hits, args.extra, junitxml=args.junitxml),
            cwd=args.root,
            env=child_env,
            check=False,
        ).returncode  # nosec B603
    if args.local_all or (args.shard is None and not args.list and not os.environ.get("CI")):
        all_files = discover_files(args.root)
        if not all_files:
            print("no test files discovered")
            return 0
        print(f"running {len(all_files)} file(s) in single local sweep")
        return subprocess.run(
            _pytest_cmd(all_files, args.extra, junitxml=args.junitxml),
            cwd=args.root,
            env=child_env,
            check=False,
        ).returncode  # nosec B603
    if args.shard is None and not args.list:
        for s in range(1, args.total + 1):
            files = shard_files(args.root, s, args.total)
            if not files:
                continue
            print(f"shard {s}/{args.total}: running {len(files)} file(s)")
            rc = subprocess.run(
                _pytest_cmd(files, args.extra, junitxml=args.junitxml),
                cwd=args.root,
                env=child_env,
                check=False,
            ).returncode  # nosec B603
            if rc != 0:
                return rc
        return 0
    shard = args.shard or 1
    files = shard_files(args.root, shard, args.total)
    if args.list:
        print("\n".join(p.as_posix() for p in files))
        return 0
    if not files:
        print(f"shard {shard}/{args.total}: no files")
        return 0
    return subprocess.run(
        _pytest_cmd(files, args.extra, junitxml=args.junitxml),
        cwd=args.root,
        env=child_env,
        check=False,
    ).returncode  # nosec B603


if __name__ == "__main__":
    raise SystemExit(main())
