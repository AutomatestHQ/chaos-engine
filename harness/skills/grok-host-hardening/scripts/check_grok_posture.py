#!/usr/bin/env python3
from __future__ import annotations
import argparse
import sys
import tomllib
from pathlib import Path
def check_posture(project: Path) -> list[str]:
    cfg = project / ".grok/config.toml"
    if not cfg.is_file():
        return []
    try:
        doc = tomllib.loads(cfg.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"invalid TOML: {exc}"]
    out: list[str] = []
    if not isinstance(doc.get("features"), dict) or doc["features"].get("worktree_inherits_main_approvals") is not False:
        out.append("features.worktree_inherits_main_approvals must be false")
    if (project / ".claude").exists() or (project / ".cursor").exists():
        compat = doc.get("compat") if isinstance(doc.get("compat"), dict) else {}
        for p in ("claude", "cursor"):
            sub = compat.get(p) if isinstance(compat.get(p), dict) else {}
            if any(sub.get(k) is not False for k in ("skills", "rules", "agents", "mcps", "hooks")):
                out.append(f"compat.{p} must disable all surfaces")
    return out
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", type=Path, default=Path("."))
    errs = check_posture(ap.parse_args(argv).project.resolve())
    for e in errs:
        print(e, file=sys.stderr)
    return 1 if errs else 0
if __name__ == "__main__":
    raise SystemExit(main())
