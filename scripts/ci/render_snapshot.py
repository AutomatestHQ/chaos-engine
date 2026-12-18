#!/usr/bin/env python3
"""Deterministic render-snapshot PR diff check (#976, ideas only from microsoft/Agensh)."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import subprocess  # nosec B404 - fixed local git argv
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def render_tree_snapshot(root: Path) -> str:
    """Render deterministic host/skill/budget metadata without timestamps or local paths."""
    root = Path(root)
    skills: list[dict[str, str]] = []
    for base in (root / "harness" / "skills", root / "skills"):
        if not base.is_dir():
            continue
        for sm in sorted(base.glob("*/SKILL.md")):
            if sm.is_symlink() or not sm.is_file():
                continue
            txt = sm.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
            desc = ""
            if txt.startswith("---\n"):
                end = txt.find("\n---", 3)
                if end >= 4:
                    for ln in txt[4 : end + 1].splitlines():
                        if ln.startswith("description:"):
                            desc = ln.split(":", 1)[1].strip()
                            break
            skills.append({"slug": sm.parent.name, "description": desc})
        if skills:
            break
    budget = _load_json(root / "harness" / "manifests" / "always-loaded-budget.json")
    keywords_doc = _load_json(root / "harness" / "references" / "keywords.json")
    matchers = _load_json(root / "harness" / "hooks" / "matchers.json")
    kw_keys = sorted(
        str(item.get("id") or item.get("keyword") or item)
        for item in (keywords_doc.get("keywords") if isinstance(keywords_doc, dict) else []) or []
        if isinstance(item, (dict, str))
    )
    snap = {
        "schemaVersion": 1,
        "skills": skills,
        "alwaysLoadedBudget": budget,
        "keywordIds": kw_keys,
        "matchers": matchers,
    }
    return json.dumps(snap, indent=2, sort_keys=True) + "\n"


def _diff_text(base_txt: str, head_txt: str, *, base_label: str, max_lines: int = 200) -> str:
    lines = list(
        difflib.unified_diff(
            base_txt.splitlines(keepends=True),
            head_txt.splitlines(keepends=True),
            fromfile=f"base:{base_label}",
            tofile="head",
        )
    )
    if len(lines) > max_lines:
        omitted = len(lines) - max_lines
        lines = [*lines[:max_lines], f"... ({omitted} diff lines omitted)\n"]
    return "".join(lines)


def compare_with_base(root: Path, base_ref: str) -> tuple[int, str]:
    """Compare HEAD snapshot against detached git worktree at `base_ref`.

    Exit codes: 0 identical, 3 diff detected, 1 render or git error.
    """
    head_txt = render_tree_snapshot(root)
    with tempfile.TemporaryDirectory(prefix="ce-render-snap-") as td:
        wt = Path(td) / "base"
        add = subprocess.run(
            ["git", "-C", str(root), "worktree", "add", "--detach", str(wt), base_ref],
            capture_output=True,
            text=True,
            check=False,
        )
        if add.returncode != 0:
            return 1, f"git worktree add failed for {base_ref}: {add.stderr.strip()}"
        try:
            base_txt = render_tree_snapshot(wt)
        finally:
            subprocess.run(
                ["git", "-C", str(root), "worktree", "remove", "--force", str(wt)],
                capture_output=True,
                text=True,
                check=False,
            )
    if base_txt == head_txt:
        return 0, ""
    return 3, _diff_text(base_txt, head_txt, base_label=base_ref)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic render-snapshot PR diff check.")
    ap.add_argument("--root", type=Path, default=REPO)
    ap.add_argument("--base", default="", help="Git ref to diff against in a detached worktree")
    args = ap.parse_args(argv)
    try:
        if not args.base:
            sys.stdout.write(render_tree_snapshot(args.root))
            return 0
        rc, diff = compare_with_base(args.root, args.base)
    except Exception as exc:  # noqa: BLE001
        print(f"render_snapshot error: {exc}", file=sys.stderr)
        return 1
    if rc == 3:
        print("::warning::render_snapshot detected rendered output drift vs base")
        sys.stdout.write(diff)
        summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write("\n### render_snapshot drift warning\n\n```diff\n")
                fh.write(diff)
                fh.write("```\n")
    elif rc == 1:
        print(diff, file=sys.stderr)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
