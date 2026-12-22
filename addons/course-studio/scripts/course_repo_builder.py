#!/usr/bin/env python3
"""Compile curriculum specs into lesson-XX-<slug> branches/tags & student extracts with optional Red/Green IEC lab verification (#711)."""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

_SCRUB_ENV_RE = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD|CREDENTIAL)", re.IGNORECASE)
_IGNORED_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")


def _safe_rel_target(root: Path, rel: str, *, allow_git: bool = False) -> Path:
    raw = str(rel or "")
    if not raw or "\\" in raw or raw.startswith("/") or "\x00" in raw:
        raise ValueError(f"unsafe relative path: {rel!r}")
    parts = Path(raw).parts
    if any(p in ("", ".", "..") for p in parts) or (not allow_git and ".git" in parts):
        raise ValueError(f"path traversal or forbidden segment: {rel!r}")
    base = root.resolve()
    cur = base
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"symlink path refused: {rel!r}")
    resolved = cur.resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(f"path escapes root: {rel!r}")
    return resolved


def _validate_slug(slug: object) -> str:
    s = str(slug or "").strip()
    if not _SLUG_RE.fullmatch(s):
        raise ValueError(f"invalid lesson slug: {slug!r}")
    return s


def _scrubbed_env(home_dir: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not _SCRUB_ENV_RE.search(k)}
    env.update({"HOME": str(home_dir), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"})
    return env


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    return {
        "/".join(p.relative_to(root).parts): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink() and not any(part in _IGNORED_PARTS or part.endswith(".pyc") for part in p.relative_to(root).parts)
    }


def _check_ast_and_oracle_leaks(starter: dict[str, str], solution: dict[str, str], tests: dict[str, str], *, allow_syntax_drill: bool = False, oracle_tokens: list[str] | None = None) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    buckets = [("solution", solution), ("test", tests)]
    if not allow_syntax_drill:
        buckets.insert(0, ("starter", starter))
    for label, fmap in buckets:
        for rel, src in fmap.items():
            if rel.endswith(".py"):
                try:
                    ast.parse(src, filename=rel)
                except SyntaxError as exc:
                    issues.append({"code": "code_parse_error", "detail": f"{label}:{rel}:{exc.msg} (line {exc.lineno})"})
    tokens = [t for t in (oracle_tokens or []) if t]
    for rel, s_src in starter.items():
        for tok in tokens:
            if tok in s_src:
                issues.append({"code": "starter_oracle_leak", "detail": f"oracle token leaked in starter:{rel}"})
        sol_src = solution.get(rel)
        if sol_src and len(re.sub(r"\s+", "", sol_src)) >= 40 and re.sub(r"\s+", "", s_src) == re.sub(r"\s+", "", sol_src):
            issues.append({"code": "starter_oracle_leak", "detail": f"starter matches solution verbatim in {rel}"})
    return issues


def _run_isolated_lab_probe(files_map: dict[str, str], test_files: dict[str, str], *, test_cmd: list[str] | None = None, timeout_s: float = 30.0, allowed_artifacts: list[str] | None = None, allow_custom_cmd: bool = False) -> dict[str, Any]:
    if test_cmd and not allow_custom_cmd:
        raise ValueError("custom test_cmd requires explicit allow_custom_cmd=True")
    cmd = list(test_cmd) if test_cmd else [sys.executable, "-I", "-m", "unittest", "discover", "-s", ".", "-p", "test*.py"]
    allowed = set(allowed_artifacts or [])
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        for rel, content in {**files_map, **test_files}.items():
            fp = _safe_rel_target(tdir, rel)
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")
        before = _snapshot_tree(tdir)
        try:
            proc = subprocess.run(cmd, cwd=str(tdir), env=_scrubbed_env(tdir), capture_output=True, text=True, timeout=timeout_s, check=False)  # nosec B603
        except subprocess.TimeoutExpired:
            return {"timed_out": True, "returncode": -1, "output": "", "side_effects": []}
        after = _snapshot_tree(tdir)
        se = [f"unexpected_created:{k}" for k in after if k not in before and k not in allowed]
        se += [f"mutated_test_file:{k}" for k in after if k in before and k in test_files and before[k] != after[k]]
        se += [f"deleted_file:{k}" for k in before if k not in after]
        return {"timed_out": False, "returncode": proc.returncode, "output": ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[:1000], "side_effects": se}


def verify_lesson_iec(lesson: dict[str, Any], *, smoke_timeout_s: float = 30.0, allow_custom_cmd: bool = False) -> list[dict[str, str]]:
    """Run clean-room Dual-State Red/Green IEC lab verification on one lesson spec."""
    starter = lesson.get("starter_files") or {"app.py": "# starter TODO\n"}
    solution = lesson.get("solution_files") or {"app.py": "def ok():\n    return True\n"}
    tests = lesson.get("test_files") or {}
    if not tests:
        return [{"code": "missing_test_suite", "detail": "verify_labs requires non-empty test_files"}]
    q = _check_ast_and_oracle_leaks(starter, solution, tests, allow_syntax_drill=bool(lesson.get("allow_syntax_drill", False)), oracle_tokens=list(lesson.get("oracle_tokens") or []))
    if q:
        return q
    tc, aa = lesson.get("test_cmd"), list(lesson.get("allowed_artifacts") or [])
    red = _run_isolated_lab_probe(starter, tests, test_cmd=tc, timeout_s=smoke_timeout_s, allowed_artifacts=aa, allow_custom_cmd=allow_custom_cmd)
    if red["timed_out"]:
        return [{"code": "smoke_timeout", "detail": f"starter probe exceeded {smoke_timeout_s}s"}]
    if red["returncode"] == 0:
        return [{"code": "starter_unexpected_pass", "detail": "starter passed tests without missing-mechanism failure"}]
    pat = lesson.get("expected_starter_failure_pattern")
    if pat and not re.search(str(pat), red["output"]):
        return [{"code": "starter_wrong_failure_mode", "detail": f"starter failure missed pattern {pat!r}"}]
    green = _run_isolated_lab_probe(solution, tests, test_cmd=tc, timeout_s=smoke_timeout_s, allowed_artifacts=aa, allow_custom_cmd=allow_custom_cmd)
    if green["timed_out"]:
        return [{"code": "smoke_timeout", "detail": f"solution probe exceeded {smoke_timeout_s}s"}]
    if green["returncode"] != 0:
        return [{"code": "solution_test_fail", "detail": f"solution failed (rc={green['returncode']}): {green['output'][:240]}"}]
    return [{"code": "side_effect_violation", "detail": ", ".join(green["side_effects"])}] if green["side_effects"] else []


def rollback_incomplete_build(out_repo: Path, extracts_dir: Path) -> dict[str, Any]:
    """Atomically roll back branches, tags, and extracts recorded in .course-build-boundary.json."""
    bfile = out_repo / ".course-build-boundary.json"
    if not bfile.exists():
        return {"status": "noop", "rolled_back": False}
    data = json.loads(bfile.read_text(encoding="utf-8"))
    if (out_repo / ".git").exists():
        subprocess.run(["git", "-C", str(out_repo), "checkout", "-q", "main"], check=False)  # nosec B603
        for tag in data.get("created_tags") or []:
            subprocess.run(["git", "-C", str(out_repo), "tag", "-d", "--", str(tag)], capture_output=True, check=False)  # nosec B603
        for br in data.get("created_branches") or []:
            subprocess.run(["git", "-C", str(out_repo), "branch", "-D", "--", str(br)], capture_output=True, check=False)  # nosec B603
    for ext in data.get("created_extracts") or []:
        ep = Path(ext)
        if ep.exists() and extracts_dir.resolve() in ep.resolve().parents:
            shutil.rmtree(ep, ignore_errors=True)
    bfile.unlink(missing_ok=True)
    return {"status": "rolled_back", "rolled_back": True, "branches_removed": len(data.get("created_branches") or [])}


def build_course_repo(spec: dict[str, Any], *, out_repo: Path, extracts_dir: Path, verify_labs: bool = False, smoke_timeout_s: float = 30.0, max_wall_seconds: float = 600.0, min_free_disk_mib: int = 128, allow_custom_cmd: bool = False) -> dict[str, Any]:
    """Build lesson-XX-<slug> branches/tags and clean student starter/solution extracts."""
    t0 = time.monotonic()
    out_repo.mkdir(parents=True, exist_ok=True)
    extracts_dir.mkdir(parents=True, exist_ok=True)
    free_mib = shutil.disk_usage(out_repo).free // (1024 * 1024)
    if free_mib < min_free_disk_mib:
        return {"status": "FAIL", "quarantined_lessons": [{"lesson": "__preflight__", "issues": [{"code": "stage_budget_exceeded", "detail": f"free disk {free_mib} MiB < {min_free_disk_mib} MiB"}]}], "rolled_back": False}
    if not (out_repo / ".git").exists():
        subprocess.check_call(["git", "-C", str(out_repo), "init", "-q", "-b", "main"])  # nosec B603
        subprocess.check_call(["git", "-C", str(out_repo), "config", "user.name", "Course Builder"])  # nosec B603
        subprocess.check_call(["git", "-C", str(out_repo), "config", "user.email", "builder@example.invalid"])  # nosec B603
        (out_repo / "README.md").write_text(f"# {spec.get('title', 'Course')}\n", encoding="utf-8")
        subprocess.check_call(["git", "-C", str(out_repo), "add", "--", "README.md"])  # nosec B603
        subprocess.check_call(["git", "-C", str(out_repo), "commit", "-q", "-m", "chore: init course"])  # nosec B603
    boundary: dict[str, list[str]] = {"created_branches": [], "created_tags": [], "created_extracts": []}
    bfile = out_repo / ".course-build-boundary.json"
    built: list[dict[str, str]] = []
    for idx, lesson in enumerate(list(spec.get("lessons") or []), 1):
        branch = f"lesson-{idx:02d}-{_validate_slug(lesson['slug'])}"
        if (time.monotonic() - t0) > max_wall_seconds:
            bfile.write_text(json.dumps(boundary), encoding="utf-8")
            rollback_incomplete_build(out_repo, extracts_dir)
            return {"status": "FAIL", "quarantined_lessons": [{"lesson": branch, "issues": [{"code": "stage_budget_exceeded", "detail": f"exceeded {max_wall_seconds}s stage budget"}]}], "rolled_back": True}
        if verify_labs:
            issues = verify_lesson_iec(lesson, smoke_timeout_s=smoke_timeout_s, allow_custom_cmd=allow_custom_cmd)
            if issues:
                bfile.write_text(json.dumps(boundary), encoding="utf-8")
                rollback_incomplete_build(out_repo, extracts_dir)
                return {"status": "FAIL", "quarantined_lessons": [{"lesson": branch, "issues": issues}], "rolled_back": True}
        starter = lesson.get("starter_files") or {"app.py": "# starter TODO\n"}
        solution = lesson.get("solution_files") or {"app.py": "def ok():\n    return True\n"}
        tests = lesson.get("test_files") or {}
        starter_out, solution_out = extracts_dir / f"{branch}-starter", extracts_dir / f"{branch}-solution"
        for target_dir, fmap in ((starter_out, starter), (solution_out, solution)):
            target_dir.mkdir(parents=True, exist_ok=True)
            boundary["created_extracts"].append(str(target_dir))
            for rel, content in fmap.items():
                fp = _safe_rel_target(target_dir, rel)
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(content, encoding="utf-8")
        subprocess.check_call(["git", "-C", str(out_repo), "checkout", "-q", "-b", branch, "main"])  # nosec B603
        boundary["created_branches"].append(branch)
        rel_written: list[str] = []
        for rel, content in {**solution, **tests}.items():
            fp = _safe_rel_target(out_repo, rel)
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")
            rel_written.append(rel)
        if rel_written:
            subprocess.check_call(["git", "-C", str(out_repo), "add", "--", *rel_written])  # nosec B603
        subprocess.check_call(["git", "-C", str(out_repo), "commit", "-q", "--allow-empty", "-m", f"feat: {branch}"])  # nosec B603
        subprocess.check_call(["git", "-C", str(out_repo), "tag", "--", branch])  # nosec B603
        boundary["created_tags"].append(branch)
        bfile.write_text(json.dumps(boundary), encoding="utf-8")
        built.append({"branch": branch, "starter": str(starter_out), "solution": str(solution_out)})
    subprocess.check_call(["git", "-C", str(out_repo), "checkout", "-q", "main"])  # nosec B603
    bfile.unlink(missing_ok=True)
    return {"status": "ok", "branches": [b["branch"] for b in built], "lessons": built, "verified_labs": verify_labs}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--spec", type=Path)
    p.add_argument("--out-repo", type=Path, required=True)
    p.add_argument("--extracts", type=Path, required=True)
    p.add_argument("--verify-labs", action="store_true")
    p.add_argument("--smoke-timeout", type=float, default=30.0)
    p.add_argument("--max-wall-seconds", type=float, default=600.0)
    p.add_argument("--rollback-incomplete", action="store_true")
    p.add_argument("--allow-custom-cmd", action="store_true")
    a = p.parse_args(argv)
    if a.rollback_incomplete:
        print(json.dumps(rollback_incomplete_build(a.out_repo, a.extracts), indent=2))
        return 0
    if not a.spec:
        p.error("--spec is required unless --rollback-incomplete is passed")
    res = build_course_repo(json.loads(a.spec.read_text(encoding="utf-8")), out_repo=a.out_repo, extracts_dir=a.extracts, verify_labs=a.verify_labs, smoke_timeout_s=a.smoke_timeout, max_wall_seconds=a.max_wall_seconds, allow_custom_cmd=a.allow_custom_cmd)
    print(json.dumps(res, indent=2))
    return 2 if res.get("status") == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
