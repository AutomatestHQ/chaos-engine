#!/usr/bin/env python3
"""Scan skill directories across chaos-engine (or --roots) for BOT-01..BOT-12 (#1302)."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
for p in (str(HARNESS), str(ROOT)):
    if p not in sys.path: sys.path.insert(0, p)
from runtime import skill_bot_compat  # noqa: E402
def discover_skill_dirs(repo_root: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    def _add(p: Path) -> None:
        if p.is_symlink(): return
        rp = p.resolve()
        if rp not in seen and rp.is_dir() and (rp / "SKILL.md").is_file() and not (rp / "SKILL.md").is_symlink():
            seen.add(rp); found.append(rp)
    _add(repo_root)
    ce_bases = ("harness/skills", "skills", "addons", "harness/vendor", "harness/plugin-adapters", "harness/runtime/grok_bot_skill")
    for rel in ce_bases:
        base = repo_root / rel
        if not base.is_dir() or base.is_symlink(): continue
        if (base / "SKILL.md").is_file(): _add(base)
        for md in sorted(base.rglob("SKILL.md")):
            rparts = md.relative_to(base).parts
            if ".git" not in rparts and "tests" not in rparts:
                _add(md.parent)
    if not (repo_root / "harness" / "skills").is_dir():
        for child in sorted(repo_root.iterdir()):
            if child.name in {".git", "tests", "__pycache__"} or child.is_symlink(): continue
            if child.is_dir(): _add(child)
    return found
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Hosted-assistant bot-compat skill linter")
    ap.add_argument("--roots", nargs="*", type=Path, default=[ROOT])
    ap.add_argument("--reserved", nargs="*", default=[])
    ap.add_argument("--drift-check", action="store_true", help="Check kept skill dirs for dual legacy/canonical paths or .tmp drift")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(argv)
    if ns.drift_check:
        drifts = [skill_bot_compat.check_store_drift(sdir) for root in ns.roots for sdir in discover_skill_dirs(root.resolve())]
        bad = [d for d in drifts if not d["ok"]]
        if ns.json:
            print(json.dumps({"count": len(drifts), "failed_count": len(bad), "results": drifts}, indent=2))
        else:
            print(f"bot-drift: scanned={len(drifts)} failed={len(bad)}")
            for d in bad[:20]:
                print(f"  {d['path']}: dups={len(d['duplicates'])} tmp={len(d['tmp_files'])} symlinks={len(d.get('symlinks', ()))}")
        return 1 if (ns.strict and bad) else 0
    seen_slugs: set[str] = set()
    reserved_cfg, _ = skill_bot_compat.load_reserved_names()
    reserved = set(reserved_cfg) | set(ns.reserved)
    results = []
    for root in ns.roots:
        for sdir in discover_skill_dirs(root.resolve()):
            results.append(skill_bot_compat.lint_bot_compat(sdir, reserved_names=reserved, seen_slugs=seen_slugs))
    failed = [r for r in results if not r["ok"]]
    if ns.json:
        print(json.dumps({"count": len(results), "failed_count": len(failed), "results": results}, indent=2))
    else:
        print(f"bot-compat: scanned={len(results)} failed={len(failed)}")
        for r in failed[:20]:
            print(f"  {r['slug']}: {r['errors'][0]}")
    return 1 if (ns.strict and failed) else 0
if __name__ == "__main__":
    raise SystemExit(main())
