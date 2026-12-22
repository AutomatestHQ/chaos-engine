#!/usr/bin/env python3
"""Compile curriculum specs into lesson-XX-<slug> branches/tags & student extracts (#711)."""
from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404
from pathlib import Path
from typing import Any

def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()  # nosec B603

def build_course_repo(spec: dict[str, Any], *, out_repo: Path, extracts_dir: Path) -> dict[str, Any]:
    """Build lesson-XX-<slug> branches/tags and clean student starter/solution extracts."""
    out_repo.mkdir(parents=True, exist_ok=True)
    extracts_dir.mkdir(parents=True, exist_ok=True)
    subprocess.check_call(["git", "-C", str(out_repo), "init", "-q", "-b", "main"])  # nosec B603
    subprocess.check_call(["git", "-C", str(out_repo), "config", "user.name", "Course Builder"])  # nosec B603
    subprocess.check_call(["git", "-C", str(out_repo), "config", "user.email", "builder@example.invalid"])  # nosec B603
    (out_repo / "README.md").write_text(f"# {spec.get('title', 'Course')}\n", encoding="utf-8")
    subprocess.check_call(["git", "-C", str(out_repo), "add", "."])  # nosec B603
    subprocess.check_call(["git", "-C", str(out_repo), "commit", "-q", "-m", "chore: init course"])  # nosec B603

    lessons = list(spec.get("lessons") or [])
    built: list[dict[str, str]] = []
    for idx, lesson in enumerate(lessons, 1):
        slug = str(lesson["slug"]).strip()
        branch = f"lesson-{idx:02d}-{slug}"
        subprocess.check_call(["git", "-C", str(out_repo), "checkout", "-q", "-b", branch, "main"])  # nosec B603
        starter_files: dict[str, str] = lesson.get("starter_files") or {"app.py": "# starter TODO\n"}
        solution_files: dict[str, str] = lesson.get("solution_files") or {"app.py": "def ok():\n    return True\n"}
        test_files: dict[str, str] = lesson.get("test_files") or {}

        starter_out = extracts_dir / f"{branch}-starter"
        solution_out = extracts_dir / f"{branch}-solution"
        for target_dir, files_map in ((starter_out, starter_files), (solution_out, solution_files)):
            target_dir.mkdir(parents=True, exist_ok=True)
            for rel, content in files_map.items():
                fp = target_dir / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(content, encoding="utf-8")
        for rel, content in {**solution_files, **test_files}.items():
            fp = out_repo / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")
        subprocess.check_call(["git", "-C", str(out_repo), "add", "."])  # nosec B603
        subprocess.check_call(["git", "-C", str(out_repo), "commit", "-q", "-m", f"feat: {branch}"])  # nosec B603
        subprocess.check_call(["git", "-C", str(out_repo), "tag", branch])  # nosec B603
        built.append({"branch": branch, "starter": str(starter_out), "solution": str(solution_out)})

    subprocess.check_call(["git", "-C", str(out_repo), "checkout", "-q", "main"])  # nosec B603
    return {"status": "ok", "branches": [b["branch"] for b in built], "lessons": built}

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--out-repo", type=Path, required=True)
    p.add_argument("--extracts", type=Path, required=True)
    a = p.parse_args(argv)
    spec = json.loads(a.spec.read_text(encoding="utf-8"))
    print(json.dumps(build_course_repo(spec, out_repo=a.out_repo, extracts_dir=a.extracts), indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
