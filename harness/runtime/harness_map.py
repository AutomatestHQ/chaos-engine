#!/usr/bin/env python3
"""Generate and check the lazy harness map (#7242): one line per harness file.

Entry prints one pointer line; bodies load on demand. Zero LLM, stdlib only.

    python3 .chaos-engine/runtime/harness_map.py --check
    python3 chaos-engine/runtime/harness_map.py --write   # repo-only: source tree
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
MAP = "references/harness-map.md"
# WIDTH=48 keeps the generated lazy map compact; repo-only 16384-byte chain budgets live in scripts/ci/agent_guidance_budget.json.
WIDTH = 48
SCOPES = (
    ("Core", ("identity.md",)),
    ("Companions", ("companions/*.md",)),
    ("Skills", ("skills/*/SKILL.md",)),
    ("References", ("references/*.md",)),
    ("Hooks", ("hooks/*.py",)),
    ("Tools", ("*.py", "runtime/*.py")),
)


def _files_named(directory: Path, suffix: str) -> list[str]:
    if not directory.is_dir():
        return []
    found = [entry.name for entry in directory.iterdir() if entry.is_file() and entry.name.endswith(suffix)]
    found.sort()
    return found


def mapped_files(root: Path = HERE) -> list[tuple[str, str]]:
    root = Path(root)
    seen: set[str] = set()
    rows: list[tuple[str, str]] = []

    def add(group: str, relative: str) -> None:
        if relative in seen or relative == MAP:
            return
        seen.add(relative)
        rows.append((group, relative))

    try:
        from repo_layout import harness_root
    except ImportError:
        from runtime.repo_layout import harness_root
    base = harness_root(root)
    if (base / "identity.md").is_file():
        add("Core", "identity.md")
    for name in _files_named(base / "companions", ".md"):
        add("Companions", f"companions/{name}")
    skills = base / "skills"
    if not skills.is_dir():
        skills = root / "skills"
    if skills.is_dir():
        for entry in sorted(skills.iterdir(), key=lambda item: item.name):
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                add("Skills", f"skills/{entry.name}/SKILL.md")
    refs = base / "references"
    if not refs.is_dir():
        refs = root / "references"
    for name in _files_named(refs, ".md"):
        add("References", f"references/{name}")
    repo = root.parent if (root.name in {"harness", ".chaos-engine"} or (root.name == "chaos-engine" and not (root / ".git").exists() and not (root / "harness").is_dir())) else root
    for name in _files_named(base / "hooks", ".py"):
        add("Hooks", f"hooks/{name}")
    for name in ("bootstrap.py", "chaosengine_harness.py", "install.py", "tool.py"):
        if _listed_source(root, name).is_file():
            add("Tools", name)
    for name in _files_named(base, ".py"):
        add("Tools", name)
    runtime = base / "runtime" if (base / "runtime").is_dir() else repo / "runtime"
    for name in _files_named(runtime, ".py"):
        add("Tools", f"runtime/{name}")
    return rows


def _listed_source(root: Path, relative: str) -> Path:
    """Resolve a map label to the file the summary is taken from.

    Entry scripts live at the repo or installer root. Runtime and hooks live
    under the harness tree. A label stays harness-relative either way.
    """
    direct = root / relative
    if direct.is_file():
        return direct
    repo = root.parent if (root.name in {"harness", ".chaos-engine"} or (root.name == "chaos-engine" and not (root / ".git").exists() and not (root / "harness").is_dir())) else root
    if relative in {"bootstrap.py", "install.py"}:
        for candidate in (repo / "installer" / relative, repo / relative, root / relative):
            if candidate.is_file():
                return candidate
    if relative in {"chaosengine_harness.py", "tool.py"}:
        for candidate in (repo / relative, repo / "harness" / relative, root / relative):
            if candidate.is_file():
                return candidate
    under = repo / "harness" / relative
    if under.is_file():
        return under
    return direct


def summary(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".py":
        try:
            doc = ast.get_docstring(ast.parse(text)) or ""
        except SyntaxError:
            doc = ""
        line = doc.strip().splitlines()[0] if doc.strip() else ""
    else:
        match = re.search(r"^description:\s*>?-?\s*\n?((?:\s+.+\n?)+|.+)", text, re.M)
        if text.startswith("---") and match:
            line = " ".join(match.group(1).split())
            if len(line) >= 2 and line[0] == line[-1] and line[0] in {'"', "'"}:
                line = line[1:-1]
        else:
            heading = re.search(r"^#\s+(.+)$", text, re.M)
            line = heading.group(1).strip() if heading else ""
    line = re.sub(r"\s*\(?#\d{3,5}\)?:?", "", line)
    line = line.replace("|", "/").strip() or "(no summary; open to read)"
    return line if len(line) <= WIDTH else line[: WIDTH - 1].rstrip() + "…"


def render(root: Path = HERE) -> str:
    rows = mapped_files(root)
    return (
        "# Harness map (dispositioned)\n\n"
        f"By [harness_map.py](../runtime/harness_map.py) ({len(rows)} tracked harness files).\n\n"
        "Consolidated into [`harness-index.json`](../manifests/harness-index.json):\n\n"
        "- Zero-LLM full catalog: `chaos-engine tool brain catalog` (`tool.py catalog`)\n"
        "- Semantic skill route: `chaos-engine tool brain skill \"<intent>\"`\n"
    )


def entry_line(root: Path = HERE) -> str:
    return f"index: {len(mapped_files(root))} files, `.chaos-engine/{MAP}`\n"


_REFERENCE_BUDGET_KEY = "chaos-engine/references/*.md"


def reference_byte_cap(repo: Path) -> int | None:
    """Read file_budgets['chaos-engine/references/*.md'].max_bytes. Do not invent one."""
    path = repo / "scripts/ci/agent_guidance_budget.json"
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    limits = payload.get("file_budgets", {}).get(_REFERENCE_BUDGET_KEY)
    if not isinstance(limits, dict):
        return None
    maximum = limits.get("max_bytes")
    if isinstance(maximum, bool) or not isinstance(maximum, int):
        return None
    return maximum


def overflow_finding(repo: Path, rendered: str) -> str | None:
    """Fail when the rendered map's UTF-8 length exceeds the reference cap."""
    ceiling = reference_byte_cap(repo)
    if ceiling is None:
        return None
    count = len(rendered.encode("utf-8"))
    if count <= ceiling:
        return None
    return f"harness-map overflow: host=harness-map count={count} ceiling={ceiling}"


