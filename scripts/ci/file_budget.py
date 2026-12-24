#!/usr/bin/env python3
"""Remaining new-file budget for a writer brief.

Hygiene no longer carries ``FILE_CAP``. Issue 541 still states the writer
budget as 1400 tracked files: 1399 tracked files means one new file is allowed.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

FILE_BUDGET = 1400

def _tracked_count(root: Path) -> int:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True,
            check=False,
        )
    except OSError:
        completed = None
    if completed is not None and completed.returncode == 0:
        return sum(1 for item in completed.stdout.split(b"\0") if item)
    count = 0
    for path in root.rglob("*"):
        if ".git" in path.parts or not path.is_file():
            continue
        count += 1
    return count

def remaining_new_files(root: Path) -> int:
    """How many new tracked files still fit under ``FILE_BUDGET``. Never negative."""
    return max(0, FILE_BUDGET - _tracked_count(Path(root)))


def _python_sloc(path: Path) -> int:
    count = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            count += 1
    return count


def count_shipped_sloc(root: Path) -> dict[str, dict[str, int]]:
    """Count non-blank, non-comment Python SLOC across harness/, installer/, and addons/."""
    base = Path(root).resolve()
    totals: dict[str, dict[str, int]] = {}
    for bucket in ("harness", "installer", "addons"):
        folder = base / bucket
        files = 0
        sloc = 0
        if folder.is_dir():
            for path in sorted(folder.rglob("*.py")):
                if "__pycache__" in path.parts or not path.is_file():
                    continue
                files += 1
                sloc += _python_sloc(path)
        totals[bucket] = {"files": files, "sloc": sloc}
    totals["total"] = {
        "files": sum(v["files"] for v in totals.values()),
        "sloc": sum(v["sloc"] for v in totals.values()),
    }
    return totals


def format_shipped_sloc_markdown(root: Path) -> str:
    """Render a compact Markdown SLOC summary table (additive telemetry alongside hard SIZE_CAP)."""
    stats = count_shipped_sloc(root)
    lines = [
        "### Shipped Python SLOC (Additive Telemetry — Hard `SIZE_CAP` Active)",
        "",
        "| Tree | `.py` Files | Non-Blank/Comment SLOC |",
        "| :--- | ---: | ---: |",
    ]
    for bucket in ("harness", "installer", "addons", "total"):
        row = stats[bucket]
        label = "**Total**" if bucket == "total" else f"`{bucket}/`"
        lines.append(f"| {label} | {row['files']} | {row['sloc']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    import argparse, os
    ap = argparse.ArgumentParser(description="Tracked file budget and additive shipped-SLOC telemetry.")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--report-shipped-sloc", action="store_true")
    ns = ap.parse_args(argv)
    if ns.report_shipped_sloc:
        md = format_shipped_sloc_markdown(ns.root)
        print(md, end="")
        summary = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write("\n" + md)
        return 0
    print(f"remaining_new_files: {remaining_new_files(ns.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
