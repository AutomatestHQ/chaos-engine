#!/usr/bin/env python3
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path
def audit_tree(root: Path) -> list[str]:
    out: list[str] = []
    bf = root / "harness/manifests/always-loaded-budget.json"
    if bf.is_file() and int(json.loads(bf.read_text(encoding="utf-8")).get("bytes", 0)) > 9500:
        out.append("always-loaded bytes > 9500 B")
    sd = root / "harness/skills"
    if sd.is_dir():
        for md in sorted(sd.glob("*/SKILL.md")):
            txt = md.read_text(encoding="utf-8")
            m = re.search(r'^description:\s*["\']?(.+?)["\']?\s*$', txt, re.MULTILINE)
            if m and len(m.group(1).strip()) > 140:
                out.append(f"{md.relative_to(root)}: description > 140 chars")
            out.extend(f"{md.relative_to(root)}: missing {lnk}" for lnk in re.findall(r"\]\((references/[^)#]+)\)", txt) if not (md.parent / lnk).is_file())
    return out
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path("."))
    errs = audit_tree(ap.parse_args(argv).root.resolve())
    for e in errs:
        print(e, file=sys.stderr)
    return 1 if errs else 0
if __name__ == "__main__":
    raise SystemExit(main())
