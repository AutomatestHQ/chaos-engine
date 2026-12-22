#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, os, sys
from pathlib import Path
FREEZE_REL = ".chaos-engine-state/scope-freeze.json"
MUTATING_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit", "write_to_file", "replace_in_file", "edit_file", "write_file", "apply_patch"})
PATH_KEYS = ("file_path", "filePath", "path", "Path", "AbsolutePath", "target_file", "targetFile", "notebook_path")
def freeze_file(project: Path) -> Path:
    return Path(project).resolve() / FREEZE_REL
def read_freeze(project: Path) -> list[str]:
    p = freeze_file(project)
    try:
        v = json.loads(p.read_text(encoding="utf-8")).get("allowed_prefixes") if p.is_file() else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return []
    return [str(x).strip().strip("/") for x in v if str(x).strip()] if isinstance(v, list) else []
def set_freeze(project: Path, dirs: list[str]) -> list[str]:
    r, out = Path(project).resolve(), []
    for d in dirs:
        c = (r / d).resolve() if not Path(d).is_absolute() else Path(d).resolve()
        try:
            out.append(c.relative_to(r).as_posix().strip("/") or ".")
        except ValueError as e:
            raise ValueError(f"escapes root: {d}") from e
    dedup, f = sorted(dict.fromkeys(out)), freeze_file(r)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"schema": 1, "allowed_prefixes": dedup}) + "\n", encoding="utf-8")
    return dedup
def clear_freeze(project: Path) -> bool:
    f = freeze_file(project)
    return (f.unlink() is None) if f.is_file() else False
def check_tool_edit(project: Path, tool_name: str, tool_input: object) -> str | None:
    if tool_name not in MUTATING_TOOLS or not isinstance(tool_input, dict):
        return None
    prefs = read_freeze(project)
    raw = next((tool_input.get(k) for k in PATH_KEYS if isinstance(tool_input.get(k), str) and tool_input.get(k).strip()), None)
    if not prefs or "." in prefs or not raw:
        return None
    try:
        r = Path(project).resolve()
        c = (r / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        rel = c.relative_to(r).as_posix()
    except (OSError, ValueError):
        return f"scope-freeze active ({', '.join(prefs)}): blocked {raw}"
    return None if any(rel == p or rel.startswith(p + "/") for p in prefs) else f"scope-freeze active ({', '.join(prefs)}): blocked '{rel}'"
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tool.py freeze")
    ap.add_argument("--project", type=Path, default=Path(os.getcwd()))
    sub = ap.add_subparsers(dest="a", required=True)
    sub.add_parser("set").add_argument("dirs", nargs="+")
    sub.add_parser("status")
    sub.add_parser("clear")
    ns = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    if ns.a == "set":
        print(json.dumps({"status": "frozen", "allowed_prefixes": set_freeze(ns.project, list(ns.dirs))}))
    elif ns.a == "clear":
        print(json.dumps({"status": "cleared", "removed": clear_freeze(ns.project)}))
    else:
        p = read_freeze(ns.project)
        print(json.dumps({"status": "frozen" if p else "unfrozen", "allowed_prefixes": p}))
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
