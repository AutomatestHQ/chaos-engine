#!/usr/bin/env python3
"""Deterministic render-snapshot PR diff check (#976, ideas only from microsoft/Agensh)."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess  # nosec B404 - fixed local git argv
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
_SAFE_LABEL_RE = re.compile(r"[^A-Za-z0-9._/-]+")
_MAX_DIFF_BYTES = 65536


def _safe_contained(path: Path, root_resolved: Path) -> bool:
    if path.is_symlink():
        return False
    try:
        return path.resolve().is_relative_to(root_resolved)
    except OSError:
        return False


def _load_json(path: Path, root_resolved: Path) -> Any:
    if path.is_symlink():
        raise ValueError(f"refusing symlink path: {path}")
    if not path.is_file():
        return None
    if not _safe_contained(path, root_resolved):
        raise ValueError(f"refusing escaped path: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _extract_description(text: str) -> str:
    norm = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not norm.startswith("---\n"):
        return ""
    end = norm.find("\n---", 3)
    while end >= 0:
        after = end + 4
        if after == len(norm) or norm[after] == "\n":
            block = norm[4 : end + 1] if end >= 4 else ""
            break
        end = norm.find("\n---", after)
    else:
        return ""
    try:
        import yaml  # type: ignore[import-untyped]
        fm = yaml.safe_load(block)
        if isinstance(fm, dict):
            return fm["description"] if isinstance(fm.get("description"), str) else ""
    except ImportError:
        pass
    except Exception:  # noqa: BLE001
        return ""
    lines = block.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("description:"):
            rest = ln.split(":", 1)[1].strip()
            if rest[:1] in {">", "|"}:
                parts: list[str] = []
                for cont in lines[i + 1 :]:
                    if cont.startswith((" ", "\t")):
                        parts.append(cont.strip())
                    elif not cont.strip():
                        parts.append("")
                    else:
                        break
                return ("\n" if rest[:1] == "|" else " ").join(parts).strip()
            return rest[1:-1] if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in {"'", '"'} else rest
    return ""


def render_tree_snapshot(root: Path) -> str:
    """Render deterministic host/skill/budget metadata without timestamps or symlink traversal."""
    root = Path(root)
    root_resolved = root.resolve()
    skills: list[dict[str, str]] = []
    for base in (root / "harness" / "skills", root / "skills"):
        if not base.is_dir() or not _safe_contained(base, root_resolved):
            continue
        for sm in sorted(base.glob("*/SKILL.md")):
            if not sm.is_file() or not _safe_contained(sm.parent, root_resolved) or not _safe_contained(sm, root_resolved):
                continue
            txt = sm.read_text(encoding="utf-8", errors="strict")
            skills.append({"slug": sm.parent.name, "description": _extract_description(txt)})
        if skills:
            break
    budget = _load_json(root / "harness" / "manifests" / "always-loaded-budget.json", root_resolved)
    keywords_doc = _load_json(root / "harness" / "references" / "keywords.json", root_resolved)
    matchers = _load_json(root / "harness" / "hooks" / "matchers.json", root_resolved)
    raw_kws = keywords_doc.get("keywords") if isinstance(keywords_doc, dict) else None
    kw_keys = sorted(
        str(item.get("id") or item.get("keyword") or item)
        for item in (raw_kws if isinstance(raw_kws, list) else [])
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
    safe_label = _SAFE_LABEL_RE.sub("_", base_label)[:80]
    lines = list(
        difflib.unified_diff(
            base_txt.splitlines(keepends=True),
            head_txt.splitlines(keepends=True),
            fromfile=f"base:{safe_label}",
            tofile="head",
        )
    )
    if len(lines) > max_lines:
        omitted = len(lines) - max_lines
        lines = [*lines[:max_lines], f"... ({omitted} diff lines omitted)\n"]
    joined = "".join(lines)
    suffix = "\n... (diff truncated)\n"
    raw = joined.encode("utf-8")
    if len(raw) > _MAX_DIFF_BYTES:
        cap = max(0, _MAX_DIFF_BYTES - len(suffix.encode("utf-8")))
        joined = raw[:cap].decode("utf-8", errors="ignore") + suffix
    return joined


def compare_with_base(root: Path, base_ref: str) -> tuple[int, str]:
    """Compare HEAD snapshot against detached git worktree at `base_ref` (0 same, 3 diff, 1 err)."""
    if not base_ref or base_ref.startswith("-"):
        return 1, f"invalid base_ref: {base_ref!r}"
    rev = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--end-of-options", f"{base_ref}^{{commit}}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if rev.returncode != 0:
        return 1, f"unresolvable base_ref {base_ref!r}: {rev.stderr.strip()}"
    head_txt = render_tree_snapshot(root)
    with tempfile.TemporaryDirectory(prefix="ce-render-snap-") as td:
        wt = Path(td) / "base"
        added = False
        try:
            add = subprocess.run(
                ["git", "-C", str(root), "worktree", "add", "--detach", str(wt), rev.stdout.strip()],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if add.returncode != 0:
                return 1, f"git worktree add failed for {base_ref}: {add.stderr.strip()}"
            added = True
            base_txt = render_tree_snapshot(wt)
        finally:
            if added:
                subprocess.run(
                    ["git", "-C", str(root), "worktree", "remove", "--force", str(wt)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=30,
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
        if rc == 3:
            print("::warning::render_snapshot detected rendered output drift vs base")
            sys.stdout.write(diff)
            summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
            if summary and not Path(summary).is_symlink():
                with open(summary, "a", encoding="utf-8") as fh:
                    fh.write("\n### render_snapshot drift warning\n\n```diff\n")
                    fh.write(diff)
                    fh.write("```\n")
        elif rc == 1:
            print(diff, file=sys.stderr)
        return rc
    except Exception as exc:  # noqa: BLE001
        print(f"render_snapshot error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