def main(argv: list[str] | None = None, repo: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true")
    action.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    target = HERE / MAP
    rendered = render()
    if args.write:
        target.write_text(rendered, encoding="utf-8")
        return 0
    overflow = overflow_finding(repo or HERE.parent, rendered)
    if overflow:
        print(overflow, file=sys.stderr)
        return 1
    current = target.read_text(encoding="utf-8") if target.is_file() else ""
    if current != rendered:
        print(f"{MAP} is stale: run python3 chaos-engine/runtime/harness_map.py --write", file=sys.stderr)
        return 1
    # Budget fixtures pass a temp repo. Route surfaces are this checkout only.
    # Import the sibling by path insert, not importlib: a new stdlib import
    # rewrites the README python-libraries inventory.
    real = repo is None or Path(repo).resolve() in {HERE.resolve(), HERE.parent.resolve()}
    if real and (HERE / "skills/chaos-engine/SKILL.md").is_file():
        runtime = str((HERE / "runtime").resolve())
        inserted = runtime not in sys.path
        if inserted:
            sys.path.insert(0, runtime)
        try:
            import harness_index as route_index
        finally:
            if inserted and runtime in sys.path:
                sys.path.remove(runtime)
        route_findings = route_index.route_surface_findings(HERE)
        for item in route_findings:
            print(item, file=sys.stderr)
        if route_findings:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
